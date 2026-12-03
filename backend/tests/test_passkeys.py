"""Tests for WebAuthn / FIDO2 passkey registration, login, and management."""

from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock, patch

import pytest
from pyotp.totp import TOTP
from sqlalchemy.ext.asyncio import async_sessionmaker
from webauthn.helpers import bytes_to_base64url
from webauthn.helpers.exceptions import InvalidAuthenticationResponse

from app.auth import admin as admin_mod
from app.auth.passkeys import (
    MAX_PASSKEYS,
    MAX_PENDING_CHALLENGES,
    PasskeyChallenges,
    PasskeyError,
    rp_id_from_host,
    webauthn_origin,
)
from app.db.models import Passkey


class TestRpIdAndOrigin:
    @pytest.mark.parametrize(
        "host,expected",
        [
            ("backup.example.com", "backup.example.com"),
            ("Backup.Example.COM:8443", "backup.example.com"),
            ("localhost:12345", "localhost"),
            ("127.0.0.1:12345", None),
            ("[::1]:12345", None),
            ("192.168.1.50", None),
            ("", None),
            ("bad host", None),
            ("user@example.com", None),
        ],
    )
    def test_rp_id_from_host(self, host, expected):
        assert rp_id_from_host(host) == expected

    def test_webauthn_origin_accepts_https_domain_and_http_localhost(self):
        assert webauthn_origin("https://bg.example.com", "bg.example.com") == (
            "bg.example.com",
            "https://bg.example.com",
        )
        assert webauthn_origin(
            "https://bg.example.com:8443", "bg.example.com:8443"
        ) == (
            "bg.example.com",
            "https://bg.example.com:8443",
        )
        assert webauthn_origin("http://localhost:5173", "localhost:5173") == (
            "localhost",
            "http://localhost:5173",
        )

    @pytest.mark.parametrize(
        "origin,host",
        [
            ("http://bg.example.com", "bg.example.com"),
            ("https://192.168.1.5", "192.168.1.5"),
            ("https://evil.example.com", "bg.example.com"),
            (None, "bg.example.com"),
            ("https://bg.example.com/path", "bg.example.com"),
        ],
    )
    def test_webauthn_origin_rejects_invalid_headers(self, origin, host):
        with pytest.raises(PasskeyError):
            webauthn_origin(origin, host)


class TestPasskeyChallenges:
    def test_separate_pools_one_time_consume_ttl_and_cap(self):
        t = [datetime(2026, 6, 1, 12, 0, 0, tzinfo=timezone.utc)]
        store = PasskeyChallenges(now_fn=lambda: t[0])

        reg_ch = store.issue("register", "bg.example.com", "https://bg.example.com")
        reg_b64 = bytes_to_base64url(reg_ch)

        # Filling login pool does not evict register pool
        for _ in range(MAX_PENDING_CHALLENGES + 5):
            store.issue("login", "bg.example.com", "https://bg.example.com")

        # Register challenge can be consumed exactly once
        pending = store.consume("register", reg_b64)
        assert pending.rp_id == "bg.example.com"
        with pytest.raises(PasskeyError):
            store.consume("register", reg_b64)

        # Expired challenge is rejected
        exp_ch = store.issue("login", "bg.example.com", "https://bg.example.com")
        t[0] += timedelta(minutes=6)
        with pytest.raises(PasskeyError):
            store.consume("login", bytes_to_base64url(exp_ch))


async def _setup_admin_and_session(anon_client, auth_runtime):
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
    return finish.json()["tab_token"]


def _fake_client_data_b64(challenge_b64: str, origin: str, typ: str) -> str:
    import json

    raw = json.dumps(
        {"type": typ, "challenge": challenge_b64, "origin": origin}
    ).encode()
    return bytes_to_base64url(raw)


