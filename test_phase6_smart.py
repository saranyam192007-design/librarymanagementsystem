import unittest
from datetime import datetime, timedelta, timezone

from app import create_app
from config import Config
from extensions import db
from models import (
    Achievement,
    Admin,
    Author,
    Book,
    BorrowTransaction,
    Category,
    Notification,
    ReadingGoal,
    ReadingProgress,
    Reservation,
    Student,
)


class Phase6TestConfig(Config):
    TESTING = True
    WTF_CSRF_ENABLED = False
    SESSION_COOKIE_SECURE = False


class LibrixSmartFeaturesTest(unittest.TestCase):
    def setUp(self):
        self.app = create_app(Phase6TestConfig)
        self.app_context = self.app.app_context()
        self.app_context.push()
        self.cleanup()

        self.admin = Admin(name="Phase6 Admin", email="phase6-admin@example.test")
        self.admin.set_password("AdminPass123")
        self.student = Student(
            student_number="P6-001",
            name="Phase6 Student",
            email="phase6-student@example.test",
            reading_interests="science fiction",
        )
        self.student.set_password("StudentPass123")
        self.student_two = Student(
            student_number="P6-002",
            name="Phase6 Student Two",
            email="phase6-two@example.test",
        )
        self.student_two.set_password("StudentPass123")
        db.session.add_all([self.admin, self.student, self.student_two])
        db.session.flush()

        self.science = Category(name="Phase6 Science")
        self.history = Category(name="Phase6 History")
        self.author = Author(name="Phase6 Author")
        db.session.add_all([self.science, self.history, self.author])
        db.session.flush()
        self.science_book = Book(
            isbn="P6-SCIENCE",
            title="Phase6 Science Fiction",
            description="Science fiction adventure",
            category_id=self.science.id,
            total_copies=2,
            available_copies=1,
        )
        self.history_book = Book(
            isbn="P6-HISTORY",
            title="Phase6 Ancient History",
            description="World history",
            category_id=self.history.id,
            total_copies=1,
            available_copies=0,
        )
        db.session.add_all([self.science_book, self.history_book])
        db.session.flush()
        self.science_book.authors.append(self.author)
        db.session.commit()
        self.client = self.app.test_client()

    def cleanup(self):
        db.session.rollback()
        student_ids = [
            row.id
            for row in db.session.query(Student.id).filter(
                Student.email.like("phase6%@example.test")
                | Student.email.like("phase6-%@example.test")
            ).all()
        ]
        if student_ids:
            db.session.query(Achievement).filter(Achievement.student_id.in_(student_ids)).delete(synchronize_session=False)
            db.session.query(ReadingProgress).filter(ReadingProgress.student_id.in_(student_ids)).delete(synchronize_session=False)
            db.session.query(ReadingGoal).filter(ReadingGoal.student_id.in_(student_ids)).delete(synchronize_session=False)
            db.session.query(Notification).filter(Notification.student_id.in_(student_ids)).delete(synchronize_session=False)
            db.session.query(Reservation).filter(Reservation.student_id.in_(student_ids)).delete(synchronize_session=False)
            db.session.query(BorrowTransaction).filter(BorrowTransaction.student_id.in_(student_ids)).delete(synchronize_session=False)
        db.session.query(Admin).filter(Admin.email.like("phase6%@example.test")).delete(synchronize_session=False)
        db.session.query(Book).filter(Book.isbn.like("P6-%")).delete(synchronize_session=False)
        db.session.query(Category).filter(Category.name.like("Phase6%")).delete(synchronize_session=False)
        db.session.query(Author).filter(Author.name.like("Phase6%")).delete(synchronize_session=False)
        db.session.query(Student).filter(
            Student.email.like("phase6%@example.test")
            | Student.email.like("phase6-%@example.test")
        ).delete(synchronize_session=False)
        db.session.commit()

    def tearDown(self):
        db.session.remove()
        self.app_context.pop()

    def login_student(self, student=None):
        student = student or self.student
        return self.client.post(
            "/student/login",
            data={"email": student.email, "password": "StudentPass123"},
            follow_redirects=False,
        )

    def login_admin(self):
        return self.client.post(
            "/admin/login",
            data={"email": "phase6-admin@example.test", "password": "AdminPass123"},
            follow_redirects=False,
        )

    def test_weighted_recommendations_use_interests_history_and_popularity(self):
        db.session.add(
            BorrowTransaction(
                student_id=self.student.id,
                book_id=self.history_book.id,
                due_at=datetime.now(timezone.utc) + timedelta(days=7),
                status="returned",
                returned_at=datetime.now(timezone.utc),
            )
        )
        db.session.add(
            BorrowTransaction(
                student_id=self.student_two.id,
                book_id=self.science_book.id,
                due_at=datetime.now(timezone.utc) + timedelta(days=7),
                status="returned",
                returned_at=datetime.now(timezone.utc),
            )
        )
        db.session.commit()
        self.login_student()
        response = self.client.get("/student/recommendations")
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Phase6 Science Fiction", response.data)
        self.assertIn(b"Phase6 Ancient History", response.data)

    def test_personal_reading_insights_use_real_progress_and_categories(self):
        db.session.add_all([
            ReadingProgress(
                student_id=self.student.id,
                book_id=self.science_book.id,
                pages_read=300,
                percent_complete=100,
                status="completed",
            ),
            ReadingGoal(
                student_id=self.student.id,
                title="Phase6 Goal",
                target_books=1,
                target_pages=250,
                end_at=datetime.now(timezone.utc) + timedelta(days=30),
                status="active",
            ),
            BorrowTransaction(
                student_id=self.student.id,
                book_id=self.science_book.id,
                due_at=datetime.now(timezone.utc) + timedelta(days=7),
                status="returned",
                returned_at=datetime.now(timezone.utc),
            ),
        ])
        db.session.commit()
        self.login_student()
        response = self.client.get("/student/insights")
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"300", response.data)
        self.assertIn(b"Phase6 Science", response.data)
        self.assertIn(b"Phase6 Goal", response.data)

    def test_progress_unlocks_achievement_milestones(self):
        self.login_student()
        for index in range(5):
            book = Book(
                isbn=f"P6-MILESTONE-{index}",
                title=f"Phase6 Milestone {index}",
                category_id=self.science.id,
                total_copies=1,
                available_copies=1,
            )
            db.session.add(book)
            db.session.flush()
            db.session.add(
                ReadingProgress(
                    student_id=self.student.id,
                    book_id=book.id,
                    pages_read=200,
                    percent_complete=100,
                    status="completed",
                )
            )
        db.session.commit()
        achievement = db.session.query(Achievement).filter_by(
            student_id=self.student.id,
            code="five-books",
        ).first()
        self.assertIsNone(achievement)
        self.client.post(
            "/student/reading/progress",
            data={
                "book_id": str(self.science_book.id),
                "pages_read": "220",
                "percent_complete": "100",
            },
        )
        achievement = db.session.query(Achievement).filter_by(
            student_id=self.student.id,
            code="first-book",
        ).first()
        self.assertIsNotNone(achievement)
        five_book_achievement = db.session.query(Achievement).filter_by(
            student_id=self.student.id,
            code="five-books",
        ).first()
        self.assertIsNotNone(five_book_achievement)

    def test_due_date_notifications_are_repeat_safe_and_private(self):
        transaction = BorrowTransaction(
            student_id=self.student.id,
            book_id=self.science_book.id,
            due_at=datetime.now(timezone.utc) - timedelta(days=1),
            status="issued",
        )
        db.session.add(transaction)
        db.session.commit()
        self.login_student()
        self.client.get("/student/dashboard")
        self.client.get("/student/notifications")
        notifications = db.session.query(Notification).filter_by(
            student_id=self.student.id,
            notification_type="overdue",
        ).count()
        self.assertEqual(notifications, 1)

    def test_queue_positions_and_cancellation_reassign_available_reservation(self):
        self.login_student()
        first = self.client.post(
            "/student/reservations",
            data={"book_id": str(self.history_book.id)},
        )
        self.assertEqual(first.status_code, 302)
        first_reservation = db.session.query(Reservation).filter_by(
            student_id=self.student.id,
            book_id=self.history_book.id,
        ).first()
        self.client.post("/logout")
        self.login_student(self.student_two)
        self.client.post(
            "/student/reservations",
            data={"book_id": str(self.history_book.id)},
        )
        second_reservation = db.session.query(Reservation).filter_by(
            student_id=self.student_two.id,
            book_id=self.history_book.id,
        ).first()
        response = self.client.get("/student/reservations")
        self.assertIn(b"Queue position", response.data)
        self.history_book.available_copies = 1
        db.session.commit()
        self.client.post("/logout")
        self.login_student()
        self.client.post(
            f"/student/reservations/{first_reservation.id}/cancel"
        )
        db.session.expire_all()
        second_reservation = db.session.get(Reservation, second_reservation.id)
        self.assertEqual(second_reservation.status, "available")

    def test_admin_popularity_insights_use_real_borrow_transactions(self):
        db.session.add(
            BorrowTransaction(
                student_id=self.student.id,
                book_id=self.science_book.id,
                due_at=datetime.now(timezone.utc) + timedelta(days=7),
                status="returned",
                returned_at=datetime.now(timezone.utc),
            )
        )
        db.session.commit()
        self.login_admin()
        response = self.client.get("/admin/dashboard")
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Most borrowed books", response.data)
        self.assertIn(b"Phase6 Science Fiction", response.data)
        self.assertIn(b"Popular categories", response.data)


if __name__ == "__main__":
    unittest.main()
