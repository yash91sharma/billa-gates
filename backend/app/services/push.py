"""Web Push subscription storage, VAPID key persistence, and async delivery."""

import asyncio
import hashlib
import json
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Literal

import httpx
from pydantic import SecretStr
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core import config as config_module
from app.core.crypto import SecretKeyError, open_secret, seal_secret
from app.core.logging import get_logger, log_call
from app.core.net import safe_async_transport
from app.core.time import utcnow_naive
from app.db.models import PushSubscription, VapidConfig
from app.services.webpush import (
    VapidKeys,
    WebPushError,
    encrypt_payload,
    generate_vapid_keys,
    is_valid_push_endpoint,
    vapid_auth_header,
)

logger = get_logger(__name__)

VAPID_ROW_ID = 1
MAX_SUBSCRIPTIONS = 20
MAX_CALLS = 10
TIMEOUT_SECONDS = 10.0
TTL_SECONDS = 86_400

Priority = Literal["default", "high"]
_Outcome = Literal["sent", "stale", "failed"]
SendStatus = Literal["sent", "no_subscriptions", "failed"]


class SubscriptionLimitError(Exception):
    """There are already MAX_SUBSCRIPTIONS subscribed devices."""


@dataclass(frozen=True)
class PushMessage:
    title: str
    body: str
    path: str = "/"
    priority: Priority = "default"


@dataclass(frozen=True)
class SubscriptionItem:
    id: int
    endpoint_hash: str
    label: str
    created_at: datetime


@dataclass(frozen=True)
class _Target:
    id: int
    endpoint: str
    p256dh: str
    auth: str


def endpoint_hash(endpoint: str) -> str:
    return hashlib.sha256(endpoint.encode()).hexdigest()


def _to_item(row: PushSubscription) -> SubscriptionItem:
    return SubscriptionItem(
        id=row.id,
        endpoint_hash=row.endpoint_hash,
        label=row.label,
        created_at=row.created_at.replace(tzinfo=timezone.utc),
    )


async def _vapid_in_session(
    session: AsyncSession, secret_key: SecretStr | None
) -> VapidKeys:
    row = await session.get(VapidConfig, VAPID_ROW_ID)
    if row is None:
        keys = generate_vapid_keys()
        session.add(
            VapidConfig(
                id=VAPID_ROW_ID,
                public_key=keys.public_key,
                private_key=seal_secret(keys.private_key, secret_key),
            )
        )
        try:
            await session.commit()
            return keys
        except IntegrityError:
            await session.rollback()
            row = await session.get(VapidConfig, VAPID_ROW_ID)
            if row is None:
                raise
    return VapidKeys(
        public_key=row.public_key,
        private_key=open_secret(row.private_key, secret_key),
    )


@log_call
async def get_or_create_vapid(
    factory: async_sessionmaker[AsyncSession], secret_key: SecretStr | None
) -> VapidKeys:
    """Load the VAPID keypair, generating and saving one on first read."""
    async with factory() as session:
        return await _vapid_in_session(session, secret_key)


@log_call
async def list_subscriptions(
    factory: async_sessionmaker[AsyncSession],
) -> list[SubscriptionItem]:
    """Return subscribed devices ordered oldest first."""
    async with factory() as session:
        rows = (
            (
                await session.execute(
                    select(PushSubscription).order_by(
                        PushSubscription.created_at, PushSubscription.id
                    )
                )
            )
            .scalars()
            .all()
        )
        return [_to_item(row) for row in rows]


@log_call
async def save_subscription(
    factory: async_sessionmaker[AsyncSession],
    endpoint: str,
    p256dh: str,
    auth: str,
    label: str,
    secret_key: SecretStr | None,
) -> SubscriptionItem:
    """Create or update a device push subscription keyed by `endpoint_hash`."""
    digest = endpoint_hash(endpoint)
    sealed_endpoint = seal_secret(endpoint, secret_key)
    sealed_p256dh = seal_secret(p256dh, secret_key)
    sealed_auth = seal_secret(auth, secret_key)

    async with factory() as session:
        row = (
            (
                await session.execute(
                    select(PushSubscription).where(
                        PushSubscription.endpoint_hash == digest
                    )
                )
            )
            .scalars()
            .first()
        )
        if row is None:
            existing_ids = (
                (await session.execute(select(PushSubscription.id))).scalars().all()
            )
            if len(existing_ids) >= MAX_SUBSCRIPTIONS:
                raise SubscriptionLimitError
            row = PushSubscription(
                endpoint_hash=digest,
                endpoint=sealed_endpoint,
                p256dh=sealed_p256dh,
                auth=sealed_auth,
                label=label,
                created_at=utcnow_naive(),
            )
            session.add(row)
        else:
            row.endpoint = sealed_endpoint
            row.p256dh = sealed_p256dh
            row.auth = sealed_auth
            row.label = label
        try:
            await session.commit()
        except IntegrityError:
            await session.rollback()
            row = (
                (
                    await session.execute(
                        select(PushSubscription).where(
                            PushSubscription.endpoint_hash == digest
                        )
                    )
                )
                .scalars()
                .first()
            )
            if row is None:
                raise
            row.endpoint = sealed_endpoint
            row.p256dh = sealed_p256dh
            row.auth = sealed_auth
            row.label = label
            await session.commit()
        await session.refresh(row)
        return _to_item(row)


