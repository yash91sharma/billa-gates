"""Tests for app.services.webpush — RFC 8030 / 8291 (aes128gcm) / 8292 (VAPID)."""

import json
import os
import struct
from ipaddress import IPv4Address
from unittest.mock import patch

import pytest
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

from app.services.webpush import (
    VAPID_SUBJECT,
    WebPushError,
    b64url_decode,
    b64url_encode,
    encrypt_payload,
    generate_vapid_keys,
    is_valid_push_endpoint,
    validate_subscription_keys,
    vapid_auth_header,
)


def _make_ua_keys() -> tuple[ec.EllipticCurvePrivateKey, str, str]:
    ua_priv = ec.generate_private_key(ec.SECP256R1())
    ua_pub = ua_priv.public_key().public_bytes(
        Encoding.X962, PublicFormat.UncompressedPoint
    )
    auth = os.urandom(16)
    return ua_priv, b64url_encode(ua_pub), b64url_encode(auth)


def test_vapid_keypair_and_es256_jwt_signature_verifies():
    keys = generate_vapid_keys()
    assert len(b64url_decode(keys.public_key)) == 65
    assert len(b64url_decode(keys.private_key)) == 32

    header_val = vapid_auth_header(
        keys, "https://fcm.googleapis.com/fcm/send/abc", now_epoch=1_700_000_000
    )
    assert header_val.startswith("vapid t=")
    assert f", k={keys.public_key}" in header_val

    jwt_str = header_val.split("vapid t=", 1)[1].split(", k=", 1)[0]
    h_b64, c_b64, sig_b64 = jwt_str.split(".")
    assert json.loads(b64url_decode(h_b64)) == {"typ": "JWT", "alg": "ES256"}
    claims = json.loads(b64url_decode(c_b64))
    assert claims["aud"] == "https://fcm.googleapis.com"
    assert claims["sub"] == VAPID_SUBJECT
    assert claims["exp"] == 1_700_000_000 + 43_200

    # Verify raw IEEE P1363 signature with the public key
    raw_sig = b64url_decode(sig_b64)
    assert len(raw_sig) == 64
    r = int.from_bytes(raw_sig[:32], "big")
    s = int.from_bytes(raw_sig[32:], "big")
    pub_key = ec.EllipticCurvePublicKey.from_encoded_point(
        ec.SECP256R1(), b64url_decode(keys.public_key)
    )
    pub_key.verify(
        encode_dss_signature(r, s),
        f"{h_b64}.{c_b64}".encode("ascii"),
        ec.ECDSA(hashes.SHA256()),
    )


def test_encrypt_payload_aes128gcm_round_trip_decryption():
    ua_priv, p256dh, auth_b64 = _make_ua_keys()
    plaintext = json.dumps(
        {"title": "Backup failed", "body": "Exit 1", "path": "/runs/123"}
    ).encode("utf-8")

    body = encrypt_payload(plaintext, p256dh, auth_b64)

    # Parse RFC 8188 header: salt(16) || rs(4) || idlen(1) || as_pub(65) || ciphertext
    salt = body[:16]
    rs, idlen = struct.unpack(">IB", body[16:21])
    assert rs == 4096
    assert idlen == 65
    as_pub_bytes = body[21:86]
    ciphertext = body[86:]

    ua_pub_bytes = b64url_decode(p256dh)
    auth_bytes = b64url_decode(auth_b64)
    as_pub = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), as_pub_bytes)
    shared = ua_priv.exchange(ec.ECDH(), as_pub)

    ikm = HKDF(
        algorithm=hashes.SHA256(),
        length=32,
        salt=auth_bytes,
        info=b"WebPush: info\x00" + ua_pub_bytes + as_pub_bytes,
    ).derive(shared)
    cek = HKDF(
        algorithm=hashes.SHA256(),
        length=16,
        salt=salt,
        info=b"Content-Encoding: aes128gcm\x00",
    ).derive(ikm)
    nonce = HKDF(
        algorithm=hashes.SHA256(),
        length=12,
        salt=salt,
        info=b"Content-Encoding: nonce\x00",
    ).derive(ikm)

    decrypted = AESGCM(cek).decrypt(nonce, ciphertext, None)
    assert decrypted == plaintext + b"\x02"


def test_encrypt_payload_rejects_oversized_plaintext():
    _, p256dh, auth_b64 = _make_ua_keys()
    # Record size is 4096 bytes: 1 delimiter byte + 16-byte GCM tag => max 4079B
    body = encrypt_payload(b"x" * 4079, p256dh, auth_b64)
    assert len(body) == 86 + 4096

    with pytest.raises(WebPushError, match="too large"):
        encrypt_payload(b"x" * 4080, p256dh, auth_b64)


def test_validate_subscription_keys_rejects_bad_inputs():
    _, good_p256dh, good_auth = _make_ua_keys()
    validate_subscription_keys(good_p256dh, good_auth)

    with pytest.raises(WebPushError):
        validate_subscription_keys("not-valid!", good_auth)
    with pytest.raises(WebPushError):
        validate_subscription_keys(b64url_encode(b"\x04" + b"\x00" * 64), good_auth)
    with pytest.raises(WebPushError):
        validate_subscription_keys(good_p256dh, b64url_encode(b"short"))


def test_endpoint_allowlist_ssrf_and_test_override():
    with patch(
        "app.core.net._resolve_ips", return_value=[IPv4Address("142.250.190.46")]
    ):
        assert is_valid_push_endpoint("https://fcm.googleapis.com/fcm/send/abc")
        assert is_valid_push_endpoint("https://web.push.apple.com/Q123")
        assert is_valid_push_endpoint(
            "https://updates.push.services.mozilla.com/wpush/v2/x"
        )
        assert is_valid_push_endpoint("https://wns2.notify.windows.com/?token=xyz")

        # Disallowed hosts / schemes
        assert not is_valid_push_endpoint("http://fcm.googleapis.com/fcm/send/abc")
        assert not is_valid_push_endpoint("https://evil.example.com/push")
        assert not is_valid_push_endpoint("https://notfcm.googleapis.com/push")

    # Blocked when resolving to loopback/metadata
    with patch("app.core.net._resolve_ips", return_value=[IPv4Address("127.0.0.1")]):
        assert not is_valid_push_endpoint("https://fcm.googleapis.com/fcm/send/abc")

    # Test override accepts exact matching origin
    assert is_valid_push_endpoint(
        "http://127.0.0.1:9999/push/1", push_test_url="http://127.0.0.1:9999"
    )
    assert not is_valid_push_endpoint(
        "http://127.0.0.1:8888/push/1", push_test_url="http://127.0.0.1:9999"
    )
