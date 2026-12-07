"""Tests for app.services.push — VAPID storage, subscription CRUD, fan-out & pruning."""

import os
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from pydantic import SecretStr
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.core.config import Settings
from app.core.crypto import ENCRYPTED_PREFIX, MIN_SECRET_KEY_LENGTH, reseal_secrets
from app.db.models import PushSubscription, VapidConfig
from app.services.push import (
    MAX_SUBSCRIPTIONS,
    PushMessage,
    SubscriptionLimitError,
    delete_subscription,
    get_or_create_vapid,
    list_subscriptions,
    save_subscription,
    send_all,
)
from app.services.webpush import b64url_encode


def _gen_sub_keys() -> tuple[str, str]:
    priv = ec.generate_private_key(ec.SECP256R1())
    pub = priv.public_key().public_bytes(Encoding.X962, PublicFormat.UncompressedPoint)
    return b64url_encode(pub), b64url_encode(os.urandom(16))


@pytest.mark.asyncio
async def test_vapid_and_subscriptions_encrypted_at_rest_and_resealed(engine):
    factory = async_sessionmaker(engine, expire_on_commit=False)
    key = SecretStr("k" * MIN_SECRET_KEY_LENGTH)

    # Create without key (plaintext), then reseal upgrades both tables
    vapid1 = await get_or_create_vapid(factory, None)
    p256dh, auth = _gen_sub_keys()
    item = await save_subscription(
        factory,
        "https://fcm.googleapis.com/fcm/send/dev1",
        p256dh,
        auth,
        "Pixel",
        None,
    )
    assert item.label == "Pixel"

    updated = await reseal_secrets(factory, key)
    assert updated == 2

    async with factory() as s:
        vrow = await s.get(VapidConfig, 1)
        assert vrow is not None
        assert vrow.private_key.startswith(ENCRYPTED_PREFIX)
        sub = (await s.execute(select(PushSubscription))).scalars().first()
        assert sub is not None
        assert sub.endpoint.startswith(ENCRYPTED_PREFIX)
        assert sub.p256dh.startswith(ENCRYPTED_PREFIX)
        assert sub.auth.startswith(ENCRYPTED_PREFIX)

    # Reading back with key returns original VAPID keys
    vapid2 = await get_or_create_vapid(factory, key)
    assert vapid2 == vapid1


@pytest.mark.asyncio
async def test_subscription_upsert_limit_and_delete(engine):
    factory = async_sessionmaker(engine, expire_on_commit=False)
    p256dh, auth = _gen_sub_keys()

    # Upsert on same endpoint updates label without duplicating row
    first = await save_subscription(
        factory, "https://fcm.googleapis.com/fcm/send/a", p256dh, auth, "Phone", None
    )
    second = await save_subscription(
        factory, "https://fcm.googleapis.com/fcm/send/a", p256dh, auth, "Phone 2", None
    )
    assert first.id == second.id
    assert second.label == "Phone 2"
    assert len(await list_subscriptions(factory)) == 1

    # Fill up to MAX_SUBSCRIPTIONS
    for i in range(1, MAX_SUBSCRIPTIONS):
        await save_subscription(
            factory,
            f"https://fcm.googleapis.com/fcm/send/dev-{i}",
            p256dh,
            auth,
            f"Device {i}",
            None,
        )
    with pytest.raises(SubscriptionLimitError):
        await save_subscription(
            factory,
            "https://fcm.googleapis.com/fcm/send/overflow",
            p256dh,
            auth,
            "Overflow",
            None,
        )

    assert await delete_subscription(factory, first.id) is True
    assert await delete_subscription(factory, first.id) is False


@pytest.mark.asyncio
async def test_send_all_delivers_sets_urgency_and_prunes_stale_410(engine):
    factory = async_sessionmaker(engine, expire_on_commit=False)
    p256dh, auth = _gen_sub_keys()

    # No subscriptions -> no_subscriptions
    msg = PushMessage(
        title="Backup failed: Photos",
        body="Exit code 1",
        path="/runs/r1",
        priority="high",
    )
    assert await send_all(msg, factory) == "no_subscriptions"

    await save_subscription(
        factory, "http://127.0.0.1:9999/push/good", p256dh, auth, "Good", None
    )
    await save_subscription(
        factory, "http://127.0.0.1:9999/push/gone", p256dh, auth, "Gone", None
    )

    seen_headers: list[dict[str, str]] = []

    async def fake_post(url, *, content, headers):
        seen_headers.append(headers)
        resp = MagicMock()
        resp.status_code = 410 if url.endswith("/gone") else 201
        return resp

    mock_http = AsyncMock()
    mock_http.__aenter__.return_value = mock_http
    mock_http.post.side_effect = fake_post

    fake_settings = Settings(_env_file=None, bg_push_test_url="http://127.0.0.1:9999")
    with (
        patch("app.core.config.settings", fake_settings),
        patch("httpx.AsyncClient", return_value=mock_http),
    ):
        status = await send_all(msg, factory)

    assert status == "sent"
    assert len(seen_headers) == 2
    assert all(h["Content-Encoding"] == "aes128gcm" for h in seen_headers)
    assert all(h["Urgency"] == "high" for h in seen_headers)
    assert all(h["TTL"] == "86400" for h in seen_headers)

    # Stale 410 row was automatically pruned; good row stays
    remaining = await list_subscriptions(factory)
    assert [r.label for r in remaining] == ["Good"]


@pytest.mark.asyncio
async def test_vapid_and_subscription_recover_from_concurrent_integrity_error(engine):
    from sqlalchemy.exc import IntegrityError
    from sqlalchemy.ext.asyncio import AsyncSession

    from app.services.push import get_or_create_vapid, save_subscription

    factory = async_sessionmaker(engine, expire_on_commit=False)

    # First seed a VAPID row via another writer, then simulate a race where
    # session.get returned None on first call and commit raised IntegrityError.
    seeded = await get_or_create_vapid(factory, None)
    real_get = AsyncSession.get
    real_commit = AsyncSession.commit
    first_get = {"done": False}
    first_commit = {"done": False}

    async def racing_get(self, entity, ident, *a, **kw):
        if not first_get["done"]:
            first_get["done"] = True
            return None
        return await real_get(self, entity, ident, *a, **kw)

    async def racing_commit(self, *a, **kw):
        if not first_commit["done"]:
            first_commit["done"] = True
            raise IntegrityError("INSERT", {}, Exception("UNIQUE constraint"))
        return await real_commit(self, *a, **kw)

    with (
        patch.object(AsyncSession, "get", racing_get),
        patch.object(AsyncSession, "commit", racing_commit),
    ):
        recovered = await get_or_create_vapid(factory, None)
    assert recovered.public_key == seeded.public_key

    # Now verify save_subscription recovers from a concurrent duplicate insert
    p256dh, auth = _gen_sub_keys()
    endpoint = "https://fcm.googleapis.com/fcm/send/race-dev"
    await save_subscription(factory, endpoint, p256dh, auth, "OldLabel", None)

    first_sub_commit = {"done": False}

    async def racing_sub_commit(self, *a, **kw):
        if not first_sub_commit["done"]:
            first_sub_commit["done"] = True
            raise IntegrityError("INSERT", {}, Exception("UNIQUE constraint"))
        return await real_commit(self, *a, **kw)

    with patch.object(AsyncSession, "commit", racing_sub_commit):
        updated = await save_subscription(
            factory, endpoint, p256dh, auth, "NewLabel", None
        )
    assert updated.label == "NewLabel"
