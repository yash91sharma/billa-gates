"""Web Push cryptography and endpoint checks (RFC 8030, RFC 8291, RFC 8292).

Pure functions built on `cryptography` and `app.core.net` (no third-party push SDK).
"""

import base64
import json
import os
import re
import struct
from dataclasses import dataclass
from urllib.parse import SplitResult

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

from app.core.net import (
    format_origin,
    is_safe_outbound_url,
    parse_http_url,
    same_origin,
)

MAX_ENDPOINT_LENGTH = 2048
VAPID_TTL_SECONDS = 43_200
VAPID_SUBJECT = "https://github.com/yash91sharma/billa-gates"

_B64URL = re.compile(r"^[A-Za-z0-9_-]+$")
_EXACT_PUSH_HOSTS = {"fcm.googleapis.com", "updates.push.services.mozilla.com"}
_WILDCARD_PUSH_SUFFIXES = (".push.apple.com", ".notify.windows.com")
_RECORD_SIZE = 4096
# Single RFC 8188 record holds plaintext + 1B delimiter (0x02) + 16B GCM tag.
_MAX_PLAINTEXT_BYTES = _RECORD_SIZE - 17


class WebPushError(ValueError):
    """Invalid Web Push key, payload, or endpoint."""


@dataclass(frozen=True)
class VapidKeys:
    public_key: str
    private_key: str


def b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def b64url_decode(text: str) -> bytes:
    if not _B64URL.fullmatch(text) or len(text) % 4 == 1:
        raise WebPushError("Invalid base64url value")
    padding = "=" * (-len(text) % 4)
    return base64.urlsafe_b64decode(text + padding)


_JWT_HEADER = b64url_encode(b'{"typ":"JWT","alg":"ES256"}')


def generate_vapid_keys() -> VapidKeys:
    """Create a new ECDSA P-256 VAPID keypair."""
    private = ec.generate_private_key(ec.SECP256R1())
    public_bytes = private.public_key().public_bytes(
        Encoding.X962, PublicFormat.UncompressedPoint
    )
    private_bytes = private.private_numbers().private_value.to_bytes(32, "big")
    return VapidKeys(
        public_key=b64url_encode(public_bytes),
        private_key=b64url_encode(private_bytes),
    )


def vapid_auth_header(keys: VapidKeys, endpoint: str, now_epoch: int) -> str:
    """Build the RFC 8292 `Authorization: vapid t=..., k=...` header value."""
    origin = endpoint_origin(endpoint)
    raw_private = b64url_decode(keys.private_key)
    if len(raw_private) != 32:
        raise WebPushError("Invalid VAPID private key length")
    try:
        private_key = ec.derive_private_key(
            int.from_bytes(raw_private, "big"), ec.SECP256R1()
        )
    except ValueError:
        raise WebPushError("Invalid VAPID private key scalar") from None

    claims = json.dumps(
        {
            "aud": origin,
            "exp": now_epoch + VAPID_TTL_SECONDS,
            "sub": VAPID_SUBJECT,
        },
        separators=(",", ":"),
    ).encode("ascii")
    signing_input = f"{_JWT_HEADER}.{b64url_encode(claims)}"
    der_sig = private_key.sign(signing_input.encode("ascii"), ec.ECDSA(hashes.SHA256()))
    r, s = decode_dss_signature(der_sig)
    raw_sig = r.to_bytes(32, "big") + s.to_bytes(32, "big")
    return f"vapid t={signing_input}.{b64url_encode(raw_sig)}, k={keys.public_key}"


def validate_subscription_keys(p256dh: str, auth: str) -> None:
    """Validate subscriber `p256dh` (65B uncompressed P-256) and `auth` (16B)."""
    _decode_subscription_keys(p256dh, auth)


def encrypt_payload(plaintext: bytes, p256dh: str, auth: str) -> bytes:
    """Encrypt `plaintext` with RFC 8291 + RFC 8188 `aes128gcm`."""
    if len(plaintext) > _MAX_PLAINTEXT_BYTES:
        raise WebPushError(
            f"Push payload too large ({len(plaintext)} bytes; "
            f"max {_MAX_PLAINTEXT_BYTES})"
        )
    ua_public, ua_public_bytes, auth_bytes = _decode_subscription_keys(p256dh, auth)
    as_private = ec.generate_private_key(ec.SECP256R1())
    as_public_bytes = as_private.public_key().public_bytes(
        Encoding.X962, PublicFormat.UncompressedPoint
    )
    salt = os.urandom(16)
    shared_secret = as_private.exchange(ec.ECDH(), ua_public)

    ikm = _hkdf(
        32,
        auth_bytes,
        b"WebPush: info\x00" + ua_public_bytes + as_public_bytes,
        shared_secret,
    )
    cek = _hkdf(16, salt, b"Content-Encoding: aes128gcm\x00", ikm)
    nonce = _hkdf(12, salt, b"Content-Encoding: nonce\x00", ikm)

    ciphertext = AESGCM(cek).encrypt(nonce, plaintext + b"\x02", None)
    header = (
        salt + struct.pack(">IB", _RECORD_SIZE, len(as_public_bytes)) + as_public_bytes
    )
    return header + ciphertext


def endpoint_origin(endpoint: str) -> str:
    """Return `<scheme>://<host>[:<non-default-port>]` for VAPID `aud`."""
    parsed = _parse_endpoint(endpoint)
    if parsed is None:
        raise WebPushError("Invalid push endpoint")
    return format_origin(parsed)


def is_valid_push_endpoint(
    endpoint: str,
    push_test_url: str | None = None,
) -> bool:
    """True when `endpoint` is an allowed browser push URL (or test override)."""
    parsed = _parse_endpoint(endpoint)
    if parsed is None or parsed.hostname is None:
        return False
    base = format_origin(parsed)
    if push_test_url is not None:
        return same_origin(base, push_test_url)
    host = parsed.hostname.rstrip(".").lower()
    if parsed.scheme != "https" or not _is_allowed_push_host(host):
        return False
    return is_safe_outbound_url(base)


def _hkdf(length: int, salt: bytes, info: bytes, secret: bytes) -> bytes:
    return HKDF(algorithm=hashes.SHA256(), length=length, salt=salt, info=info).derive(
        secret
    )


def _decode_subscription_keys(
    p256dh: str, auth: str
) -> tuple[ec.EllipticCurvePublicKey, bytes, bytes]:
    ua_public_bytes = b64url_decode(p256dh)
    auth_bytes = b64url_decode(auth)
    if (
        len(ua_public_bytes) != 65
        or ua_public_bytes[0] != 0x04
        or len(auth_bytes) != 16
    ):
        raise WebPushError("Invalid push subscription keys")
    try:
        ua_public = ec.EllipticCurvePublicKey.from_encoded_point(
            ec.SECP256R1(), ua_public_bytes
        )
    except ValueError:
        raise WebPushError("Invalid push p256dh curve point") from None
    return ua_public, ua_public_bytes, auth_bytes


def _parse_endpoint(endpoint: str) -> SplitResult | None:
    if len(endpoint) > MAX_ENDPOINT_LENGTH:
        return None
    return parse_http_url(endpoint, allow_query=True)


def _is_allowed_push_host(host: str) -> bool:
    if host.startswith("."):
        return False
    if host in _EXACT_PUSH_HOSTS:
        return True
    return host.endswith(_WILDCARD_PUSH_SUFFIXES)