@pytest.mark.asyncio
async def test_passkey_register_login_list_delete_and_reset_flow(
    anon_client, auth_runtime, engine
):
    tab_token = await _setup_admin_and_session(anon_client, auth_runtime)
    auth_headers = {
        "Authorization": f"Bearer {tab_token}",
        "Host": "bg.example.com",
        "Origin": "https://bg.example.com",
    }

    # Initially no passkeys
    state = (
        await anon_client.get("/api/auth/state", headers={"Host": "bg.example.com"})
    ).json()
    assert state["has_passkeys"] is False

    # Begin registration
    reg_begin = await anon_client.post("/api/passkeys/begin", headers=auth_headers)
    assert reg_begin.status_code == 200
    opts = reg_begin.json()
    assert opts["rp"]["id"] == "bg.example.com"
    assert opts["authenticatorSelection"]["residentKey"] == "required"
    assert opts["authenticatorSelection"]["userVerification"] == "required"

    cred_id_bytes = b"cred-id-0123456789"
    cred_id_b64 = bytes_to_base64url(cred_id_bytes)
    pub_key_bytes = b"fake-cose-public-key-bytes"
    reg_payload = {
        "label": "Pixel 10 Pro",
        "credential": {
            "id": cred_id_b64,
            "rawId": cred_id_b64,
            "type": "public-key",
            "response": {
                "clientDataJSON": _fake_client_data_b64(
                    opts["challenge"], "https://bg.example.com", "webauthn.create"
                ),
                "attestationObject": bytes_to_base64url(b"fake-attestation"),
                "transports": ["internal"],
            },
        },
    }
    fake_verified_reg = MagicMock(
        credential_id=cred_id_bytes,
        credential_public_key=pub_key_bytes,
        sign_count=0,
        credential_backed_up=True,
    )
    with patch(
        "app.auth.passkeys.verify_registration_response",
        return_value=fake_verified_reg,
    ):
        reg_finish = await anon_client.post(
            "/api/passkeys/finish", json=reg_payload, headers=auth_headers
        )
    assert reg_finish.status_code == 201
    pk = reg_finish.json()
    assert pk["label"] == "Pixel 10 Pro"
    assert pk["backed_up"] is True
    assert pk["rp_id"] == "bg.example.com"

    # List passkeys returns rp_id, user_id, and saved passkey
    listed = (await anon_client.get("/api/passkeys", headers=auth_headers)).json()
    assert listed["rp_id"] == "bg.example.com"
    assert len(listed["user_id"]) == 22
    assert len(listed["passkeys"]) == 1

    # Auth state advertises has_passkeys=True for bg.example.com, False elsewhere
    assert (
        await anon_client.get("/api/auth/state", headers={"Host": "bg.example.com"})
    ).json()["has_passkeys"] is True
    assert (
        await anon_client.get("/api/auth/state", headers={"Host": "other.example.com"})
    ).json()["has_passkeys"] is False

    # Passkey login begin + finish (public route, no Bearer token needed)
    login_headers = {"Host": "bg.example.com", "Origin": "https://bg.example.com"}
    login_begin = await anon_client.post(
        "/api/auth/passkey/begin", headers=login_headers
    )
    assert login_begin.status_code == 200
    login_opts = login_begin.json()
    assert login_opts["allowCredentials"] == []
    assert login_opts["userVerification"] == "required"

    # Unknown credential returns 404
    unknown_id = bytes_to_base64url(b"unknown-cred")
    login_begin_unknown = await anon_client.post(
        "/api/auth/passkey/begin", headers=login_headers
    )
    unknown_resp = await anon_client.post(
        "/api/auth/passkey/finish",
        json={
            "id": unknown_id,
            "rawId": unknown_id,
            "type": "public-key",
            "response": {
                "clientDataJSON": _fake_client_data_b64(
                    login_begin_unknown.json()["challenge"],
                    "https://bg.example.com",
                    "webauthn.get",
                ),
                "authenticatorData": bytes_to_base64url(b"auth-data"),
                "signature": bytes_to_base64url(b"sig"),
            },
        },
        headers=login_headers,
    )
    assert unknown_resp.status_code == 404

    # Valid assertion succeeds and updates sign_count + last_used_at
    fake_verified_auth = MagicMock(new_sign_count=1, credential_backed_up=True)
    with patch(
        "app.auth.passkeys.verify_authentication_response",
        return_value=fake_verified_auth,
    ):
        login_finish = await anon_client.post(
            "/api/auth/passkey/finish",
            json={
                "id": cred_id_b64,
                "rawId": cred_id_b64,
                "type": "public-key",
                "response": {
                    "clientDataJSON": _fake_client_data_b64(
                        login_opts["challenge"],
                        "https://bg.example.com",
                        "webauthn.get",
                    ),
                    "authenticatorData": bytes_to_base64url(b"auth-data"),
                    "signature": bytes_to_base64url(b"sig"),
                },
            },
            headers=login_headers,
        )
    assert login_finish.status_code == 200
    assert login_finish.json()["logged_in"] is True
    assert login_finish.json()["tab_token"]

    # Bad signature returns 401
    login_begin2 = await anon_client.post(
        "/api/auth/passkey/begin", headers=login_headers
    )
    with patch(
        "app.auth.passkeys.verify_authentication_response",
        side_effect=InvalidAuthenticationResponse("bad sig"),
    ):
        bad_sig = await anon_client.post(
            "/api/auth/passkey/finish",
            json={
                "id": cred_id_b64,
                "rawId": cred_id_b64,
                "type": "public-key",
                "response": {
                    "clientDataJSON": _fake_client_data_b64(
                        login_begin2.json()["challenge"],
                        "https://bg.example.com",
                        "webauthn.get",
                    ),
                    "authenticatorData": bytes_to_base64url(b"auth-data"),
                    "signature": bytes_to_base64url(b"sig"),
                },
            },
            headers=login_headers,
        )
    assert bad_sig.status_code == 401

    # Delete passkey returns 204, second delete returns 404
    del1 = await anon_client.delete(f"/api/passkeys/{pk['id']}", headers=auth_headers)
    assert del1.status_code == 204
    del2 = await anon_client.delete(f"/api/passkeys/{pk['id']}", headers=auth_headers)
    assert del2.status_code == 404


