"""Pydantic schemas for /api/auth endpoints."""

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from app.auth import sessions
from app.auth.password import MIN_LENGTH

IDLE_TIMEOUT_SECONDS = int(sessions.MAX_IDLE.total_seconds())


class AuthState(BaseModel):
    setup_required: bool
    logged_in: bool
    has_passkeys: bool = False
    idle_timeout_seconds: int = IDLE_TIMEOUT_SECONDS
    expires_at: datetime | None = None


class AuthSessionOut(AuthState):
    """Returned once on setup finish or login so the tab keeps `tab_token` in RAM."""

    tab_token: str


class KeepaliveOut(BaseModel):
    expires_at: datetime
    idle_timeout_seconds: int = IDLE_TIMEOUT_SECONDS


class SetupBeginIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    token: str = Field(max_length=200)


class SetupBeginOut(BaseModel):
    totp_secret: str
    otpauth_uri: str
    qr_svg: str


class SetupFinishIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    token: str = Field(max_length=200)
    password: str = Field(min_length=MIN_LENGTH, max_length=1024)
    totp_code: str = Field(max_length=16)


class LoginIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    password: str = Field(max_length=1024)
    totp_code: str = Field(max_length=16)
