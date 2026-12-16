from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from db.engine import database_session
from db.users import AppUser, Role
from services.passwords import MAX_LENGTH, PasswordRejected, hash_password, needs_rehash, verify_password
from services.sessions import LIFETIME, delete_expired, end_session, resolve_session, start_session
from services.throttle import LoginThrottle
from services.users import find_user, normalise_username, set_password

COOKIE = "pandaemonium_session"

throttle = LoginThrottle(per_address=20, per_username=5, window_seconds=15 * 60)

router = APIRouter(prefix="/auth", tags=["auth"])

DatabaseSession = Annotated[Session, Depends(database_session, scope="function")]
"""A database session committed before the response is sent, so a client never acts on a change that is not stored yet."""

Username = Annotated[str, Field(max_length=64)]
Password = Annotated[str, Field(max_length=MAX_LENGTH)]


class UserView(BaseModel):
    """A user as the frontend sees it."""

    id: int
    username: str
    role: Role
    active: bool
    created_at: datetime

    @classmethod
    def of(cls, user: AppUser) -> "UserView":
        return cls(id=user.id, username=user.username, role=Role(user.role), active=user.active,
                   created_at=user.created_at)


class Credentials(BaseModel):
    username: Username
    password: Password


class PasswordChange(BaseModel):
    current: Password
    new: Password


def current_user(request: Request, session: DatabaseSession) -> AppUser:
    """Dependency: the signed-in user, else 401. The cleanup of a stale session is committed before
    the 401, which would otherwise roll it back."""
    user = resolve_session(session, request.cookies.get(COOKIE))
    if user is None:
        session.commit()
        raise HTTPException(status_code=401, detail="auth.required")
    return user


def admin_user(user: Annotated[AppUser, Depends(current_user)]) -> AppUser:
    """Dependency: the signed-in user if they are an admin, else 403."""
    if user.role != Role.ADMIN:
        raise HTTPException(status_code=403, detail="auth.forbidden")
    return user


CurrentUser = Annotated[AppUser, Depends(current_user)]
AdminUser = Annotated[AppUser, Depends(admin_user)]


def _client_address(request: Request) -> str:
    return request.client.host if request.client else "unknown"


def _set_cookie(request: Request, response: Response, token: str) -> None:
    response.set_cookie(COOKIE, token, max_age=int(LIFETIME.total_seconds()), httponly=True,
                        secure=request.url.scheme == "https", samesite="lax", path="/")


def _throttle(request: Request, username: str) -> None:
    """Counts a password attempt and refuses it with 429 while the address or username is at its limit."""
    wait = throttle.attempt(_client_address(request), username)
    if wait:
        raise HTTPException(status_code=429, detail="auth.throttled", headers={"Retry-After": str(wait)})


@router.post("/login")
def login(credentials: Credentials, request: Request, response: Response, session: DatabaseSession) -> UserView:
    """
    Signs in with username and password. Wrong credentials and deactivated users get the same
    answer; repeated failures per address or username are answered with 429 for a while. A session
    the browser still holds is ended, and expired sessions of everyone are cleared on the way.
    """
    username = normalise_username(credentials.username)
    _throttle(request, username)
    user = find_user(session, username)
    valid = verify_password(user.password_hash if user else None, credentials.password)
    if user is None or not valid or not user.active:
        raise HTTPException(status_code=401, detail="auth.invalid")
    throttle.succeeded(_client_address(request), username)
    if needs_rehash(user.password_hash):
        user.password_hash = hash_password(credentials.password)
    end_session(session, request.cookies.get(COOKIE))
    delete_expired(session)
    _set_cookie(request, response, start_session(session, user))
    return UserView.of(user)


@router.post("/logout", status_code=204)
def logout(request: Request, response: Response, session: DatabaseSession) -> None:
    """Ends the current session and removes the cookie."""
    end_session(session, request.cookies.get(COOKIE))
    response.delete_cookie(COOKIE, path="/")


@router.get("/me")
def me(user: CurrentUser) -> UserView:
    """The signed-in user."""
    return UserView.of(user)


@router.post("/password", status_code=204)
def change_password(change: PasswordChange, request: Request, user: CurrentUser, session: DatabaseSession) -> None:
    """
    Changes the own password after checking the current one; other sessions of the user end. Wrong
    current passwords count against the same limits as failed sign-ins.
    """
    _throttle(request, user.username)
    if not verify_password(user.password_hash, change.current):
        raise HTTPException(status_code=400, detail="password.wrongCurrent")
    throttle.succeeded(_client_address(request), user.username)
    try:
        set_password(session, user, change.new, keep_token=request.cookies.get(COOKIE))
    except PasswordRejected as rejected:
        raise HTTPException(status_code=400, detail=str(rejected))
