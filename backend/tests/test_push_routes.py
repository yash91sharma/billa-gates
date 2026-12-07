"""Tests for /api/push endpoints."""

import os
from unittest.mock import AsyncMock, patch

import pytest
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

from app.core.config import Settings
from app.services.webpush import b64url_encode


def _gen_sub_keys() -> tuple[str, str]:
    priv = ec.generate_private_key(ec.SECP256R1())
    pub = priv.public_key().public_bytes(Encoding.X962, PublicFormat.UncompressedPoint)
    return b64url_encode(pub), b64url_encode(os.urandom(16))


@pytest.mark.asyncio
async def test_push_routes_require_auth(anon_client):
    assert (await anon_client.get("/api/push")).status_code == 401
    assert (await anon_client.post("/api/push/test")).status_code == 401


@pytest.mark.asyncio
async def test_push_state_subscribe_test_and_delete(client):
    # Initial state generates VAPID keypair and returns empty subscriptions
    state = await client.get("/api/push")
    assert state.status_code == 200
    body = state.json()
    assert len(body["vapid_public_key"]) >= 80
    assert body["subscriptions"] == []

    # Test push with no subscriptions -> 400
    no_sub = await client.post("/api/push/test")
    assert no_sub.status_code == 400

    # Invalid endpoint -> 400
    p256dh, auth = _gen_sub_keys()
    bad_ep = await client.post(
        "/api/push/subscriptions",
        json={
            "endpoint": "https://evil.example.com/push",
            "keys": {"p256dh": p256dh, "auth": auth},
            "label": "Evil",
        },
    )
    assert bad_ep.status_code == 400

    # Valid subscription (using test URL override)
    fake_settings = Settings(_env_file=None, bg_push_test_url="http://127.0.0.1:9999")
    with patch("app.core.config.settings", fake_settings):
        added = await client.post(
            "/api/push/subscriptions",
            json={
                "endpoint": "http://127.0.0.1:9999/push/dev1",
                "keys": {"p256dh": p256dh, "auth": auth},
                "label": "Pixel 10 Pro",
            },
        )
    assert added.status_code == 201
    sub = added.json()
    assert sub["label"] == "Pixel 10 Pro"
    assert "endpoint" not in sub  # raw endpoint is never exposed back
    assert len(sub["endpoint_hash"]) == 64

    # Test push returns 204 when delivered, 502 when relay rejects
    with patch("app.api.routes.push.send_all", new=AsyncMock(return_value="sent")):
        assert (await client.post("/api/push/test")).status_code == 204
    with patch("app.api.routes.push.send_all", new=AsyncMock(return_value="failed")):
        assert (await client.post("/api/push/test")).status_code == 502

    # Delete subscription -> 204, second time -> 404
    assert (
        await client.delete(f"/api/push/subscriptions/{sub['id']}")
    ).status_code == 204
    assert (
        await client.delete(f"/api/push/subscriptions/{sub['id']}")
    ).status_code == 404


@pytest.mark.asyncio
async def test_add_subscription_offloads_endpoint_validation_to_thread(client):
    import asyncio

    calls: list[str] = []
    real_to_thread = asyncio.to_thread

    async def spy_to_thread(func, /, *args, **kwargs):
        calls.append(getattr(func, "__name__", repr(func)))
        return await real_to_thread(func, *args, **kwargs)

    p256dh, auth = _gen_sub_keys()
    fake_settings = Settings(_env_file=None, bg_push_test_url="http://127.0.0.1:9999")
    with (
        patch("app.core.config.settings", fake_settings),
        patch("app.api.routes.push.asyncio.to_thread", side_effect=spy_to_thread),
    ):
        resp = await client.post(
            "/api/push/subscriptions",
            json={
                "endpoint": "http://127.0.0.1:9999/push/thread-test",
                "keys": {"p256dh": p256dh, "auth": auth},
                "label": "Desktop",
            },
        )
    assert resp.status_code == 201
    assert "is_valid_push_endpoint" in calls
