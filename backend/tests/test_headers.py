"""Tests for app.api.headers: security headers, API no-store, CSRF, OpenAPI lock."""

import pytest


@pytest.mark.asyncio
async def test_api_responses_carry_security_headers_and_no_store(client):
    resp = await client.get("/api/health")
    assert resp.status_code == 200
    assert "default-src 'self'" in resp.headers["content-security-policy"]
    assert "frame-ancestors 'none'" in resp.headers["content-security-policy"]
    assert "object-src 'none'" in resp.headers["content-security-policy"]
    assert "base-uri 'none'" in resp.headers["content-security-policy"]
    assert resp.headers["x-content-type-options"] == "nosniff"
    assert resp.headers["referrer-policy"] == "same-origin"
    assert resp.headers["strict-transport-security"] == "max-age=31536000"
    assert resp.headers["cache-control"] == "no-store, private"


@pytest.mark.asyncio
async def test_non_api_responses_carry_security_headers_without_forcing_no_store(
    client,
):
    resp = await client.get("/sw.js")
    assert "content-security-policy" in resp.headers
    assert resp.headers["x-content-type-options"] == "nosniff"
    assert resp.headers["strict-transport-security"] == "max-age=31536000"
    assert resp.headers.get("cache-control") != "no-store, private"


@pytest.mark.asyncio
async def test_openapi_and_docs_are_disabled(client):
    for path in ("/api/docs", "/api/redoc", "/api/openapi.json"):
        resp = await client.get(path)
        assert resp.status_code == 404, f"{path} should not be exposed"


@pytest.mark.asyncio
@pytest.mark.parametrize("site", ["cross-site", "same-site"])
async def test_csrf_blocks_disallowed_sec_fetch_site_on_mutations(client, site):
    resp = await client.post(
        "/api/settings/test-ntfy",
        headers={"Sec-Fetch-Site": site},
    )
    assert resp.status_code == 403
    assert "Cross-origin" in resp.json()["detail"]
    # Blocked responses still carry security headers + no-store
    assert resp.headers["x-content-type-options"] == "nosniff"
    assert resp.headers["cache-control"] == "no-store, private"


@pytest.mark.asyncio
async def test_csrf_allows_same_origin_and_none_sec_fetch_site(client):
    for site in ("same-origin", "none"):
        resp = await client.post(
            "/api/settings/test-ntfy",
            headers={"Sec-Fetch-Site": site},
        )
        # Reaches route handler (422 unconfigured topic, not 403)
        assert resp.status_code != 403


@pytest.mark.asyncio
async def test_csrf_blocks_mismatched_origin_header(client):
    resp = await client.post(
        "/api/settings/test-ntfy",
        headers={"Origin": "https://evil.example", "Host": "backup.example"},
    )
    assert resp.status_code == 403


@pytest.mark.asyncio
async def test_csrf_allows_matching_origin_header(client):
    resp = await client.post(
        "/api/settings/test-ntfy",
        headers={"Origin": "https://backup.example", "Host": "backup.example"},
    )
    assert resp.status_code != 403


@pytest.mark.asyncio
async def test_csrf_blocks_non_json_content_type_on_mutations(client):
    resp = await client.put(
        "/api/settings",
        content=b"a=1",
        headers={"Content-Type": "application/x-www-form-urlencoded"},
    )
    assert resp.status_code == 415
    assert "application/json" in resp.json()["detail"]


@pytest.mark.asyncio
async def test_csrf_allows_json_content_type_with_charset(client):
    resp = await client.post(
        "/api/settings/test-ntfy",
        content=b"{}",
        headers={"Content-Type": "application/json; charset=utf-8"},
    )
    assert resp.status_code != 415


@pytest.mark.asyncio
async def test_csrf_does_not_block_safe_get_requests(client):
    resp = await client.get(
        "/api/health",
        headers={"Sec-Fetch-Site": "cross-site", "Origin": "https://evil.example"},
    )
    assert resp.status_code == 200
