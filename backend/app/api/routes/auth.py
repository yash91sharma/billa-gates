"""Auth routes: state, first-time setup, login, and logout."""

from collections.abc import Generator
from contextlib import contextmanager
from datetime import datetime, timezone

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field

from app.api.deps import (
    AuthRuntimeDep,
    BrowserCookie,
    SessionFactoryDep,
    bearer_token,
    clear_browser_cookie,
    set_browser_cookie,
)
from app.api.routes.passkeys import (
    AuthenticationCredentialIn,
    PasskeyLoginOptionsOut,
)
from app.auth import sessions, totp
from app.auth.admin import create_admin, has_admin, load_admin, use_totp_step
from app.auth.passkeys import (
    PasskeyError,
    PasskeyNotFoundError,
    begin_authentication,
    finish_authentication,
    has_passkeys,
    rp_id_from_host,
    webauthn_origin,
)
from app.auth.password import MIN_LENGTH, hash_password, verify_password
from app.auth.state import AuthRuntime
from app.core import config as config_module
from app.core.crypto import SecretKeyError, open_secret, seal_secret
from app.core.logging import get_logger, log_call

logger = get_logger(__name__)
router = APIRouter(prefix="/auth", tags=["auth"])

IDLE_TIMEOUT_SECONDS = int(sessions.MAX_IDLE.total_seconds())
LOGIN_FAILED = "The password or the TOTP code is not correct"
PASSKEY_LOGIN_FAILED = "Passkey login failed. Try again or use password and TOTP."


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


def _too_many_attempts(retry_after: int) -> HTTPException:
    return HTTPException(
        status_code=429,
        detail="Too many failed attempts. Try again later.",
        headers={"Retry-After": str(retry_after)},
    )


@contextmanager
def auth_attempt(runtime: AuthRuntime) -> Generator[None]:
    """Run one setup/login verification at a time; 429 if another is in flight."""
    with runtime.login_limit.attempt() as acquired:
        if not acquired:
            raise _too_many_attempts(1)
        yield


def check_limit(runtime: AuthRuntime) -> None:
    retry_after = runtime.login_limit.retry_after()
    if retry_after is not None:
        raise _too_many_attempts(retry_after)


async def _check_setup_token(
    factory: SessionFactoryDep, runtime: AuthRuntime, token: str
) -> None:
    check_limit(runtime)
    if await has_admin(factory):
        raise HTTPException(status_code=409, detail="The admin is already set up")
    if not runtime.setup_token.check(token):
        runtime.login_limit.failure()
        raise HTTPException(status_code=403, detail="The setup token is not correct")


async def _issue_session(
    factory: SessionFactoryDep,
    response: Response,
    bg_browser: str | None,
    *,
    has_keys: bool,
) -> AuthSessionOut:
    """Reuse a valid browser cookie (or create a new one) and mint a tab token."""
    if bg_browser is not None and sessions.is_valid_browser_token(bg_browser):
        browser_token = bg_browser
    else:
        browser_token = sessions.new_browser_token()
        set_browser_cookie(response, browser_token)
    tab_token, expires = await sessions.create_session(factory, browser_token)
    return AuthSessionOut(
        setup_required=False,
        logged_in=True,
        has_passkeys=has_keys,
        expires_at=expires,
        tab_token=tab_token,
    )


@router.get("/state", response_model=AuthState)
@log_call
async def state(
    request: Request,
    factory: SessionFactoryDep,
    bg_browser: BrowserCookie = None,
) -> AuthState:
    tab_token = bearer_token(request.headers.get("authorization"))
    row = (
        await sessions.get_valid_session(factory, bg_browser, tab_token)
        if bg_browser is not None and tab_token is not None
        else None
    )
    expires_at = (
        row.expires_at.replace(tzinfo=timezone.utc) if row is not None else None
    )
    return AuthState(
        setup_required=not await has_admin(factory),
        logged_in=row is not None,
        has_passkeys=await has_passkeys(
            factory, rp_id_from_host(request.headers.get("host"))
        ),
        expires_at=expires_at,
    )


@router.post("/setup/begin", response_model=SetupBeginOut)
@log_call
async def setup_begin(
    body: SetupBeginIn,
    factory: SessionFactoryDep,
    runtime: AuthRuntimeDep,
) -> SetupBeginOut:
    """Generate a pending TOTP secret kept in memory until setup finish."""
    with auth_attempt(runtime):
        await _check_setup_token(factory, runtime, body.token)
        secret = totp.new_secret()
        runtime.setup_token.pending_secret = secret
        uri = totp.provisioning_uri(secret)
        return SetupBeginOut(
            totp_secret=secret, otpauth_uri=uri, qr_svg=totp.qr_svg(uri)
        )


@router.post("/setup/finish", response_model=AuthSessionOut)
@log_call
async def setup_finish(
    body: SetupFinishIn,
    factory: SessionFactoryDep,
    runtime: AuthRuntimeDep,
    response: Response,
    bg_browser: BrowserCookie = None,
) -> AuthSessionOut:
    """Persist the admin, invalidate the setup token, and start a tab session."""
    with auth_attempt(runtime):
        await _check_setup_token(factory, runtime, body.token)
        secret = runtime.setup_token.pending_secret
        if secret is None:
            raise HTTPException(status_code=400, detail="Start the setup first")
        step = totp.verify(secret, body.totp_code, last_step=None)
        if step is None:
            runtime.login_limit.failure()
            raise HTTPException(status_code=400, detail="The TOTP code is not correct")

        stored_secret = seal_secret(secret, config_module.settings.bg_secret_key)
        created = await create_admin(
            factory, hash_password(body.password), stored_secret, step
        )
        if not created:
            raise HTTPException(status_code=409, detail="The admin is already set up")
        runtime.setup_token.use()
        runtime.login_limit.success()
        logger.info("admin setup completed")
        return await _issue_session(factory, response, bg_browser, has_keys=False)


