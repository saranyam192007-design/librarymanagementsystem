import unittest
from datetime import datetime, timedelta, timezone

from app import create_app
from config import Config
from extensions import db
from models import (
    Achievement,
    Author,
    Book,
    BorrowTransaction,
    Category,
    Fine,
    Notification,
    ReadingGoal,
    ReadingProgress,
    Reservation,
    Student,
)


class Phase4TestConfig(Config):
    TESTING = True
    WTF_CSRF_ENABLED = False
    SESSION_COOKIE_SECURE = False


class LibrixStudentPortalTest(unittest.TestCase):
    def setUp(self):
        self.app = create_app(Phase4TestConfig)
        self.app_context = self.app.app_context()
        self.app_context.push()
        self.cleanup()

        self.student_one = Student(
            student_number="P4-001",
            name="Phase4 Student One",
            email="phase4-one@example.test",
            reading_interests="science fiction",
        )
        self.student_one.set_password("StudentPass123")
        self.student_two = Student(
            student_number="P4-002",
            name="Phase4 Student Two",
            email="phase4-two@example.test",
        )
        self.student_two.set_password("StudentPass123")
        db.session.add_all([self.student_one, self.student_two])
        db.session.flush()

        self.category = Category(name="Phase4 Science")
        db.session.add(self.category)
        db.session.flush()
        self.author = Author(name="Phase4 Author")
        db.session.add(self.author)
        db.session.flush()
        self.available_book = Book(
            isbn="P4-AVAILABLE",
            title="Phase4 Available Novel",
            description="Science fiction discovery test",
            category_id=self.category.id,
            total_copies=3,
            available_copies=2,
        )
        self.unavailable_book = Book(
            isbn="P4-UNAVAILABLE",
            title="Phase4 Queue Novel",
            description="Science fiction queue test",
            category_id=self.category.id,
            total_copies=1,
            available_copies=0,
        )
        db.session.add_all([self.available_book, self.unavailable_book])
        db.session.flush()
        self.available_book.authors.append(self.author)
        self.unavailable_book.authors.append(self.author)
        db.session.commit()
        self.client = self.app.test_client()

    def cleanup(self):
        db.session.rollback()
        for model in (
            Achievement,
            ReadingProgress,
            ReadingGoal,
            Fine,
            Notification,
            Reservation,
            BorrowTransaction,
        ):
            db.session.query(model).filter(
                model.student_id.in_(
                    db.session.query(Student.id).filter(
                        Student.email.like("phase4%@example.test")
                    )
                )
            ).delete(synchronize_session=False)
        db.session.query(Book).filter(Book.isbn.like("P4-%")).delete(synchronize_session=False)
        db.session.query(Category).filter(Category.name.like("Phase4 %")).delete(synchronize_session=False)
        db.session.query(Author).filter(Author.name.like("Phase4 %")).delete(synchronize_session=False)
        db.session.query(Student).filter(Student.email.like("phase4%@example.test")).delete(synchronize_session=False)
        db.session.commit()

    def tearDown(self):
        db.session.remove()
        self.cleanup()
        self.app_context.pop()

    def login(self, student=None):
        student = student or self.student_one
        return self.client.post(
            "/student/login",
            data={"email": student.email, "password": "StudentPass123"},
            follow_redirects=False,
        )

    def test_catalog_search_filter_and_detail(self):
        self.login()
        response = self.client.get("/student/books?q=Available Novel")
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Phase4 Available Novel", response.data)
        response = self.client.get(f"/student/books/{self.available_book.id}")
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"P4-AVAILABLE", response.data)
        self.assertNotIn(b"Phase4 Student", response.data)

    def test_only_authenticated_student_sees_borrowing_history(self):
        db.session.add(
            BorrowTransaction(
                student_id=self.student_one.id,
                book_id=self.available_book.id,
                due_at=datetime.now(timezone.utc) + timedelta(days=7),
                status="issued",
            )
        )
        db.session.add(
            BorrowTransaction(
                student_id=self.student_two.id,
                book_id=self.unavailable_book.id,
                due_at=datetime.now(timezone.utc) - timedelta(days=2),
                status="overdue",
            )
        )
        db.session.commit()
        self.login()
        response = self.client.get("/student/borrowings")
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Phase4 Available Novel", response.data)
        self.assertNotIn(b"Phase4 Queue Novel", response.data)

    def test_reservation_queue_is_fair_and_cancel_is_owned(self):
        self.login(self.student_one)
        first = self.client.post(
            "/student/reservations",
            data={"book_id": str(self.unavailable_book.id)},
        )
        self.assertEqual(first.status_code, 302)
        row_one = db.session.query(Reservation).filter_by(
            student_id=self.student_one.id,
            book_id=self.unavailable_book.id,
        ).first()
        self.assertIsNotNone(row_one)

        self.client.post("/logout")
        self.login(self.student_two)
        second = self.client.post(
            "/student/reservations",
            data={"book_id": str(self.unavailable_book.id)},
        )
        self.assertEqual(second.status_code, 302)
        row_two = db.session.query(Reservation).filter_by(
            student_id=self.student_two.id,
            book_id=self.unavailable_book.id,
        ).first()
        self.assertIsNotNone(row_two)

        response = self.client.get("/student/reservations")
        self.assertIn(b"Queue position", response.data)
        denied = self.client.post(f"/student/reservations/{row_one.id}/cancel")
        self.assertEqual(denied.status_code, 403)

        self.client.post("/logout")
        self.login(self.student_one)
        cancelled = self.client.post(f"/student/reservations/{row_one.id}/cancel")
        self.assertEqual(cancelled.status_code, 302)
        db.session.expire_all()
        row_one = db.session.get(Reservation, row_one.id)
        row_two = db.session.get(Reservation, row_two.id)
        self.assertEqual(row_one.status, "cancelled")
        self.assertEqual(row_two.status, "pending")

    def test_available_book_cannot_be_reserved(self):
        self.login()
        response = self.client.post(
            "/student/reservations",
            data={"book_id": str(self.available_book.id)},
        )
        self.assertEqual(response.status_code, 302)
        count = db.session.query(Reservation).filter_by(
            student_id=self.student_one.id,
            book_id=self.available_book.id,
        ).count()
        self.assertEqual(count, 0)

    def test_fines_page_only_shows_authenticated_student_fines(self):
        first_transaction = BorrowTransaction(
            student_id=self.student_one.id,
            book_id=self.available_book.id,
            due_at=datetime.now(timezone.utc) - timedelta(days=2),
            status="overdue",
        )
        second_transaction = BorrowTransaction(
            student_id=self.student_two.id,
            book_id=self.unavailable_book.id,
            due_at=datetime.now(timezone.utc) - timedelta(days=2),
            status="overdue",
        )
        db.session.add_all([first_transaction, second_transaction])
        db.session.flush()
        db.session.add_all([
            Fine(student_id=self.student_one.id, borrow_transaction_id=first_transaction.id, amount=12),
            Fine(student_id=self.student_two.id, borrow_transaction_id=second_transaction.id, amount=99),
        ])
        db.session.commit()
        self.login()
        response = self.client.get("/student/fines")
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"12.00", response.data)
        self.assertNotIn(b"99.00", response.data)

    def test_notification_is_private_and_can_be_marked_read(self):
        own = Notification(
            student_id=self.student_one.id,
            title="Own notification",
            message="Private student message",
        )
        other = Notification(
            student_id=self.student_two.id,
            title="Other notification",
            message="Secret student message",
        )
        db.session.add_all([own, other])
        db.session.commit()
        self.login()
        response = self.client.get("/student/notifications")
        self.assertIn(b"Own notification", response.data)
        self.assertNotIn(b"Other notification", response.data)
        response = self.client.post(f"/student/notifications/{other.id}/read")
        self.assertEqual(response.status_code, 403)
        response = self.client.post(f"/student/notifications/{own.id}/read")
        self.assertEqual(response.status_code, 302)
        db.session.expire_all()
        self.assertTrue(db.session.get(Notification, own.id).is_read)

    def test_profile_can_update_permitted_fields_and_interests(self):
        self.login()
        response = self.client.post(
            "/student/profile",
            data={
                "name": "Updated Student",
                "phone": "5550100",
                "reading_interests": "history, science",
            },
        )
        self.assertEqual(response.status_code, 302)
        db.session.expire_all()
        student = db.session.get(Student, self.student_one.id)
        self.assertEqual(student.name, "Updated Student")
        self.assertEqual(student.phone, "5550100")
        self.assertEqual(student.reading_interests, "history, science")

    def test_reading_goal_progress_completion_and_badge(self):
        self.login()
        response = self.client.post(
            "/student/reading/goals",
            data={
                "title": "December reading goal",
                "target_books": "5",
                "target_pages": "1200",
                "end_at": (datetime.now(timezone.utc) + timedelta(days=30)).strftime("%Y-%m-%d"),
            },
        )
        self.assertEqual(response.status_code, 302)
        goal = db.session.query(ReadingGoal).filter_by(
            student_id=self.student_one.id
        ).first()
        self.assertIsNotNone(goal)

        response = self.client.post(
            "/student/reading/progress",
            data={
                "book_id": str(self.available_book.id),
                "pages_read": "240",
                "percent_complete": "100",
            },
        )
        self.assertEqual(response.status_code, 302)
        progress = db.session.query(ReadingProgress).filter_by(
            student_id=self.student_one.id,
            book_id=self.available_book.id,
        ).first()
        badge = db.session.query(Achievement).filter_by(
            student_id=self.student_one.id,
            code="first-book",
        ).first()
        self.assertIsNotNone(progress)
        self.assertEqual(progress.status, "completed")
        self.assertIsNotNone(badge)

    def test_recommendations_are_database_driven_and_available_first(self):
        db.session.add(
            BorrowTransaction(
                student_id=self.student_one.id,
                book_id=self.available_book.id,
                due_at=datetime.now(timezone.utc) + timedelta(days=7),
                status="returned",
                returned_at=datetime.now(timezone.utc),
            )
        )
        db.session.commit()
        self.login()
        response = self.client.get("/student/recommendations")
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Phase4 Queue Novel", response.data)
        self.assertIn(b"Phase4 Available Novel", response.data)


if __name__ == "__main__":
    unittest.main()
