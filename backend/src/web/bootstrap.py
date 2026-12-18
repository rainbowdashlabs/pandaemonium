import logging
import os

from sqlalchemy.orm import Session

from db.users import Role
from services.passwords import PasswordRejected
from services.users import UserRejected, create_user, has_users

logger = logging.getLogger(__name__)


def create_first_admin(session: Session) -> None:
    """
    Creates an admin from ADMIN_USERNAME and ADMIN_PASSWORD while no user exists yet. Once there
    is any user, the variables are ignored, so a later change of them changes nothing.
    """
    username = os.getenv("ADMIN_USERNAME", "").strip()
    password = os.getenv("ADMIN_PASSWORD", "")
    if has_users(session):
        return
    if not username or not password:
        logger.warning("No user exists yet; set ADMIN_USERNAME and ADMIN_PASSWORD or run `python -m cli create-admin`")
        return
    try:
        create_user(session, username, password, Role.ADMIN)
    except (UserRejected, PasswordRejected) as rejected:
        raise RuntimeError(f"ADMIN_USERNAME or ADMIN_PASSWORD is not accepted: {rejected}") from rejected
    logger.info("Created the first admin %s", username)
