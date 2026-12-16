from fastapi.testclient import TestClient

import main
import web.auth
from db.engine import SessionFactory
from db.users import Role
from services.throttle import LoginThrottle
from services.users import create_user

PASSWORD = "correct horse battery"


def make_user(username: str, role: Role = Role.USER, password: str = PASSWORD) -> int:
    """Creates and commits a user, returns its id."""
    with SessionFactory.begin() as session:
        return create_user(session, username, password, role).id


def app_client() -> TestClient:
    """
    A client that sends the header every changing request needs. It runs without the app's lifespan,
    since `DatabaseTestCase` migrates the database itself; `with` closes it.
    """
    web.auth.throttle = LoginThrottle(per_address=20, per_username=5, window_seconds=900)
    return TestClient(main.app, headers={"X-Requested-With": "pandaemonium"})


def signed_in(username: str, password: str = PASSWORD) -> TestClient:
    """A client already signed in as the user."""
    client = app_client()
    response = client.post("/api/auth/login", json={"username": username, "password": password})
    assert response.status_code == 200, response.text
    return client
