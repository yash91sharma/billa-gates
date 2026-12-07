"""Tests for app.core.net — strict URL parsing, SSRF guards, pinned-IP transport."""

from ipaddress import IPv4Address, IPv6Address
from unittest.mock import AsyncMock, patch

import httpcore
import pytest

from app.core.net import (
    _SafeNetworkBackend,
    format_origin,
    is_safe_outbound_url,
    parse_http_url,
    resolve_safe_ip,
    safe_async_transport,
    same_origin,
)


class TestParseHttpUrl:
    @pytest.mark.parametrize(
        "url",
        [
            "https://example.com",
            "https://example.com:8443/path",
            "http://localhost:12345",
            "https://[2001:db8::1]:443/a",
        ],
    )
    def test_accepts_valid_http_urls(self, url):
        assert parse_http_url(url) is not None

    @pytest.mark.parametrize(
        "url",
        [
            "",
            "ftp://example.com",
            "javascript:alert(1)",
            "https://user:pass@example.com",
            "https://example.com#frag",
            "https://example.com?q=1",
            "https://example.com\n/x",
            "https://example.com /x",
            "https://example.com:99999",
            "https://",
        ],
    )
    def test_rejects_invalid_or_unsafe_urls(self, url):
        assert parse_http_url(url) is None

    def test_allow_query_permits_query_string(self):
        parsed = parse_http_url(
            "https://wns.notify.windows.com/?token=abc", allow_query=True
        )
        assert parsed is not None
        assert parsed.query == "token=abc"


class TestFormatAndSameOrigin:
    def test_format_origin_drops_default_ports_and_lowercases(self):
        assert format_origin(parse_http_url("HTTPS://Example.COM:443/a")) == (
            "https://example.com"
        )
        assert format_origin(parse_http_url("http://Example.COM:80/a")) == (
            "http://example.com"
        )
        assert format_origin(parse_http_url("https://Example.COM:8443/a")) == (
            "https://example.com:8443"
        )
        assert format_origin(parse_http_url("https://[2001:db8::1]:8443/a")) == (
            "https://[2001:db8::1]:8443"
        )

    def test_same_origin(self):
        assert same_origin("https://a.example:443/x", "https://A.example/y")
        assert not same_origin("http://a.example", "https://a.example")
        assert not same_origin("https://a.example:8443", "https://a.example")
        assert not same_origin("not-a-url", "https://a.example")


class TestSsrfProtection:
    @pytest.mark.parametrize(
        "url",
        [
            "http://localhost/foo",
            "https://sub.localhost/foo",
            "http://127.0.0.1/foo",
            "http://[::1]/foo",
            "http://169.254.169.254/latest/meta-data/",
            "http://[fe80::1]/foo",
            "http://0.0.0.0/",
            "http://0.1.2.3/",
            "http://224.0.0.1/",
            "http://[::ffff:127.0.0.1]/",
            "http://[::ffff:169.254.169.254]/",
            "http://10.0.0.1/",
            "http://172.16.0.1/",
            "http://192.168.1.1/",
            "http://100.64.0.1/",
            "http://198.18.0.1/",
            "http://[fc00::1]/",
            "http://[fd12:3456::1]/",
            "http://[::ffff:192.168.1.1]/",
            "http://[::ffff:10.0.0.1]/",
            "http://[::ffff:100.64.0.1]/",
        ],
    )
    def test_blocks_unsafe_hosts_and_ips(self, url):
        assert not is_safe_outbound_url(url)

    def test_blocks_hostname_resolving_to_private_ip(self):
        with patch(
            "app.core.net._resolve_ips", return_value=[IPv4Address("192.168.1.50")]
        ):
            assert not is_safe_outbound_url("https://lan.example.com")
            assert resolve_safe_ip("lan.example.com") is None

    def test_blocks_hostname_resolving_to_loopback_or_metadata(self):
        with patch(
            "app.core.net._resolve_ips", return_value=[IPv4Address("169.254.169.254")]
        ):
            assert not is_safe_outbound_url("https://evil.example.com")
            assert resolve_safe_ip("evil.example.com") is None

    def test_blocks_if_any_resolved_ip_is_unsafe(self):
        with patch(
            "app.core.net._resolve_ips",
            return_value=[IPv4Address("93.184.216.34"), IPv4Address("127.0.0.1")],
        ):
            assert not is_safe_outbound_url("https://dual.example.com")
            assert resolve_safe_ip("dual.example.com") is None

    def test_fail_closed_when_dns_fails_and_require_dns_true(self):
        with patch("app.core.net._resolve_ips", return_value=[]):
            assert not is_safe_outbound_url("https://nxdomain.invalid")
            assert resolve_safe_ip("nxdomain.invalid") is None
            assert is_safe_outbound_url("https://nxdomain.invalid", require_dns=False)

    def test_allows_public_ip_and_returns_resolved_ip(self):
        with patch(
            "app.core.net._resolve_ips",
            return_value=[
                IPv4Address("93.184.216.34"),
                IPv6Address("2606:2800:220:1::"),
            ],
        ):
            assert is_safe_outbound_url("https://example.com")
            assert resolve_safe_ip("example.com") == IPv4Address("93.184.216.34")


class TestSafeNetworkBackend:
    @pytest.mark.asyncio
    async def test_connect_tcp_dials_pinned_safe_ip(self):
        backend = _SafeNetworkBackend()
        fake_stream = object()
        with (
            patch(
                "app.core.net.resolve_safe_ip",
                return_value=IPv4Address("93.184.216.34"),
            ),
            patch(
                "httpcore._backends.anyio.AnyIOBackend.connect_tcp",
                new=AsyncMock(return_value=fake_stream),
            ) as mock_super,
        ):
            stream = await backend.connect_tcp("fcm.googleapis.com", 443, timeout=5.0)
        assert stream is fake_stream
        mock_super.assert_awaited_once()
        assert mock_super.call_args.args[0] == "93.184.216.34"
        assert mock_super.call_args.args[1] == 443

    @pytest.mark.asyncio
    async def test_connect_tcp_rejects_blocked_host(self):
        backend = _SafeNetworkBackend()
        with patch("app.core.net.resolve_safe_ip", return_value=None):
            with pytest.raises(httpcore.ConnectError, match="Blocked outbound host"):
                await backend.connect_tcp("169.254.169.254", 80)

    def test_safe_async_transport_installs_safe_backend(self):
        transport = safe_async_transport()
        assert isinstance(transport._pool._network_backend, _SafeNetworkBackend)


@pytest.mark.asyncio
async def test_restic_update_check_uses_safe_transport_and_timeout(client, db_session):
    from unittest.mock import MagicMock

    from app.db.models import AppSettings

    db_session.add(AppSettings(id=1, restic_version="0.19.1"))
    await db_session.commit()

    mock_resp = MagicMock()
    mock_resp.json.return_value = {"tag_name": "v0.19.1"}
    mock_http = AsyncMock()
    mock_http.__aenter__.return_value = mock_http
    mock_http.get.return_value = mock_resp

    with patch("httpx.AsyncClient", return_value=mock_http) as mock_cls:
        resp = await client.get("/api/settings/restic-update-check")

    assert resp.status_code == 200
    assert resp.json()["update_available"] is False
    kwargs = mock_cls.call_args.kwargs
    assert isinstance(kwargs["transport"]._pool._network_backend, _SafeNetworkBackend)
    assert kwargs["timeout"] == 10.0