@router.post("/login", response_model=AuthSessionOut)
@log_call
async def login(
    body: LoginIn,
    request: Request,
    factory: SessionFactoryDep,
    runtime: AuthRuntimeDep,
    response: Response,
    bg_browser: BrowserCookie = None,
) -> AuthSessionOut:
    """Authenticate with password + TOTP code; all failures look identical."""
    with auth_attempt(runtime):
        check_limit(runtime)
        admin = await load_admin(factory)
        if admin is None:
            raise HTTPException(status_code=409, detail="Set up the admin first")

        try:
            totp_secret = open_secret(
                admin.totp_secret, config_module.settings.bg_secret_key
            )
        except SecretKeyError as error:
            logger.error("cannot open stored TOTP secret: %s", error)
            raise HTTPException(
                status_code=500,
                detail="Cannot read the TOTP secret. Check BG_SECRET_KEY.",
            ) from None

        # Evaluate both checks so response timing never reveals which half failed.
        password_ok = verify_password(admin.password_hash, body.password)
        step = totp.verify(totp_secret, body.totp_code, admin.last_totp_step)
        if not password_ok or step is None or not await use_totp_step(factory, step):
            runtime.login_limit.failure()
            raise HTTPException(status_code=401, detail=LOGIN_FAILED)

        runtime.login_limit.success()
        logger.info("admin login succeeded")
        return await _issue_session(
            factory,
            response,
            bg_browser,
            has_keys=await has_passkeys(
                factory, rp_id_from_host(request.headers.get("host"))
            ),
        )


@router.post("/passkey/begin", response_model=PasskeyLoginOptionsOut)
@log_call
async def passkey_login_begin(
    request: Request,
    factory: SessionFactoryDep,
    runtime: AuthRuntimeDep,
) -> PasskeyLoginOptionsOut:
    """Create a one-time WebAuthn challenge for 1-tap passkey login."""
    check_limit(runtime)
    retry_after = runtime.passkey_begin_limit.take()
    if retry_after is not None:
        raise _too_many_attempts(retry_after)
    if not await has_admin(factory):
        raise HTTPException(status_code=409, detail="Set up the admin first")
    try:
        rp_id, expected_origin = webauthn_origin(
            request.headers.get("origin"), request.headers.get("host")
        )
        options = await begin_authentication(
            factory, runtime.passkey_challenges, rp_id, expected_origin
        )
    except PasskeyError as error:
        raise HTTPException(status_code=400, detail=str(error)) from None
    return PasskeyLoginOptionsOut.model_validate(options)


@router.post("/passkey/finish", response_model=AuthSessionOut)
@log_call
async def passkey_login_finish(
    body: AuthenticationCredentialIn,
    factory: SessionFactoryDep,
    runtime: AuthRuntimeDep,
    response: Response,
    bg_browser: BrowserCookie = None,
) -> AuthSessionOut:
    """Verify a WebAuthn passkey assertion and start a per-tab session."""
    with auth_attempt(runtime):
        check_limit(runtime)
        if not await has_admin(factory):
            raise HTTPException(status_code=409, detail="Set up the admin first")
        try:
            await finish_authentication(
                factory,
                runtime.passkey_challenges,
                body.model_dump(exclude_none=True),
            )
        except PasskeyNotFoundError:
            runtime.login_limit.failure()
            raise HTTPException(status_code=404, detail="Passkey not found") from None
        except PasskeyError:
            runtime.login_limit.failure()
            raise HTTPException(status_code=401, detail=PASSKEY_LOGIN_FAILED) from None

        runtime.login_limit.success()
        logger.info("passkey login succeeded")
        return await _issue_session(factory, response, bg_browser, has_keys=True)


@router.post("/keepalive", response_model=KeepaliveOut)
@log_call
async def keepalive(
    request: Request,
    factory: SessionFactoryDep,
    bg_browser: BrowserCookie = None,
) -> KeepaliveOut:
    """Extend the active tab session on real user input. Returns 401 when expired."""
    tab_token = bearer_token(request.headers.get("authorization"))
    if bg_browser is None or tab_token is None:
        raise HTTPException(status_code=401, detail="Log in first")
    expires = await sessions.touch_session(factory, bg_browser, tab_token)
    if expires is None:
        raise HTTPException(status_code=401, detail="Log in first")
    return KeepaliveOut(expires_at=expires)


@router.post("/logout", status_code=204)
@log_call
async def logout(
    request: Request,
    factory: SessionFactoryDep,
    response: Response,
    all: bool = False,
    bg_browser: BrowserCookie = None,
) -> None:
    """Delete the current tab session (or all sessions with ?all=true)."""
    tab_token = bearer_token(request.headers.get("authorization"))
    if bg_browser is not None and tab_token is not None:
        if all:
            if (
                await sessions.get_valid_session(factory, bg_browser, tab_token)
                is not None
            ):
                await sessions.delete_all_sessions(factory)
                clear_browser_cookie(response)
        else:
            await sessions.delete_session(factory, bg_browser, tab_token)
