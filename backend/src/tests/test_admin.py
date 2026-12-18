import os

from sqlalchemy import select

from db.engine import SessionFactory
from db.users import AppUser, Role, UserSession
from tests.auth_client import PASSWORD, app_client, make_user, signed_in
from tests.database import DatabaseTestCase
from web.bootstrap import create_first_admin


class AdminUsersTest(DatabaseTestCase):
    def setUp(self):
        super().setUp()
        self.admin_id = make_user("root", Role.ADMIN)
        self.admin = signed_in("root")

    def tearDown(self):
        self.admin.close()
        super().tearDown()

    def test_admin_creates_lists_and_changes_users(self):
        created = self.admin.post("/api/admin/users", json={"username": "Bob", "password": PASSWORD})
        self.assertEqual(201, created.status_code)
        self.assertEqual("bob", created.json()["username"])
        self.assertEqual("user", created.json()["role"])
        names = [user["username"] for user in self.admin.get("/api/admin/users").json()]
        self.assertEqual(["bob", "root"], names)
        changed = self.admin.patch(f"/api/admin/users/{created.json()['id']}", json={"role": "admin"})
        self.assertEqual("admin", changed.json()["role"])

    def test_invalid_and_taken_usernames_and_weak_passwords_are_refused(self):
        for body, detail in (
            ({"username": "ROOT", "password": PASSWORD}, "user.nameTaken"),
            ({"username": "a", "password": PASSWORD}, "user.invalidName"),
            ({"username": "with space", "password": PASSWORD}, "user.invalidName"),
            ({"username": "carol", "password": "short"}, "password.tooShort"),
        ):
            response = self.admin.post("/api/admin/users", json=body)
            self.assertEqual(400, response.status_code, body)
            self.assertEqual(detail, response.json()["detail"], body)

    def test_users_cannot_reach_the_admin_api(self):
        make_user("bob")
        with signed_in("bob") as bob:
            self.assertEqual(403, bob.get("/api/admin/users").status_code)
            self.assertEqual(403, bob.post("/api/admin/users", json={"username": "x" * 5, "password": PASSWORD}).status_code)
            self.assertEqual(403, bob.patch(f"/api/admin/users/{self.admin_id}", json={"active": False}).status_code)
        with app_client() as anonymous:
            self.assertEqual(401, anonymous.get("/api/admin/users").status_code)

    def test_the_last_active_admin_can_be_neither_demoted_nor_deactivated(self):
        for change in ({"role": "user"}, {"active": False}):
            response = self.admin.patch(f"/api/admin/users/{self.admin_id}", json=change)
            self.assertEqual("user.lastAdmin", response.json()["detail"], change)
        second = make_user("second", Role.ADMIN)
        self.assertEqual(200, self.admin.patch(f"/api/admin/users/{second}", json={"active": False}).status_code)
        self.assertEqual("user.lastAdmin",
                         self.admin.patch(f"/api/admin/users/{self.admin_id}", json={"role": "user"}).json()["detail"])

    def test_deactivating_and_resetting_end_the_users_sessions(self):
        bob = make_user("bob")
        with signed_in("bob") as client:
            self.admin.patch(f"/api/admin/users/{bob}", json={"active": False})
            self.assertEqual(401, client.get("/api/auth/me").status_code)
        self.admin.patch(f"/api/admin/users/{bob}", json={"active": True})
        with signed_in("bob") as client:
            reset = self.admin.post(f"/api/admin/users/{bob}/password", json={"password": "a brand new secret"})
            self.assertEqual(204, reset.status_code)
            self.assertEqual(401, client.get("/api/auth/me").status_code)
        with SessionFactory() as session:
            self.assertEqual([], session.scalars(select(UserSession).where(UserSession.user_id == bob)).all())

    def test_reset_with_a_weak_password_is_refused(self):
        bob = make_user("bob")
        response = self.admin.post(f"/api/admin/users/{bob}/password", json={"password": "short"})
        self.assertEqual("password.tooShort", response.json()["detail"])

    def test_unknown_user_is_404(self):
        self.assertEqual(404, self.admin.patch("/api/admin/users/9999", json={"active": False}).status_code)
        self.assertEqual(404, self.admin.post("/api/admin/users/9999/password", json={"password": PASSWORD}).status_code)


class FirstAdminTest(DatabaseTestCase):
    def test_first_admin_comes_from_the_environment_only_while_no_user_exists(self):
        os.environ.update(ADMIN_USERNAME="Owner", ADMIN_PASSWORD=PASSWORD)
        try:
            with SessionFactory.begin() as session:
                create_first_admin(session)
            os.environ["ADMIN_USERNAME"] = "other"
            with SessionFactory.begin() as session:
                create_first_admin(session)
        finally:
            del os.environ["ADMIN_USERNAME"], os.environ["ADMIN_PASSWORD"]
        with SessionFactory() as session:
            users = session.scalars(select(AppUser)).all()
        self.assertEqual([("owner", "admin")], [(user.username, user.role) for user in users])

    def test_rejected_values_stop_the_start(self):
        os.environ.update(ADMIN_USERNAME="owner", ADMIN_PASSWORD="short")
        try:
            with self.assertRaises(RuntimeError), SessionFactory.begin() as session:
                create_first_admin(session)
        finally:
            del os.environ["ADMIN_USERNAME"], os.environ["ADMIN_PASSWORD"]
