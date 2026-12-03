"""One-time startup setup token (in memory only)."""

import hmac
import secrets
from typing import Self

from app.core.logging import get_logger

logger = get_logger(__name__)

TOKEN_BYTES = 32


class SetupToken:
    def __init__(self, value: str | None) -> None:
        self.value = value
        self.pending_secret: str | None = None

    @classmethod
    def for_startup(cls, *, admin_exists: bool) -> Self:
        """Mint and log a one-time setup token if no admin has been configured yet."""
        if admin_exists:
            return cls(None)
        value = secrets.token_urlsafe(TOKEN_BYTES)
        logger.warning(
            "No admin is set up. Open Billa-Gates and use this setup token: %s",
            value,
        )
        return cls(value)

    def check(self, token: str) -> bool:
        """Constant-time check against the active setup token."""
        if self.value is None:
            return False
        return hmac.compare_digest(self.value.encode(), token.encode())

    def use(self) -> None:
        """Invalidate the setup token once setup completes."""
        self.value = None
        self.pending_secret = None
