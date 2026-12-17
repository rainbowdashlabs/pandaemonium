from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError

MIN_LENGTH = 12
MAX_LENGTH = 256

_hasher = PasswordHasher()
_DUMMY_HASH = _hasher.hash("pandaemonium-timing-equaliser")


class PasswordRejected(ValueError):
    """A new password does not meet the rules; the message is a key of the frontend's catalogue."""


def check_new_password(password: str) -> None:
    """Rejects passwords that are too short or absurdly long."""
    if len(password) < MIN_LENGTH:
        raise PasswordRejected("password.tooShort")
    if len(password) > MAX_LENGTH:
        raise PasswordRejected("password.tooLong")


def hash_password(password: str) -> str:
    """Argon2id hash of a password that passed `check_new_password`."""
    return _hasher.hash(password)


def verify_password(stored_hash: str | None, password: str) -> bool:
    """
    Whether the password matches the hash. Without a hash (unknown user) a dummy hash is checked,
    so the answer takes as long as for a real user and does not reveal which usernames exist.
    """
    try:
        return _hasher.verify(stored_hash or _DUMMY_HASH, password) and stored_hash is not None
    except (VerificationError, InvalidHashError):
        return False


def needs_rehash(stored_hash: str) -> bool:
    """Whether the hash was made with weaker parameters than the current ones."""
    return _hasher.check_needs_rehash(stored_hash)
