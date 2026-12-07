"""Tests for /api/auth routes, setup token, TOTP MFA, lockout, and route protection."""

from unittest.mock import patch

import pytest
from pydantic import SecretStr
from pyotp.totp import TOTP
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.auth.limit import MAX_FAILURES
from app.auth.sessions import BROWSER_COOKIE
from app.core.config import Settings
from app.core.crypto import ENCRYPTED_PREFIX, MIN_SECRET_KEY_LENGTH, reseal_secrets
from app.db.models import Admin


@pytest.mark.asyncio
async def test_protected_routes_require_auth_while_health_is_public(anon_client):
    assert (await anon_client.get("/api/health")).status_code == 200
    assert (await anon_client.get("/api/auth/state")).status_code == 200

    for path in (
        "/api/jobs",
        "/api/runs/recent",
        "/api/mounts/sources",
        "/api/mounts/destinations",
        "/api/settings",
    ):
        resp = await anon_client.get(path)
        assert resp.status_code == 401, f"{path} should require auth"


@pytest.mark.asyncio
async def test_setup_login_logout_full_flow(anon_client, auth_runtime, engine):
    # Initial state: setup required
    state = (await anon_client.get("/api/auth/state")).json()
    assert state["setup_required"] is True
    assert state["logged_in"] is False

    token = auth_runtime.setup_token.value
    assert token is not None

    # Wrong setup token -> 403
    bad = await anon_client.post("/api/auth/setup/begin", json={"token": "wrong"})
    assert bad.status_code == 403

    # Correct setup token -> TOTP secret + SVG QR
    begin = await anon_client.post("/api/auth/setup/begin", json={"token": token})
    assert begin.status_code == 200
    data = begin.json()
    totp_secret = data["totp_secret"]
    assert "<svg" in data["qr_svg"]
    assert data["otpauth_uri"].startswith("otpauth://totp/")

    # Finish setup with valid password + TOTP code
    code = TOTP(totp_secret).now()
    finish = await anon_client.post(
        "/api/auth/setup/finish",
        json={
            "token": token,
            "password": "my-super-secure-password",
            "totp_code": code,
        },
    )
    assert finish.status_code == 200
    session_data = finish.json()
    assert session_data["setup_required"] is False
    assert session_data["logged_in"] is True
    tab_token = session_data["tab_token"]
    assert tab_token
    assert BROWSER_COOKIE in finish.cookies

    # Protected route succeeds with cookie + Bearer tab_token
    jobs_resp = await anon_client.get(
        "/api/jobs", headers={"Authorization": f"Bearer {tab_token}"}
    )
    assert jobs_resp.status_code == 200

    # Protected route fails without Bearer token even with cookie
    no_bearer = await anon_client.get("/api/jobs")
    assert no_bearer.status_code == 401

    # Setup token is invalidated after finish (409 admin already set up)
    replay_setup = await anon_client.post(
        "/api/auth/setup/begin", json={"token": token}
    )
    assert replay_setup.status_code == 409

    # Logout invalidates tab token
    out = await anon_client.post(
        "/api/auth/logout", headers={"Authorization": f"Bearer {tab_token}"}
    )
    assert out.status_code == 204
    after_out = await anon_client.get(
        "/api/jobs", headers={"Authorization": f"Bearer {tab_token}"}
    )
    assert after_out.status_code == 401


