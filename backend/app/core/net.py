"""Outbound URL validation: strict HTTP(S) parsing, origin checks, and SSRF guards.

Blocks non-global addresses (loopback, RFC1918 private, CGNAT, link-local /
cloud metadata, ULA, unspecified, benchmarking, documentation, reserved, and
0.0.0.0/8) as well as multicast, and pins the resolved IP on TCP dial to
prevent DNS rebinding.
"""

import asyncio
import socket
from collections.abc import Iterable
from ipaddress import IPv4Address, IPv4Network, IPv6Address, ip_address
from urllib.parse import SplitResult, urlsplit

import httpcore
import httpx
from httpcore._backends.anyio import AnyIOBackend
from httpcore._backends.base import SOCKET_OPTION

DEFAULT_PORTS = {"http": 80, "https": 443}
_THIS_NETWORK = IPv4Network("0.0.0.0/8")

_IpAddress = IPv4Address | IPv6Address


def parse_http_url(value: str, *, allow_query: bool = False) -> SplitResult | None:
    """Parse an http/https URL; None if malformed or carrying creds/fragment/query."""
    if not value or any(char.isspace() or ord(char) < 32 for char in value):
        return None
    try:
        parsed = urlsplit(value)
        _ = parsed.port
    except ValueError:
        return None
    if parsed.scheme not in DEFAULT_PORTS or not parsed.hostname:
        return None
    if parsed.username is not None or parsed.password is not None:
        return None
    if parsed.fragment or (not allow_query and parsed.query):
        return None
    return parsed


def format_origin(parsed: SplitResult) -> str:
    """Format `<scheme>://<host>[:<non-default-port>]` from a parsed HTTP(S) URL."""
    if parsed.hostname is None:
        raise ValueError("URL has no hostname")
    host = parsed.hostname.lower()
    formatted_host = f"[{host}]" if ":" in host else host
    port = parsed.port
    if port is not None and port != DEFAULT_PORTS[parsed.scheme]:
        return f"{parsed.scheme}://{formatted_host}:{port}"
    return f"{parsed.scheme}://{formatted_host}"


def same_origin(first: str, second: str) -> bool:
    """True when both values are HTTP(S) URLs with the same scheme, host, and port."""
    left, right = parse_http_url(first), parse_http_url(second)
    if left is None or right is None:
        return False
    return _origin(left) == _origin(right)


def is_safe_outbound_url(url: str, *, require_dns: bool = True) -> bool:
    """True if `url` is a valid HTTP(S) URL not targeting a blocked host or IP."""
    parsed = parse_http_url(url)
    if parsed is None or parsed.hostname is None:
        return False
    return _check_host(parsed.hostname, require_dns=require_dns)[0]


def resolve_safe_ip(host: str) -> _IpAddress | None:
    """Resolve `host` once, verify SSRF rules fail-closed, return the first safe IP."""
    ok, ip = _check_host(host, require_dns=True)
    return ip if ok else None


class _SafeNetworkBackend(AnyIOBackend):
    """Connects TCP only to a DNS-resolved IP that passes SSRF checks (no rebinding)."""

    async def connect_tcp(
        self,
        host: str,
        port: int,
        timeout: float | None = None,
        local_address: str | None = None,
        socket_options: Iterable[SOCKET_OPTION] | None = None,
    ) -> httpcore.AsyncNetworkStream:
        ip = await asyncio.to_thread(resolve_safe_ip, host)
        if ip is None:
            raise httpcore.ConnectError(f"Blocked outbound host: {host}")
        return await super().connect_tcp(
            str(ip),
            port,
            timeout=timeout,
            local_address=local_address,
            socket_options=socket_options,
        )


def safe_async_transport() -> httpx.AsyncHTTPTransport:
    """Async HTTP transport that checks SSRF rules and dials the pinned IP."""
    transport = httpx.AsyncHTTPTransport()
    transport._pool._network_backend = _SafeNetworkBackend()
    return transport


def _origin(parsed: SplitResult) -> tuple[str, str, int]:
    port = parsed.port or DEFAULT_PORTS[parsed.scheme]
    if parsed.hostname is None:
        raise ValueError("URL has no hostname")
    return parsed.scheme, parsed.hostname.lower(), port


def _canonical_ip(ip: _IpAddress) -> _IpAddress:
    if isinstance(ip, IPv6Address) and ip.ipv4_mapped is not None:
        return ip.ipv4_mapped
    return ip


def _is_blocked_ip(ip: _IpAddress) -> bool:
    return (
        not ip.is_global
        or ip.is_multicast
        or (isinstance(ip, IPv4Address) and ip in _THIS_NETWORK)
    )


def _resolve_ips(host: str) -> list[_IpAddress]:
    try:
        return [_canonical_ip(ip_address(host))]
    except ValueError:
        pass
    try:
        infos = socket.getaddrinfo(host, None, type=socket.SOCK_STREAM)
    except OSError:
        return []
    return list(
        dict.fromkeys(_canonical_ip(ip_address(str(info[4][0]))) for info in infos)
    )


def _check_host(raw_host: str, *, require_dns: bool) -> tuple[bool, _IpAddress | None]:
    host = raw_host.rstrip(".").lower()
    if not host or host == "localhost" or host.endswith(".localhost"):
        return False, None
    ips = _resolve_ips(host)
    if not ips:
        return (not require_dns), None
    if any(_is_blocked_ip(ip) for ip in ips):
        return False, None
    return True, ips[0]
