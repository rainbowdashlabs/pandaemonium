import re

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from db.users import AppUser, Role
from services.passwords import check_new_password, hash_password
from services.sessions import end_all_sessions

USERNAME = re.compile(r"^[a-z0-9][a-z0-9_.-]{2,31}$")


class UserRejected(ValueError):
    """A change to users breaks a rule; the message is a key of the frontend's catalogue."""


def normalise_username(username: str) -> str:
    """Usernames are compared and stored in lower case without surrounding spaces."""
    return username.strip().lower()


def find_user(session: Session, username: str) -> AppUser | None:
    """The user with this username, in any case."""
    return session.scalar(select(AppUser).where(AppUser.username == normalise_username(username)))


def create_user(session: Session, username: str, password: str, role: Role) -> AppUser:
    """Creates an active user; rejects invalid or taken usernames and weak passwords."""
    name = normalise_username(username)
    if not USERNAME.match(name):
        raise UserRejected("user.invalidName")
    if find_user(session, name) is not None:
        raise UserRejected("user.nameTaken")
    check_new_password(password)
    user = AppUser(username=name, password_hash=hash_password(password), role=role, active=True)
    session.add(user)
    session.flush()
    return user


def _active_admins(session: Session) -> int:
    """Counts the active admins and locks their rows until the transaction ends, so two admins
    demoting each other at the same moment cannot both pass the last-admin check."""
    return len(session.scalars(
        select(AppUser.id).where(AppUser.role == Role.ADMIN, AppUser.active.is_(True)).with_for_update()).all())


def update_user(session: Session, user: AppUser, role: Role | None, active: bool | None) -> AppUser:
    """
    Changes role and/or active flag. The last active admin can be neither demoted nor deactivated,
    so the instance never loses its administration. Deactivating ends every session of the user.
    """
    loses_admin = user.role == Role.ADMIN and user.active and (
        (role is not None and role != Role.ADMIN) or active is False)
    if loses_admin and _active_admins(session) <= 1:
        raise UserRejected("user.lastAdmin")
    if role is not None:
        user.role = role
    if active is not None:
        user.active = active
        if not active:
            end_all_sessions(session, user.id)
    return user


def set_password(session: Session, user: AppUser, password: str, keep_token: str | None = None) -> None:
    """Sets a new password and ends the user's other sessions (all of them without `keep_token`)."""
    check_new_password(password)
    user.password_hash = hash_password(password)
    end_all_sessions(session, user.id, keep_token)


def has_users(session: Session) -> bool:
    """Whether any user exists."""
    return session.scalar(select(func.count()).select_from(AppUser)) > 0
