from datetime import UTC, datetime, timedelta

from fastapi.testclient import TestClient
from sqlalchemy import select, update

import main
import web.auth
from db.engine import SessionFactory
from db.users import AppUser, Role, UserSession
from services.sessions import delete_expired
from services.throttle import LoginThrottle
from tests.auth_client import PASSWORD, app_client, make_user, signed_in
from tests.database import DatabaseTestCase


class LoginTest(DatabaseTestCase):
    def test_login_sets_an_http_only_cookie_and_me_returns_the_user(self):
        make_user("Alice")
        with app_client() as client:
            response = client.post("/api/auth/login", json={"username": " ALICE ", "password": PASSWORD})
            self.assertEqual(200, response.status_code)
            cookie = response.headers["set-cookie"]
            self.assertIn("HttpOnly", cookie)
            self.assertIn("SameSite=lax", cookie)
            self.assertNotIn("Secure", cookie)
            me = client.get("/api/auth/me").json()
        self.assertEqual("alice", me["username"])
        self.assertEqual("user", me["role"])
        self.assertNotIn("password_hash", me)

    def test_only_the_token_hash_is_stored(self):
        make_user("alice")
        with app_client() as client:
            client.post("/api/auth/login", json={"username": "alice", "password": PASSWORD})
            token = client.cookies.get("pandaemonium_session")
        with SessionFactory() as session:
            stored = session.scalars(select(UserSession.token_hash)).all()
        self.assertEqual(1, len(stored))
        self.assertNotEqual(token, stored[0])

    def test_wrong_password_unknown_user_and_deactivated_user_get_the_same_answer(self):
        make_user("alice")
        bob = make_user("bob")
        with SessionFactory.begin() as session:
            session.execute(update(AppUser).where(AppUser.id == bob).values(active=False))
        with app_client() as client:
            answers = [client.post("/api/auth/login", json=credentials) for credentials in (
                {"username": "alice", "password": "wrong password!"},
                {"username": "nobody", "password": PASSWORD},
                {"username": "bob", "password": PASSWORD},
            )]
        self.assertEqual({401}, {answer.status_code for answer in answers})
        self.assertEqual({"auth.invalid"}, {answer.json()["detail"] for answer in answers})

    def test_me_without_session_is_401(self):
        with app_client() as client:
            self.assertEqual(401, client.get("/api/auth/me").status_code)

    def test_logout_ends_the_session(self):
        make_user("alice")
        client = signed_in("alice")
        with client:
            self.assertEqual(204, client.post("/api/auth/logout").status_code)
            self.assertEqual(401, client.get("/api/auth/me").status_code)

    def test_expired_session_is_rejected_and_deleted(self):
        make_user("alice")
        client = signed_in("alice")
        with SessionFactory.begin() as session:
            session.execute(update(UserSession).values(expires_at=datetime.now(UTC) - timedelta(seconds=1)))
        with client:
            self.assertEqual(401, client.get("/api/auth/me").status_code)
        with SessionFactory() as session:
            self.assertEqual([], session.scalars(select(UserSession)).all())

    def test_use_moves_the_expiry_ahead(self):
        make_user("alice")
        client = signed_in("alice")
        old = datetime.now(UTC) - timedelta(days=2)
        with SessionFactory.begin() as session:
            session.execute(update(UserSession).values(last_seen_at=old, expires_at=old + timedelta(days=30)))
        with client:
            client.get("/api/auth/me")
        with SessionFactory() as session:
            expires = session.scalar(select(UserSession.expires_at))
        self.assertGreater(expires, datetime.now(UTC) + timedelta(days=29))


