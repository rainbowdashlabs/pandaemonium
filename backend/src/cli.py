import argparse
import getpass
import sys

from db.engine import SessionFactory
from db.migrate import upgrade
from db.users import Role
from services.passwords import PasswordRejected
from services.users import UserRejected, create_user
from web.settings import settings


def create_admin(username: str) -> int:
    """Creates an admin, asking for the password twice on the terminal."""
    password = getpass.getpass("Password: ")
    if password != getpass.getpass("Repeat password: "):
        print("The passwords differ.", file=sys.stderr)
        return 1
    upgrade(settings.database_url)
    with SessionFactory() as session:
        try:
            create_user(session, username, password, Role.ADMIN)
        except (UserRejected, PasswordRejected) as rejected:
            print(f"Refused: {rejected}", file=sys.stderr)
            return 1
        session.commit()
    print(f"Created admin {username}.")
    return 0


def main() -> int:
    """Command line entry point: `python -m cli <command>`."""
    parser = argparse.ArgumentParser(prog="python -m cli")
    commands = parser.add_subparsers(dest="command", required=True)
    admin = commands.add_parser("create-admin", help="Create an admin account")
    admin.add_argument("username")
    arguments = parser.parse_args()
    if arguments.command == "create-admin":
        return create_admin(arguments.username)
    return 2


if __name__ == "__main__":
    sys.exit(main())