@log_call
async def delete_subscription(
    factory: async_sessionmaker[AsyncSession], subscription_id: int
) -> bool:
    """Delete a subscription by ID; return False if missing."""
    async with factory() as session:
        row = await session.get(PushSubscription, subscription_id)
        if row is None:
            return False
        await session.delete(row)
        await session.commit()
        return True


async def _load_targets(
    factory: async_sessionmaker[AsyncSession], secret_key: SecretStr | None
) -> tuple[VapidKeys, list[_Target]] | None:
    async with factory() as session:
        rows = (
            (
                await session.execute(
                    select(PushSubscription).order_by(PushSubscription.id)
                )
            )
            .scalars()
            .all()
        )
        if not rows:
            return None
        vapid = await _vapid_in_session(session, secret_key)
        targets = [
            _Target(
                id=row.id,
                endpoint=open_secret(row.endpoint, secret_key),
                p256dh=open_secret(row.p256dh, secret_key),
                auth=open_secret(row.auth, secret_key),
            )
            for row in rows
        ]
        return vapid, targets


async def _delete_ids(
    factory: async_sessionmaker[AsyncSession], ids: list[int]
) -> None:
    async with factory() as session:
        await session.execute(
            delete(PushSubscription).where(PushSubscription.id.in_(ids))
        )
        await session.commit()


async def _send_one(
    client: httpx.AsyncClient,
    semaphore: asyncio.Semaphore,
    vapid: VapidKeys,
    target: _Target,
    payload: bytes,
    urgency: str,
    push_test_url: str | None,
) -> _Outcome:
    if not await asyncio.to_thread(
        is_valid_push_endpoint, target.endpoint, push_test_url
    ):
        logger.warning("blocked Web Push endpoint for subscription %d", target.id)
        return "failed"
    now_epoch = int(time.time())
    try:
        headers = {
            "Authorization": vapid_auth_header(vapid, target.endpoint, now_epoch),
            "Content-Type": "application/octet-stream",
            "Content-Encoding": "aes128gcm",
            "TTL": str(TTL_SECONDS),
            "Urgency": urgency,
        }
        body = encrypt_payload(payload, target.p256dh, target.auth)
    except WebPushError as error:
        logger.warning(
            "cannot encrypt Web Push message for subscription %d: %s", target.id, error
        )
        return "failed"

    async with semaphore:
        try:
            response = await client.post(target.endpoint, content=body, headers=headers)
        except httpx.HTTPError as error:
            logger.warning("Web Push delivery failed: %s", type(error).__name__)
            return "failed"

    if 200 <= response.status_code < 300:
        return "sent"
    if response.status_code in (404, 410):
        return "stale"
    logger.warning("Web Push relay returned HTTP %d", response.status_code)
    return "failed"


@log_call
async def send_all(
    message: PushMessage, factory: async_sessionmaker[AsyncSession]
) -> SendStatus:
    """Encrypt and fan out `message` to all subscribed devices, pruning 404/410 rows."""
    cfg = config_module.settings
    try:
        loaded = await _load_targets(factory, cfg.bg_secret_key)
    except SecretKeyError as error:
        logger.error("cannot open Web Push secrets: %s", error)
        return "failed"
    if loaded is None:
        return "no_subscriptions"

    vapid, targets = loaded
    payload = json.dumps(
        {"title": message.title, "body": message.body, "path": message.path}
    ).encode("utf-8")
    urgency = "high" if message.priority == "high" else "normal"
    semaphore = asyncio.Semaphore(MAX_CALLS)
    transport = None if cfg.bg_push_test_url else safe_async_transport()

    async with httpx.AsyncClient(
        timeout=TIMEOUT_SECONDS,
        follow_redirects=False,
        trust_env=False,
        transport=transport,
    ) as client:
        outcomes = await asyncio.gather(
            *(
                _send_one(
                    client,
                    semaphore,
                    vapid,
                    target,
                    payload,
                    urgency,
                    cfg.bg_push_test_url,
                )
                for target in targets
            )
        )

    stale_ids = [
        target.id
        for target, outcome in zip(targets, outcomes, strict=True)
        if outcome == "stale"
    ]
    if stale_ids:
        await _delete_ids(factory, stale_ids)
        logger.info("pruned %d expired Web Push subscription(s)", len(stale_ids))
    return "sent" if any(outcome == "sent" for outcome in outcomes) else "failed"