class ThrottleTest(DatabaseTestCase):
    def test_repeated_failures_for_a_username_are_answered_with_429(self):
        make_user("alice")
        with app_client() as client:
            for _ in range(5):
                self.assertEqual(401, client.post(
                    "/api/auth/login", json={"username": "alice", "password": "wrong password!"}).status_code)
            blocked = client.post("/api/auth/login", json={"username": "alice", "password": PASSWORD})
        self.assertEqual(429, blocked.status_code)
        self.assertGreater(int(blocked.headers["retry-after"]), 0)

    def test_whitespace_and_case_variants_share_the_username_count(self):
        make_user("alice")
        with app_client() as client:
            for variant in ("alice", " alice", "ALICE ", "alice\t", " Alice  "):
                self.assertEqual(401, client.post(
                    "/api/auth/login", json={"username": variant, "password": "wrong password!"}).status_code)
            self.assertEqual(429, client.post(
                "/api/auth/login", json={"username": "alice", "password": PASSWORD}).status_code)

    def test_repeated_failures_from_one_address_are_answered_with_429(self):
        with app_client() as client:
            web.auth.throttle = LoginThrottle(per_address=3, per_username=10, window_seconds=900)
            for index in range(3):
                client.post("/api/auth/login", json={"username": f"user{index}", "password": "wrong password!"})
            self.assertEqual(429, client.post(
                "/api/auth/login", json={"username": "someone", "password": PASSWORD}).status_code)

    def test_overlong_credentials_are_refused_before_anything_is_counted(self):
        with app_client() as client:
            response = client.post("/api/auth/login", json={"username": "a" * 65, "password": PASSWORD})
        self.assertEqual(422, response.status_code)

    def test_attempts_leave_the_window(self):
        now = [0.0]
        throttle = LoginThrottle(per_address=3, per_username=2, window_seconds=60, clock=lambda: now[0])
        self.assertEqual(0, throttle.attempt("1.2.3.4", "alice"))
        self.assertEqual(0, throttle.attempt("1.2.3.4", "alice"))
        self.assertGreater(throttle.attempt("5.6.7.8", "alice"), 0)
        self.assertEqual(0, throttle.attempt("1.2.3.4", "bob"))
        self.assertGreater(throttle.attempt("1.2.3.4", "dave"), 0)
        now[0] = 61
        self.assertEqual(0, throttle.attempt("1.2.3.4", "alice"))

    def test_success_takes_back_the_attempt_and_clears_the_username(self):
        throttle = LoginThrottle(per_address=2, per_username=2, window_seconds=60)
        throttle.attempt("1.2.3.4", "alice")
        throttle.attempt("1.2.3.4", "alice")
        throttle.succeeded("1.2.3.4", "alice")
        self.assertEqual(0, throttle.attempt("1.2.3.4", "alice"))
        self.assertGreater(throttle.attempt("1.2.3.4", "alice"), 0)


class CsrfTest(DatabaseTestCase):
    def test_changing_requests_without_the_app_header_are_refused(self):
        make_user("alice")
        with TestClient(main.app) as client:
            response = client.post("/api/auth/login", json={"username": "alice", "password": PASSWORD})
            self.assertEqual(403, response.status_code)
            self.assertEqual("auth.missingHeader", response.json()["detail"])
            self.assertEqual(401, client.get("/api/auth/me").status_code)
        admin = make_user("root", Role.ADMIN)
        with signed_in("root") as signed:
            del signed.headers["X-Requested-With"]
            for method, path, body in (("PATCH", f"/api/admin/users/{admin}", {"active": False}),
                                       ("POST", "/api/admin/users", {"username": "carol", "password": PASSWORD}),
                                       ("POST", "/api/auth/logout", None)):
                refused = signed.request(method, path, json=body)
                self.assertEqual(403, refused.status_code, path)
            self.assertEqual(200, signed.get("/api/auth/me").status_code)


class PasswordChangeTest(DatabaseTestCase):
    def test_change_needs_the_current_password_and_ends_other_sessions(self):
        make_user("alice")
        first = signed_in("alice")
        second = signed_in("alice")
        with second:
            wrong = second.post("/api/auth/password", json={"current": "nope nope nope", "new": "another long secret"})
            self.assertEqual("password.wrongCurrent", wrong.json()["detail"])
            short = second.post("/api/auth/password", json={"current": PASSWORD, "new": "short"})
            self.assertEqual("password.tooShort", short.json()["detail"])
            changed = second.post("/api/auth/password", json={"current": PASSWORD, "new": "another long secret"})
            self.assertEqual(204, changed.status_code)
            self.assertEqual(200, second.get("/api/auth/me").status_code)
        with first:
            self.assertEqual(401, first.get("/api/auth/me").status_code)
        with app_client() as client:
            self.assertEqual(401, client.post(
                "/api/auth/login", json={"username": "alice", "password": PASSWORD}).status_code)
            self.assertEqual(200, client.post(
                "/api/auth/login", json={"username": "alice", "password": "another long secret"}).status_code)

    def test_wrong_current_passwords_are_throttled(self):
        make_user("alice")
        with signed_in("alice") as client:
            for _ in range(5):
                client.post("/api/auth/password", json={"current": "nope nope nope", "new": "another long secret"})
            blocked = client.post("/api/auth/password", json={"current": PASSWORD, "new": "another long secret"})
        self.assertEqual(429, blocked.status_code)


class SessionHousekeepingTest(DatabaseTestCase):
    def test_signing_in_again_ends_the_session_the_browser_held(self):
        make_user("alice")
        make_user("bob")
        with signed_in("alice") as client:
            client.post("/api/auth/login", json={"username": "bob", "password": PASSWORD})
        with SessionFactory() as session:
            owners = session.scalars(select(UserSession.user_id)).all()
        self.assertEqual(1, len(owners))

    def test_delete_expired_removes_only_expired_sessions(self):
        make_user("alice")
        signed_in("alice").close()
        signed_in("alice").close()
        with SessionFactory.begin() as session:
            first = session.scalars(select(UserSession.token_hash)).first()
            session.execute(update(UserSession).where(UserSession.token_hash == first)
                            .values(expires_at=datetime.now(UTC) - timedelta(seconds=1)))
        with SessionFactory.begin() as session:
            self.assertEqual(1, delete_expired(session))
            self.assertEqual(1, len(session.scalars(select(UserSession)).all()))
