"""Single-admin DB operations."""

import base64
import secrets

from sqlalchemy import delete, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.logging import get_logger, log_call
from app.db.models import (
    ADMIN_ID,
    Admin,
    AuthSession,
    Passkey,
    PushSubscription,
    _utcnow,
)

logger = get_logger(__name__)


def new_passkey_user_id() -> str:
    """Create a 22-char unpadded base64url WebAuthn user handle (16 random bytes)."""
    return base64.urlsafe_b64encode(secrets.token_bytes(16)).rstrip(b"=").decode()


@log_call
async def has_admin(factory: async_sessionmaker[AsyncSession]) -> bool:
    """True when the singleton admin row exists."""
    async with factory() as session:
        return await session.get(Admin, ADMIN_ID) is not None


@log_call
async def load_admin(factory: async_sessionmaker[AsyncSession]) -> Admin | None:
    """Load the singleton admin row, or None if setup has not completed."""
    async with factory() as session:
        return await session.get(Admin, ADMIN_ID)


@log_call
async def create_admin(
    factory: async_sessionmaker[AsyncSession],
    password_hash: str,
    totp_secret: str,
    totp_step: int,
) -> bool:
    """Insert the singleton admin row; return False if one already exists."""
    async with factory() as session:
        session.add(
            Admin(
                id=ADMIN_ID,
                password_hash=password_hash,
                totp_secret=totp_secret,
                last_totp_step=totp_step,
                passkey_user_id=new_passkey_user_id(),
                created_at=_utcnow(),
            )
        )
        try:
            await session.commit()
        except IntegrityError:
            await session.rollback()
            return False
    return True


@log_call
async def use_totp_step(factory: async_sessionmaker[AsyncSession], step: int) -> bool:
    """Atomically advance `last_totp_step` so a TOTP code cannot be replayed."""
    async with factory() as session:
        result = await session.execute(
            update(Admin)
            .where(Admin.id == ADMIN_ID)
            .where((Admin.last_totp_step.is_(None)) | (Admin.last_totp_step < step))
            .values(last_totp_step=step)
        )
        await session.commit()
        return (result.rowcount or 0) == 1


@log_call
async def reset_admin(factory: async_sessionmaker[AsyncSession]) -> None:
    """Delete admin, sessions (and later passkeys + push subscriptions).

    Backup jobs, runs, settings, and restic repositories are never touched.
    """
    async with factory() as session:
        await session.execute(delete(AuthSession))
        await session.execute(delete(Passkey))
        await session.execute(delete(PushSubscription))
        await session.execute(delete(Admin))
        await session.commit()
    logger.warning("admin credentials and sessions were reset")