@pytest.mark.asyncio
async def test_login_verifies_password_and_totp_and_locks_out_after_failures(
    anon_client, auth_runtime
):
    token = auth_runtime.setup_token.value
    begin = await anon_client.post("/api/auth/setup/begin", json={"token": token})
    totp_secret = begin.json()["totp_secret"]
    totp = TOTP(totp_secret)

    # Use past-1 step for setup so current step is free for login
    import time

    setup_step_ts = int(time.time()) - 30
    finish = await anon_client.post(
        "/api/auth/setup/finish",
        json={
            "token": token,
            "password": "my-super-secure-password",
            "totp_code": totp.at(setup_step_ts),
        },
    )
    assert finish.status_code == 200

    # Bad password gives uniform 401
    bad_pw = await anon_client.post(
        "/api/auth/login",
        json={"password": "wrong-password-1234", "totp_code": totp.now()},
    )
    assert bad_pw.status_code == 401
    msg_pw = bad_pw.json()["detail"]

    # Bad TOTP gives identical 401 message
    bad_totp = await anon_client.post(
        "/api/auth/login",
        json={"password": "my-super-secure-password", "totp_code": "000000"},
    )
    assert bad_totp.status_code == 401
    assert bad_totp.json()["detail"] == msg_pw

    # Trigger remaining failures to reach lockout
    for _ in range(MAX_FAILURES - 2):
        r = await anon_client.post(
            "/api/auth/login",
            json={"password": "wrong-password-1234", "totp_code": "000000"},
        )
        assert r.status_code == 401

    blocked = await anon_client.post(
        "/api/auth/login",
        json={"password": "my-super-secure-password", "totp_code": totp.now()},
    )
    assert blocked.status_code == 429
    assert "retry-after" in blocked.headers


@pytest.mark.asyncio
async def test_totp_secret_encrypted_at_rest_and_resealed(
    anon_client, auth_runtime, engine
):
    key = SecretStr("s" * MIN_SECRET_KEY_LENGTH)
    fake_settings = Settings(_env_file=None, bg_secret_key=key)

    token = auth_runtime.setup_token.value
    begin = await anon_client.post("/api/auth/setup/begin", json={"token": token})
    totp_secret = begin.json()["totp_secret"]

    # Setup without BG_SECRET_KEY leaves plaintext
    finish = await anon_client.post(
        "/api/auth/setup/finish",
        json={
            "token": token,
            "password": "my-super-secure-password",
            "totp_code": TOTP(totp_secret).now(),
        },
    )
    assert finish.status_code == 200

    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with factory() as s:
        admin = await s.get(Admin, 1)
        assert admin is not None
        assert admin.totp_secret == totp_secret

    # Startup reseal upgrades Admin.totp_secret to enc:v2:
    updated = await reseal_secrets(factory, key)
    assert updated == 1

    async with factory() as s:
        admin = await s.get(Admin, 1)
        assert admin is not None
        assert admin.totp_secret.startswith(ENCRYPTED_PREFIX)

    # Login still works with BG_SECRET_KEY set
    import time

    next_code = TOTP(totp_secret).at(int(time.time()) + 30)
    with patch("app.core.config.settings", fake_settings):
        login_resp = await anon_client.post(
            "/api/auth/login",
            json={"password": "my-super-secure-password", "totp_code": next_code},
        )
    assert login_resp.status_code == 200
    assert login_resp.json()["logged_in"] is True


@pytest.mark.asyncio
async def test_auth_routes_offload_argon2_to_thread(anon_client, auth_runtime):
    import asyncio
    import time

    calls: list[str] = []
    real_to_thread = asyncio.to_thread

    async def spy_to_thread(func, /, *args, **kwargs):
        calls.append(getattr(func, "__name__", repr(func)))
        return await real_to_thread(func, *args, **kwargs)

    token = auth_runtime.setup_token.value
    begin = await anon_client.post("/api/auth/setup/begin", json={"token": token})
    totp_secret = begin.json()["totp_secret"]
    totp = TOTP(totp_secret)

    with patch("app.api.routes.auth.asyncio.to_thread", side_effect=spy_to_thread):
        finish = await anon_client.post(
            "/api/auth/setup/finish",
            json={
                "token": token,
                "password": "my-super-secure-password",
                "totp_code": totp.at(int(time.time()) - 30),
            },
        )
        assert finish.status_code == 200
        assert "hash_password" in calls

        login_resp = await anon_client.post(
            "/api/auth/login",
            json={"password": "my-super-secure-password", "totp_code": totp.now()},
        )
        assert login_resp.status_code == 200
        assert "verify_password" in calls
