"""Tests for per-tab split-token session lock, idle timeout, and keepalive."""

from datetime import datetime, timedelta, timezone

import pytest
from pyotp.totp import TOTP
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.auth import sessions
from app.db.models import AuthSession


@pytest.mark.asyncio
async def test_split_token_hashes_stored_and_idle_and_lifetime_caps(engine):
    factory = async_sessionmaker(engine, expire_on_commit=False)
    browser = sessions.new_browser_token()
    t0 = datetime(2026, 6, 1, 12, 0, 0, tzinfo=timezone.utc)

    tab_token, expires = await sessions.create_session(factory, browser, now=t0)
    assert expires == t0 + sessions.MAX_IDLE

    # Raw tokens are never stored in DB
    async with factory() as s:
        rows = (await s.execute(select(AuthSession))).scalars().all()
        assert len(rows) == 1
        assert rows[0].token_hash != tab_token
        assert rows[0].browser_hash != browser

    # Wrong browser token is rejected even with valid tab_token
    other_browser = sessions.new_browser_token()
    assert (
        await sessions.get_valid_session(factory, other_browser, tab_token, now=t0)
        is None
    )

    # Read-only check does not extend expiry
    t1 = t0 + timedelta(minutes=3)
    row = await sessions.get_valid_session(factory, browser, tab_token, now=t1)
    assert row is not None
    assert row.expires_at == (t0 + sessions.MAX_IDLE).replace(tzinfo=None)

    # Touch extends expiry by MAX_IDLE
    new_exp = await sessions.touch_session(factory, browser, tab_token, now=t1)
    assert new_exp == t1 + sessions.MAX_IDLE

    # Touch near MAX_LIFETIME is capped at created + 12h
    t_near_cap = t0 + sessions.MAX_LIFETIME - timedelta(minutes=1)
    # Keep session alive up to near cap by simulating a fresh expiry
    async with factory() as s:
        r = await s.get(AuthSession, sessions.hash_token(tab_token))
        assert r is not None
        r.expires_at = (t_near_cap + timedelta(seconds=30)).replace(tzinfo=None)
        await s.commit()

    capped = await sessions.touch_session(factory, browser, tab_token, now=t_near_cap)
    assert capped == t0 + sessions.MAX_LIFETIME

    # Past expiry fails both read and touch
    t_expired = t0 + sessions.MAX_LIFETIME + timedelta(seconds=1)
    assert (
        await sessions.get_valid_session(factory, browser, tab_token, now=t_expired)
        is None
    )
    assert (
        await sessions.touch_session(factory, browser, tab_token, now=t_expired) is None
    )

    # Cleanup removes expired rows
    removed = await sessions.cleanup_expired_sessions(factory, now=t_expired)
    assert removed == 1


@pytest.mark.asyncio
async def test_sessions_convert_non_utc_aware_now_to_utc(engine):
    factory = async_sessionmaker(engine, expire_on_commit=False)
    browser = sessions.new_browser_token()
    ist = timezone(timedelta(hours=5, minutes=30))
    t0_utc = datetime(2026, 6, 1, 12, 0, 0, tzinfo=timezone.utc)
    t0_ist = t0_utc.astimezone(ist)

    tab_token, expires = await sessions.create_session(factory, browser, now=t0_ist)
    assert expires == t0_utc + sessions.MAX_IDLE

    # Same instant in UTC is valid
    row = await sessions.get_valid_session(
        factory, browser, tab_token, now=t0_utc + timedelta(minutes=2)
    )
    assert row is not None
    assert row.created_at == datetime(2026, 6, 1, 12, 0, 0)

    # Touch with another non-UTC offset extends in UTC
    pdt = timezone(timedelta(hours=-7))
    t1_utc = t0_utc + timedelta(minutes=2)
    new_exp = await sessions.touch_session(
        factory, browser, tab_token, now=t1_utc.astimezone(pdt)
    )
    assert new_exp == t1_utc + sessions.MAX_IDLE

    # Cleanup using non-UTC aware timestamp after expiry removes it
    after_exp_ist = (t1_utc + sessions.MAX_IDLE + timedelta(seconds=1)).astimezone(ist)
    removed = await sessions.cleanup_expired_sessions(factory, now=after_exp_ist)
    assert removed == 1


