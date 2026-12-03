"""Password hashing with Argon2id (OWASP minimum: 19 MiB, 2 iterations, 1 lane)."""

from argon2 import PasswordHasher, Type
from argon2.exceptions import InvalidHashError, VerificationError

MIN_LENGTH = 12

_hasher = PasswordHasher(
    time_cost=2, memory_cost=19 * 1024, parallelism=1, type=Type.ID
)


def hash_password(password: str) -> str:
    """Return an Argon2id hash string (includes random salt and parameters)."""
    if len(password) < MIN_LENGTH:
        raise ValueError(f"The password must have {MIN_LENGTH} or more characters")
    return _hasher.hash(password)


def verify_password(password_hash: str, password: str) -> bool:
    """True when `password` matches the stored Argon2id hash."""
    try:
        return _hasher.verify(password_hash, password)
    except VerificationError, InvalidHashError:
        return False
