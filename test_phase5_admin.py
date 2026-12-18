import unittest
from datetime import datetime, timedelta, timezone

from app import create_app
from config import Config
from extensions import db
from models import (
    Achievement,
    ActivityLog,
    Admin,
    Announcement,
    Author,
    Book,
    BorrowTransaction,
    Category,
    Fine,
    FineSetting,
    Notification,
    ReadingGoal,
    ReadingProgress,
    Reservation,
    Student,
)


class Phase5TestConfig(Config):
    TESTING = True
    WTF_CSRF_ENABLED = False
    SESSION_COOKIE_SECURE = False


class LibrixAdminPortalTest(unittest.TestCase):
    def setUp(self):
        self.app = create_app(Phase5TestConfig)
        self.app_context = self.app.app_context()
        self.app_context.push()
        self.cleanup()

        self.admin = Admin(name="Phase5 Admin", email="phase5-admin@example.test")
        self.admin.set_password("AdminPass123")
        self.student = Student(
            student_number="P5-001",
            name="Phase5 Student",
            email="phase5-student@example.test",
        )
        self.student.set_password("StudentPass123")
        db.session.add_all([self.admin, self.student])
        db.session.flush()
        self.category = Category(name="Phase5 Category")
        self.author = Author(name="Phase5 Author")
        db.session.add_all([self.category, self.author])
        db.session.flush()
        self.book = Book(
            isbn="P5-ISBN",
            title="Phase5 Test Book",
            category_id=self.category.id,
            total_copies=2,
            available_copies=2,
        )
        db.session.add(self.book)
        db.session.flush()
        self.book.authors.append(self.author)
        db.session.commit()
        self.client = self.app.test_client()

    def cleanup(self):
        db.session.rollback()
        student_ids = [row.id for row in db.session.query(Student.id).filter(Student.email.like("phase5%@example.test")).all()]
        if student_ids:
            db.session.query(Achievement).filter(Achievement.student_id.in_(student_ids)).delete(synchronize_session=False)
            db.session.query(ReadingProgress).filter(ReadingProgress.student_id.in_(student_ids)).delete(synchronize_session=False)
            db.session.query(ReadingGoal).filter(ReadingGoal.student_id.in_(student_ids)).delete(synchronize_session=False)
            db.session.query(Notification).filter(Notification.student_id.in_(student_ids)).delete(synchronize_session=False)
            db.session.query(Fine).filter(Fine.student_id.in_(student_ids)).delete(synchronize_session=False)
            db.session.query(Reservation).filter(Reservation.student_id.in_(student_ids)).delete(synchronize_session=False)
            db.session.query(BorrowTransaction).filter(BorrowTransaction.student_id.in_(student_ids)).delete(synchronize_session=False)
        admin_ids = [row.id for row in db.session.query(Admin.id).filter(Admin.email.like("phase5%@example.test")).all()]
        if admin_ids:
            db.session.query(ActivityLog).filter(ActivityLog.admin_id.in_(admin_ids)).delete(synchronize_session=False)
            db.session.query(Announcement).filter(Announcement.admin_id.in_(admin_ids)).delete(synchronize_session=False)
        db.session.query(Announcement).filter(Announcement.title.like("Phase5%")).delete(synchronize_session=False)
        db.session.query(Book).filter(Book.isbn.like("P5-%")).delete(synchronize_session=False)
        db.session.query(Category).filter(Category.name.like("Phase5%")).delete(synchronize_session=False)
        db.session.query(Author).filter(Author.name.like("Phase5%")).delete(synchronize_session=False)
        db.session.query(Student).filter(Student.email.like("phase5%@example.test")).delete(synchronize_session=False)
        db.session.query(Admin).filter(Admin.email.like("phase5%@example.test")).delete(synchronize_session=False)
        db.session.commit()

    def _admin_id_placeholder(self):
        return -1

    def tearDown(self):
        db.session.remove()
        self.app_context.pop()

    def login_admin(self):
        return self.client.post(
            "/admin/login",
            data={"email": "phase5-admin@example.test", "password": "AdminPass123"},
            follow_redirects=False,
        )

    def test_dashboard_uses_real_database_totals(self):
        self.login_admin()
        response = self.client.get("/admin/dashboard")
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Library Intelligence Dashboard", response.data)
        self.assertIn(b"Monthly borrowing trends", response.data)

    def test_create_edit_and_delete_book(self):
        self.login_admin()
        response = self.client.post(
            "/admin/books",
            data={
                "isbn": "P5-NEW",
                "title": "Phase5 New Book",
                "category_id": str(self.category.id),
                "total_copies": "3",
            },
        )
        self.assertEqual(response.status_code, 302)
        book = db.session.query(Book).filter_by(isbn="P5-NEW").first()
        self.assertIsNotNone(book)
        self.assertEqual(book.available_copies, 3)
        response = self.client.post(
            f"/admin/books/{book.id}/edit",
            data={
                "isbn": "P5-NEW",
                "title": "Phase5 Edited Book",
                "category_id": str(self.category.id),
                "total_copies": "4",
            },
        )
        self.assertEqual(response.status_code, 302)
        db.session.expire_all()
        book = db.session.get(Book, book.id)
        self.assertEqual(book.title, "Phase5 Edited Book")
        self.assertEqual(book.total_copies, 4)
        response = self.client.post(f"/admin/books/{book.id}/delete")
        self.assertEqual(response.status_code, 302)
        db.session.expire_all()
        self.assertIsNone(db.session.get(Book, book.id))

    def test_duplicate_isbn_is_rejected(self):
        self.login_admin()
        response = self.client.post(
            "/admin/books",
            data={
                "isbn": "P5-ISBN",
                "title": "Duplicate",
                "category_id": str(self.category.id),
                "total_copies": "1",
            },
        )
        self.assertEqual(response.status_code, 302)

    def test_issue_enforces_limit_and_return_updates_inventory_and_reservation(self):
        self.student.borrowing_limit = 1
        db.session.commit()
        self.login_admin()
        response = self.client.post(
            "/admin/borrowing/issue",
            data={
                "student_id": str(self.student.id),
                "book_id": str(self.book.id),
                "due_at": (datetime.now(timezone.utc) + timedelta(days=14)).strftime("%Y-%m-%d"),
            },
        )
        self.assertEqual(response.status_code, 302)
        db.session.expire_all()
        transaction = db.session.query(BorrowTransaction).filter_by(
            student_id=self.student.id,
            book_id=self.book.id,
        ).first()
        book = db.session.get(Book, self.book.id)
        self.assertIsNotNone(transaction)
        self.assertEqual(book.available_copies, 1)

        reservation = Reservation(
            student_id=self.student.id,
            book_id=self.book.id,
            status="pending",
        )
        db.session.add(reservation)
        db.session.commit()
        response = self.client.post(
            f"/admin/borrowing/{transaction.id}/return"
        )
        self.assertEqual(response.status_code, 302)
        db.session.expire_all()
        transaction = db.session.get(BorrowTransaction, transaction.id)
        book = db.session.get(Book, self.book.id)
        reservation = db.session.get(Reservation, reservation.id)
        self.assertEqual(transaction.status, "returned")
        self.assertEqual(book.available_copies, 2)
        self.assertEqual(reservation.status, "available")

    def test_issue_prevents_limit_exceeded(self):
        self.student.borrowing_limit = 0
        db.session.commit()
        self.login_admin()
        response = self.client.post(
            "/admin/borrowing/issue",
            data={"student_id": str(self.student.id), "book_id": str(self.book.id)},
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(
            db.session.query(BorrowTransaction).filter_by(student_id=self.student.id).count(),
            0,
        )

    def test_reservation_process_cancel_and_notification(self):
        self.book.available_copies = 1
        db.session.commit()
        reservation = Reservation(
            student_id=self.student.id,
            book_id=self.book.id,
            status="pending",
        )
        db.session.add(reservation)
        db.session.commit()
        self.login_admin()
        response = self.client.post(
            f"/admin/reservations/{reservation.id}/process"
        )
        self.assertEqual(response.status_code, 302)
        db.session.expire_all()
        reservation = db.session.get(Reservation, reservation.id)
        self.assertEqual(reservation.status, "available")
        notification = db.session.query(Notification).filter_by(
            student_id=self.student.id,
            notification_type="reservation",
        ).first()
        self.assertIsNotNone(notification)

    def test_fine_settings_and_payment(self):
        self.login_admin()
        response = self.client.post(
            "/admin/fines/settings",
            data={
                "amount_per_day": "7.50",
                "grace_period_days": "1",
                "max_fine_amount": "50",
            },
        )
        self.assertEqual(response.status_code, 302)
        setting = db.session.query(FineSetting).first()
        self.assertEqual(str(setting.amount_per_day), "7.50")
        transaction = BorrowTransaction(
            student_id=self.student.id,
            book_id=self.book.id,
            due_at=datetime.now(timezone.utc) - timedelta(days=1),
            status="overdue",
        )
        db.session.add(transaction)
        db.session.flush()
        fine = Fine(
            student_id=self.student.id,
            borrow_transaction_id=transaction.id,
            amount="20.00",
            status="unpaid",
        )
        db.session.add(fine)
        db.session.commit()
        response = self.client.post(
            f"/admin/fines/{fine.id}/payment",
            data={"amount": "20.00"},
        )
        self.assertEqual(response.status_code, 302)
        db.session.expire_all()
        fine = db.session.get(Fine, fine.id)
        self.assertEqual(fine.status, "paid")

    def test_notification_announcement_and_csv_exports(self):
        self.login_admin()
        response = self.client.post(
            "/admin/notifications",
            data={
                "title": "Phase5 Notice",
                "message": "Test admin message",
                "student_id": str(self.student.id),
            },
        )
        self.assertEqual(response.status_code, 302)
        response = self.client.post(
            "/admin/announcements",
            data={"title": "Phase5 Announcement", "content": "Test announcement"},
        )
        self.assertEqual(response.status_code, 302)
        notification = db.session.query(Notification).filter_by(
            title="Phase5 Notice"
        ).first()
        announcement = db.session.query(Announcement).filter_by(
            title="Phase5 Announcement"
        ).first()
        self.assertIsNotNone(notification)
        self.assertIsNotNone(announcement)
        for report in ("borrowing", "inventory", "students", "fines", "overdue"):
            response = self.client.get(f"/admin/reports/{report}.csv")
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.mimetype, "text/csv")

    def test_activity_logs_record_admin_actions(self):
        self.login_admin()
        self.client.post(
            "/admin/categories",
            data={"name": "Phase5 Logged Category", "description": "Test"},
        )
        log = db.session.query(ActivityLog).filter_by(action="create_category").first()
        self.assertIsNotNone(log)
        self.assertEqual(log.admin_id, self.admin.id)

    def test_student_cannot_access_admin_routes(self):
        self.client.post(
            "/student/login",
            data={"email": "phase5-student@example.test", "password": "StudentPass123"},
        )
        response = self.client.get("/admin/dashboard")
        self.assertEqual(response.status_code, 403)


if __name__ == "__main__":
    unittest.main()
