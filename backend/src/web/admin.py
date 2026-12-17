from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from sqlalchemy import select

from db.users import AppUser, Role
from services.passwords import PasswordRejected
from services.users import UserRejected, create_user, set_password, update_user
from web.auth import AdminUser, DatabaseSession, Password, Username, UserView

router = APIRouter(prefix="/admin/users", tags=["admin"])


class NewUser(BaseModel):
    username: Username
    password: Password
    role: Role = Role.USER


class UserChange(BaseModel):
    role: Role | None = None
    active: bool | None = None


class PasswordReset(BaseModel):
    password: Password


def _user(session, user_id: int) -> AppUser:
    user = session.get(AppUser, user_id)
    if user is None:
        raise HTTPException(status_code=404, detail="user.notFound")
    return user


@router.get("")
def list_users(_: AdminUser, session: DatabaseSession) -> list[UserView]:
    """All users, ordered by username."""
    return [UserView.of(user) for user in session.scalars(select(AppUser).order_by(AppUser.username))]


@router.post("", status_code=201)
def add_user(new: NewUser, _: AdminUser, session: DatabaseSession) -> UserView:
    """Creates a user with a starting password."""
    try:
        return UserView.of(create_user(session, new.username, new.password, new.role))
    except (UserRejected, PasswordRejected) as rejected:
        raise HTTPException(status_code=400, detail=str(rejected))


@router.patch("/{user_id}")
def change_user(user_id: int, change: UserChange, _: AdminUser, session: DatabaseSession) -> UserView:
    """Changes role or active flag of a user."""
    try:
        return UserView.of(update_user(session, _user(session, user_id), change.role, change.active))
    except UserRejected as rejected:
        raise HTTPException(status_code=400, detail=str(rejected))


@router.post("/{user_id}/password", status_code=204)
def reset_password(user_id: int, reset: PasswordReset, _: AdminUser, session: DatabaseSession) -> None:
    """Sets a new password for a user and ends all of their sessions."""
    try:
        set_password(session, _user(session, user_id), reset.password)
    except PasswordRejected as rejected:
        raise HTTPException(status_code=400, detail=str(rejected))
