import unittest
from pathlib import Path

from sqlalchemy import inspect

from app import create_app
from config import Config
from extensions import db
from models import Admin, Student


class Phase7TestConfig(Config):
    TESTING = True
    WTF_CSRF_ENABLED = False
    SESSION_COOKIE_SECURE = False


class LibrixPhase7Test(unittest.TestCase):
    def setUp(self):
        self.app = create_app(Phase7TestConfig)
        self.app_context = self.app.app_context()
        self.app_context.push()
        self.admin = db.session.query(Admin).filter_by(email="phase7-admin@example.test").first()
        if not self.admin:
            self.admin = Admin(name="Phase7 Admin", email="phase7-admin@example.test")
            self.admin.set_password("Phase7Admin123")
            db.session.add(self.admin)
        self.student = db.session.query(Student).filter_by(email="phase7-student@example.test").first()
        if not self.student:
            self.student = Student(
                student_number="P7-001",
                name="Phase7 Student",
                email="phase7-student@example.test",
            )
            self.student.set_password("Phase7Student123")
            db.session.add(self.student)
        db.session.commit()
        self.client = self.app.test_client()

    def tearDown(self):
        db.session.query(Student).filter_by(email="phase7-student@example.test").delete(synchronize_session=False)
        db.session.query(Admin).filter_by(email="phase7-admin@example.test").delete(synchronize_session=False)
        db.session.commit()
        db.session.remove()
        self.app_context.pop()

    def test_health_and_public_pages_render(self):
        for path in ("/", "/health", "/student/login", "/admin/login"):
            response = self.client.get(path)
            self.assertIn(response.status_code, (200,))
        response = self.client.get("/definitely-missing-phase7-route")
        self.assertEqual(response.status_code, 404)

    def test_protected_dashboards_require_authentication(self):
        self.assertEqual(self.client.get("/student/dashboard").status_code, 401)
        self.assertEqual(self.client.get("/admin/dashboard").status_code, 401)

    def test_separate_login_and_role_rejection(self):
        student_login = self.client.post(
            "/student/login",
            data={"email": "phase7-student@example.test", "password": "Phase7Student123"},
        )
        self.assertEqual(student_login.status_code, 302)
        self.assertEqual(self.client.get("/student/dashboard").status_code, 200)
        self.assertEqual(self.client.get("/admin/dashboard").status_code, 403)
        self.client.post("/logout")

        admin_login = self.client.post(
            "/admin/login",
            data={"email": "phase7-admin@example.test", "password": "Phase7Admin123"},
        )
        self.assertEqual(admin_login.status_code, 302)
        self.assertEqual(self.client.get("/admin/dashboard").status_code, 200)
        self.assertEqual(self.client.get("/student/dashboard").status_code, 403)

    def test_security_headers_and_password_storage(self):
        response = self.client.get("/")
        self.assertEqual(response.headers.get("X-Content-Type-Options"), "nosniff")
        self.assertEqual(response.headers.get("X-Frame-Options"), "DENY")
        self.assertTrue(response.headers.get("Referrer-Policy"))
        self.assertNotEqual(self.student.password_hash, "Phase7Student123")
        self.assertTrue(self.student.check_password("Phase7Student123"))

    def test_csrf_protection_is_enabled_in_production_config(self):
        csrf_app = create_app(Config)
        csrf_app.config.update(TESTING=True)
        response = csrf_app.test_client().post(
            "/student/login",
            data={"email": "nobody@example.test", "password": "nobody"},
        )
        self.assertEqual(response.status_code, 400)

    def test_database_schema_contains_required_tables_and_foreign_keys(self):
        inspector = inspect(db.engine)
        required = {
            "admins",
            "students",
            "books",
            "categories",
            "authors",
            "borrow_transactions",
            "reservations",
            "fines",
            "fine_settings",
            "notifications",
            "announcements",
            "reading_goals",
            "reading_progress",
            "achievements",
            "activity_logs",
            "book_authors",
        }
        tables = set(inspector.get_table_names())
        self.assertTrue(required.issubset(tables))
        foreign_key_count = sum(
            len(inspector.get_foreign_keys(table))
            for table in tables
        )
        self.assertGreaterEqual(foreign_key_count, 17)

    def test_all_jinja_templates_compile(self):
        for template in self.app.jinja_env.list_templates():
            if template.endswith(".html"):
                self.app.jinja_env.get_template(template)

    def test_responsive_css_contains_mobile_and_tablet_rules(self):
        css_path = Path(self.app.root_path) / "static" / "css" / "app.css"
        css = css_path.read_text(encoding="utf-8")
        self.assertIn("@media (max-width: 991.98px)", css)
        self.assertIn("@media (max-width: 575.98px)", css)
        base_path = Path(self.app.root_path) / "templates" / "base.html"
        base = base_path.read_text(encoding="utf-8")
        self.assertIn('name="viewport"', base)
        self.assertIn("bootstrap@5.3.3", base)


if __name__ == "__main__":
    unittest.main()
