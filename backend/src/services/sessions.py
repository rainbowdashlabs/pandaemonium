import hashlib
import secrets
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete
from sqlalchemy.orm import Session

from db.users import AppUser, UserSession

LIFETIME = timedelta(days=30)
TOUCH_INTERVAL = timedelta(hours=1)


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _now() -> datetime:
    return datetime.now(UTC)


def start_session(session: Session, user: AppUser) -> str:
    """Creates a session for the user and returns the token for the cookie; only its hash is stored."""
    token = secrets.token_urlsafe(32)
    now = _now()
    session.add(UserSession(token_hash=_hash(token), user_id=user.id, created_at=now, last_seen_at=now,
                            expires_at=now + LIFETIME))
    return token


def resolve_session(session: Session, token: str | None) -> AppUser | None:
    """
    The active user the token belongs to, or None. Each use moves the expiry LIFETIME ahead, at
    most once per TOUCH_INTERVAL so a busy page does not write on every request. Expired sessions
    and sessions of deactivated users are deleted on sight.
    """
    if not token:
        return None
    stored = session.get(UserSession, _hash(token))
    if stored is None:
        return None
    now = _now()
    user = session.get(AppUser, stored.user_id)
    if stored.expires_at <= now or user is None or not user.active:
        session.delete(stored)
        return None
    if now - stored.last_seen_at >= TOUCH_INTERVAL:
        stored.last_seen_at = now
        stored.expires_at = now + LIFETIME
    return user


def end_session(session: Session, token: str | None) -> None:
    """Deletes the session of this token, if any."""
    if token:
        session.execute(delete(UserSession).where(UserSession.token_hash == _hash(token)))


def end_all_sessions(session: Session, user_id: int, keep_token: str | None = None) -> None:
    """Deletes every session of the user, except the one of `keep_token`."""
    statement = delete(UserSession).where(UserSession.user_id == user_id)
    if keep_token:
        statement = statement.where(UserSession.token_hash != _hash(keep_token))
    session.execute(statement)


def delete_expired(session: Session) -> int:
    """Deletes all expired sessions and returns how many there were."""
    return session.execute(delete(UserSession).where(UserSession.expires_at <= _now())).rowcount