@pytest.mark.asyncio
async def test_passkey_begin_rate_limited_and_reset_admin_deletes_passkeys(
    anon_client, auth_runtime, engine
):
    await _setup_admin_and_session(anon_client, auth_runtime)
    factory = async_sessionmaker(engine, expire_on_commit=False)

    # Seed one passkey directly
    async with factory() as s:
        s.add(
            Passkey(
                credential_id=bytes_to_base64url(b"pk-1"),
                public_key=bytes_to_base64url(b"key-1"),
                sign_count=0,
                rp_id="bg.example.com",
                transports=["internal"],
                backed_up=False,
                label="MacBook",
                created_at=datetime.now(timezone.utc).replace(tzinfo=None),
            )
        )
        await s.commit()

    # Rate limit on /api/auth/passkey/begin triggers 429
    login_headers = {"Host": "bg.example.com", "Origin": "https://bg.example.com"}
    for _ in range(15):
        r = await anon_client.post("/api/auth/passkey/begin", headers=login_headers)
        assert r.status_code == 200
    limited = await anon_client.post("/api/auth/passkey/begin", headers=login_headers)
    assert limited.status_code == 429
    assert "retry-after" in limited.headers

    # reset_admin deletes passkeys too
    await admin_mod.reset_admin(factory)
    async with factory() as s:
        from sqlalchemy import select

        assert (await s.execute(select(Passkey))).scalars().all() == []


@pytest.mark.asyncio
async def test_passkey_max_limit_returns_409(anon_client, auth_runtime, engine):
    tab_token = await _setup_admin_and_session(anon_client, auth_runtime)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    async with factory() as s:
        for i in range(MAX_PASSKEYS):
            s.add(
                Passkey(
                    credential_id=bytes_to_base64url(f"pk-{i}".encode()),
                    public_key=bytes_to_base64url(b"key"),
                    sign_count=0,
                    rp_id="bg.example.com",
                    transports=[],
                    backed_up=False,
                    label=f"Key {i}",
                    created_at=now,
                )
            )
        await s.commit()

    resp = await anon_client.post(
        "/api/passkeys/begin",
        headers={
            "Authorization": f"Bearer {tab_token}",
            "Host": "bg.example.com",
            "Origin": "https://bg.example.com",
        },
    )
    assert resp.status_code == 409
