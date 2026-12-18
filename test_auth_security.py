import unittest

from app import create_app
from config import Config
from extensions import db
from models import Admin, Student


class AuthTestConfig(Config):
    TESTING = True
    WTF_CSRF_ENABLED = False
    SESSION_COOKIE_SECURE = False

class LibrixAuthSecurityTest(unittest.TestCase):
    def setUp(self):
        self.app = create_app(AuthTestConfig)
        self.app_context = self.app.app_context()
        self.app_context.push()
        db.session.query(Student).filter(Student.email.like("phase3%@example.test")).delete(synchronize_session=False)
        db.session.query(Admin).filter(Admin.email.like("phase3%@example.test")).delete(synchronize_session=False)
        db.session.commit()

        self.student_one = Student(
            student_number="PHASE3-001",
            name="Phase3 Student One",
            email="phase3-one@example.test",
        )
        self.student_one.set_password("StudentPass123")
        self.student_two = Student(
            student_number="PHASE3-002",
            name="Phase3 Student Two",
            email="phase3-two@example.test",
        )
        self.student_two.set_password("StudentPass456")
        self.inactive_student = Student(
            student_number="PHASE3-003",
            name="Inactive Student",
            email="phase3-inactive@example.test",
            is_active=False,
        )
        self.inactive_student.set_password("InactivePass123")
        self.admin = Admin(
            name="Phase3 Admin",
            email="phase3-admin@example.test",
        )
        self.admin.set_password("AdminPass123")
        db.session.add_all([self.student_one, self.student_two, self.inactive_student, self.admin])
        db.session.commit()
        self.client = self.app.test_client()

    def tearDown(self):
        db.session.remove()
        db.session.query(Student).filter(Student.email.like("phase3%@example.test")).delete(synchronize_session=False)
        db.session.query(Admin).filter(Admin.email.like("phase3%@example.test")).delete(synchronize_session=False)
        db.session.commit()
        self.app_context.pop()

    def login_student(self, email="phase3-one@example.test", password="StudentPass123"):
        return self.client.post(
            "/student/login",
            data={"email": email, "password": password},
            follow_redirects=False,
        )

    def login_admin(self):
        return self.client.post(
            "/admin/login",
            data={"email": "phase3-admin@example.test", "password": "AdminPass123"},
            follow_redirects=False,
        )

    def test_student_and_admin_logins_are_separate(self):
        response = self.login_student()
        self.assertEqual(response.status_code, 302)
        self.assertTrue(response.headers["Location"].endswith("/student/dashboard"))
        self.client.post("/logout")

        response = self.login_admin()
        self.assertEqual(response.status_code, 302)
        self.assertTrue(response.headers["Location"].endswith("/admin/dashboard"))

    def test_student_cannot_access_admin_dashboard(self):
        self.login_student()
        response = self.client.get("/admin/dashboard")
        self.assertEqual(response.status_code, 403)

    def test_admin_cannot_access_student_dashboard(self):
        self.login_admin()
        response = self.client.get("/student/dashboard")
        self.assertEqual(response.status_code, 403)

    def test_student_dashboard_never_exposes_supplied_student_id(self):
        self.login_student()
        own = self.client.get("/student/dashboard")
        missing = self.client.get("/student/dashboard/999999")
        self.assertEqual(own.status_code, 200)
        self.assertEqual(missing.status_code, 404)
        self.assertIn(b"Phase3 Student One", own.data)
        self.assertNotIn(b"Phase3 Student Two", own.data)
        self.assertIn(b'action="/logout"', own.data)
        self.assertIn(b">Logout</button>", own.data)

    def test_inactive_student_cannot_login(self):
        response = self.login_student(
            "phase3-inactive@example.test",
            "InactivePass123",
        )
        self.assertEqual(response.status_code, 302)
        self.assertTrue(response.headers["Location"].endswith("/student/login"))
        self.assertEqual(self.client.get("/student/dashboard").status_code, 401)

    def test_password_hash_is_not_plaintext_and_password_change_works(self):
        self.assertNotEqual(self.student_one.password_hash, "StudentPass123")
        self.assertTrue(self.student_one.check_password("StudentPass123"))
        self.login_student()
        response = self.client.post(
            "/student/password",
            data={
                "current_password": "StudentPass123",
                "new_password": "ChangedPass123",
                "confirm_password": "ChangedPass123",
            },
            follow_redirects=False,
        )
        self.assertEqual(response.status_code, 302)
        db.session.expire_all()
        changed = db.session.get(Student, self.student_one.id)
        self.assertTrue(changed.check_password("ChangedPass123"))

    def test_logout_clears_authenticated_session(self):
        self.login_student()
        self.assertEqual(self.client.get("/student/dashboard").status_code, 200)
        response = self.client.post("/logout", follow_redirects=False)
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.client.get("/student/dashboard").status_code, 401)

    def test_account_activation_and_deactivation(self):
        self.login_admin()
        deactivate = self.client.post(
            f"/admin/students/{self.student_one.id}/deactivate"
        )
        self.assertEqual(deactivate.status_code, 302)
        db.session.expire_all()
        self.assertFalse(db.session.get(Student, self.student_one.id).is_active)
        activate = self.client.post(
            f"/admin/students/{self.student_one.id}/activate"
        )
        self.assertEqual(activate.status_code, 302)
        db.session.expire_all()
        self.assertTrue(db.session.get(Student, self.student_one.id).is_active)

    def test_csrf_rejects_post_without_token(self):
        csrf_app = create_app(Config)
        csrf_app.config.update(TESTING=True)
        client = csrf_app.test_client()
        response = client.post(
            "/student/login",
            data={"email": "nobody@example.test", "password": "nobody"},
        )
        self.assertEqual(response.status_code, 400)


if __name__ == "__main__":
    unittest.main()
