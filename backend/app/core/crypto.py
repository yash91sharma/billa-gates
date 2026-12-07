"""Fernet encryption at rest for DB values protected by BG_SECRET_KEY."""

import base64
import hashlib
from functools import lru_cache

from cryptography.fernet import Fernet, InvalidToken
from pydantic import SecretStr
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.logging import get_logger, log_call
from app.db.models import ADMIN_ID, Admin, BackupJob, PushSubscription, VapidConfig

logger = get_logger(__name__)

ENCRYPTED_PREFIX = "enc:v2:"
MIN_SECRET_KEY_LENGTH = 32
KEYGEN_CMD = "openssl rand -base64 32"
_SCRYPT_SALT = b"bg-secret-key-v2"


class SecretKeyError(Exception):
    """A stored secret cannot be decrypted with BG_SECRET_KEY."""


@lru_cache(maxsize=8)
def _fernet_v2(raw_key: str) -> Fernet:
    digest = hashlib.scrypt(
        raw_key.encode(), salt=_SCRYPT_SALT, n=2**14, r=8, p=1, dklen=32
    )
    return Fernet(base64.urlsafe_b64encode(digest))


def seal_secret(secret: str, key: SecretStr | None) -> str:
    """Encrypt `secret` for DB storage when `key` is set, else return it unchanged."""
    if key is None:
        return secret
    token = _fernet_v2(key.get_secret_value()).encrypt(secret.encode()).decode()
    return f"{ENCRYPTED_PREFIX}{token}"


def open_secret(stored: str, key: SecretStr | None) -> str:
    """Decrypt an `enc:v2:` value. Plaintext values pass through unchanged."""
    if not stored.startswith(ENCRYPTED_PREFIX):
        return stored
    if key is None:
        raise SecretKeyError("BG_SECRET_KEY is required to read the stored secret")
    token = stored.removeprefix(ENCRYPTED_PREFIX).encode()
    try:
        return _fernet_v2(key.get_secret_value()).decrypt(token).decode()
    except InvalidToken:
        raise SecretKeyError("BG_SECRET_KEY cannot decrypt the stored secret") from None


def _reseal_value(stored: str, key: SecretStr) -> str | None:
    if stored.startswith(ENCRYPTED_PREFIX):
        # Verify the configured BG_SECRET_KEY can open existing sealed values
        # at startup rather than failing lazily on the first backup or login.
        open_secret(stored, key)
        return None
    return seal_secret(stored, key)


@log_call
async def reseal_secrets(
    factory: async_sessionmaker[AsyncSession], key: SecretStr | None
) -> int:
    """Upgrade plaintext secrets in the database to `enc:v2:` at startup."""
    if key is None:
        logger.warning(
            "BG_SECRET_KEY is not set. Restic passwords and auth/push secrets stay "
            "in plaintext in SQLite. Generate a key with: %s",
            KEYGEN_CMD,
        )
        return 0

    updated = 0
    try:
        async with factory() as session:
            result = await session.execute(select(BackupJob))
            for job in result.scalars().all():
                sealed = _reseal_value(job.restic_password, key)
                if sealed is not None:
                    job.restic_password = sealed
                    updated += 1

            admin = await session.get(Admin, ADMIN_ID)
            if admin is not None:
                sealed = _reseal_value(admin.totp_secret, key)
                if sealed is not None:
                    admin.totp_secret = sealed
                    updated += 1

            vapid = await session.get(VapidConfig, 1)
            if vapid is not None:
                sealed = _reseal_value(vapid.private_key, key)
                if sealed is not None:
                    vapid.private_key = sealed
                    updated += 1

            subs = (await session.execute(select(PushSubscription))).scalars().all()
            for sub in subs:
                changed = False
                for field in ("endpoint", "p256dh", "auth"):
                    sealed = _reseal_value(getattr(sub, field), key)
                    if sealed is not None:
                        setattr(sub, field, sealed)
                        changed = True
                if changed:
                    updated += 1

            if updated:
                await session.commit()
    except SecretKeyError as error:
        logger.error("Cannot re-seal stored secrets: %s. Check BG_SECRET_KEY.", error)
        return 0
    if updated:
        logger.info("re-sealed %d secret record(s) with BG_SECRET_KEY", updated)
    return updated