@pytest.mark.asyncio
async def test_keepalive_and_decoupled_get_vs_write_renewal(
    anon_client, auth_runtime, engine
):
    token = auth_runtime.setup_token.value
    begin = await anon_client.post("/api/auth/setup/begin", json={"token": token})
    totp_secret = begin.json()["totp_secret"]
    finish = await anon_client.post(
        "/api/auth/setup/finish",
        json={
            "token": token,
            "password": "my-super-secure-password",
            "totp_code": TOTP(totp_secret).now(),
        },
    )
    assert finish.status_code == 200
    tab1 = finish.json()["tab_token"]
    initial_exp = finish.json()["expires_at"]

    # Unauthenticated keepalive -> 401
    assert (await anon_client.post("/api/auth/keepalive")).status_code == 401

    # Push session expiry back by 2m to test GET vs keepalive extension.
    factory = async_sessionmaker(engine, expire_on_commit=False)
    token_hash = sessions.hash_token(tab1)
    older_exp = datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(minutes=2)
    async with factory() as s:
        row = await s.get(AuthSession, token_hash)
        assert row is not None
        row.expires_at = older_exp
        await s.commit()

    # GET /api/jobs is read-only: must NOT extend expires_at
    assert (
        await anon_client.get("/api/jobs", headers={"Authorization": f"Bearer {tab1}"})
    ).status_code == 200
    async with factory() as s:
        row = await s.get(AuthSession, token_hash)
        assert row is not None
        assert row.expires_at == older_exp

    # POST /api/auth/keepalive extends expires_at
    ka = await anon_client.post(
        "/api/auth/keepalive", headers={"Authorization": f"Bearer {tab1}"}
    )
    assert ka.status_code == 200
    assert ka.json()["idle_timeout_seconds"] == int(sessions.MAX_IDLE.total_seconds())
    assert ka.json()["expires_at"] >= initial_exp

    async with factory() as s:
        row = await s.get(AuthSession, token_hash)
        assert row is not None
        assert row.expires_at > older_exp


@pytest.mark.asyncio
async def test_multi_tab_coexistence_and_revoke_all(anon_client, auth_runtime):
    import time

    token = auth_runtime.setup_token.value
    begin = await anon_client.post("/api/auth/setup/begin", json={"token": token})
    totp_secret = begin.json()["totp_secret"]
    totp = TOTP(totp_secret)

    # Tab 1 via setup
    r1 = await anon_client.post(
        "/api/auth/setup/finish",
        json={
            "token": token,
            "password": "my-super-secure-password",
            "totp_code": totp.at(int(time.time()) - 30),
        },
    )
    assert r1.status_code == 200
    tab1 = r1.json()["tab_token"]
    browser_cookie = anon_client.cookies.get(sessions.BROWSER_COOKIE)
    assert browser_cookie

    # Tab 2 via login in same browser reuses bg_browser cookie
    r2 = await anon_client.post(
        "/api/auth/login",
        json={
            "password": "my-super-secure-password",
            "totp_code": totp.now(),
        },
    )
    assert r2.status_code == 200
    tab2 = r2.json()["tab_token"]
    assert tab2 != tab1
    assert anon_client.cookies.get(sessions.BROWSER_COOKIE) == browser_cookie

    # Single-tab logout revokes tab1 only; tab2 still works
    assert (
        await anon_client.post(
            "/api/auth/logout", headers={"Authorization": f"Bearer {tab1}"}
        )
    ).status_code == 204
    assert (
        await anon_client.get("/api/jobs", headers={"Authorization": f"Bearer {tab1}"})
    ).status_code == 401
    assert (
        await anon_client.get("/api/jobs", headers={"Authorization": f"Bearer {tab2}"})
    ).status_code == 200

    # Logout ?all=true revokes tab2 and clears cookie
    assert (
        await anon_client.post(
            "/api/auth/logout?all=true", headers={"Authorization": f"Bearer {tab2}"}
        )
    ).status_code == 204
    assert (
        await anon_client.get("/api/jobs", headers={"Authorization": f"Bearer {tab2}"})
    ).status_code == 401
