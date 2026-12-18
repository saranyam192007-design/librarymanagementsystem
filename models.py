from datetime import datetime, timezone

from sqlalchemy import CheckConstraint, Index, UniqueConstraint
from flask_login import UserMixin
from werkzeug.security import check_password_hash, generate_password_hash

from extensions import db


def utcnow():
    return datetime.now(timezone.utc)


class TimestampMixin:
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at = db.Column(
        db.DateTime(timezone=True),
        nullable=False,
        default=utcnow,
        onupdate=utcnow,
    )


class Admin(TimestampMixin, UserMixin, db.Model):
    __tablename__ = "admins"

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(120), nullable=False)
    email = db.Column(db.String(180), nullable=False, unique=True)
    password_hash = db.Column(db.String(255), nullable=False)
    is_active = db.Column(db.Boolean, nullable=False, default=True)
    last_login_at = db.Column(db.DateTime(timezone=True), nullable=True)

    def set_password(self, password):
        self.password_hash = generate_password_hash(password)

    def check_password(self, password):
        return check_password_hash(self.password_hash, password)

    def get_id(self):
        return f"admin:{self.id}"

    activity_logs = db.relationship(
        "ActivityLog", back_populates="admin", cascade="all", passive_deletes=True
    )


class Student(TimestampMixin, UserMixin, db.Model):
    __tablename__ = "students"
    __table_args__ = (
        UniqueConstraint("student_number", name="uq_students_student_number"),
        UniqueConstraint("email", name="uq_students_email"),
        CheckConstraint("borrowing_limit >= 0", name="ck_students_borrowing_limit"),
        Index("ix_students_active_email", "is_active", "email"),
    )

    id = db.Column(db.Integer, primary_key=True)
    student_number = db.Column(db.String(50), nullable=False)
    name = db.Column(db.String(120), nullable=False)
    email = db.Column(db.String(180), nullable=False)
    phone = db.Column(db.String(30), nullable=True)
    password_hash = db.Column(db.String(255), nullable=False)
    is_active = db.Column(db.Boolean, nullable=False, default=True)
    borrowing_limit = db.Column(db.Integer, nullable=False, default=5)
    reading_interests = db.Column(db.String(500), nullable=True)
    last_login_at = db.Column(db.DateTime(timezone=True), nullable=True)

    def set_password(self, password):
        self.password_hash = generate_password_hash(password)

    def check_password(self, password):
        return check_password_hash(self.password_hash, password)

    def get_id(self):
        return f"student:{self.id}"

    borrow_transactions = db.relationship(
        "BorrowTransaction",
        back_populates="student",
        cascade="all",
        passive_deletes=True,
    )
    reservations = db.relationship(
        "Reservation", back_populates="student", cascade="all", passive_deletes=True
    )
    fines = db.relationship(
        "Fine", back_populates="student", cascade="all", passive_deletes=True
    )
    notifications = db.relationship(
        "Notification",
        back_populates="student",
        cascade="all",
        passive_deletes=True,
    )
    reading_goals = db.relationship(
        "ReadingGoal", back_populates="student", cascade="all", passive_deletes=True
    )
    reading_progress = db.relationship(
        "ReadingProgress",
        back_populates="student",
        cascade="all",
        passive_deletes=True,
    )
    achievements = db.relationship(
        "Achievement", back_populates="student", cascade="all", passive_deletes=True
    )


class Category(TimestampMixin, db.Model):
    __tablename__ = "categories"

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), nullable=False, unique=True)
    description = db.Column(db.String(500), nullable=True)

    books = db.relationship("Book", back_populates="category")


class Author(TimestampMixin, db.Model):
    __tablename__ = "authors"

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(180), nullable=False)
    bio = db.Column(db.Text, nullable=True)

    books = db.relationship(
        "Book", secondary="book_authors", back_populates="authors"
    )

    __table_args__ = (Index("ix_authors_name", "name"),)


book_authors = db.Table(
    "book_authors",
    db.Column(
        "book_id",
        db.Integer,
        db.ForeignKey("books.id", ondelete="CASCADE"),
        primary_key=True,
    ),
    db.Column(
        "author_id",
        db.Integer,
        db.ForeignKey("authors.id", ondelete="CASCADE"),
        primary_key=True,
    ),
)


class Book(TimestampMixin, db.Model):
    __tablename__ = "books"
    __table_args__ = (
        UniqueConstraint("isbn", name="uq_books_isbn"),
        CheckConstraint("total_copies >= 0", name="ck_books_total_copies"),
        CheckConstraint("available_copies >= 0", name="ck_books_available_copies"),
        CheckConstraint(
            "available_copies <= total_copies", name="ck_books_copy_inventory"
        ),
        Index("ix_books_title", "title"),
        Index("ix_books_availability", "available_copies"),
    )

    id = db.Column(db.Integer, primary_key=True)
    isbn = db.Column(db.String(20), nullable=False)
    title = db.Column(db.String(255), nullable=False)
    description = db.Column(db.Text, nullable=True)
    cover_image = db.Column(db.String(255), nullable=True)
    publisher = db.Column(db.String(180), nullable=True)
    publication_year = db.Column(db.Integer, nullable=True)
    total_copies = db.Column(db.Integer, nullable=False, default=1)
    available_copies = db.Column(db.Integer, nullable=False, default=1)
    category_id = db.Column(
        db.Integer,
        db.ForeignKey("categories.id", ondelete="RESTRICT"),
        nullable=False,
    )

    category = db.relationship("Category", back_populates="books")
    authors = db.relationship(
        "Author", secondary=book_authors, back_populates="books"
    )
    borrow_transactions = db.relationship(
        "BorrowTransaction",
        back_populates="book",
        cascade="all",
        passive_deletes=True,
    )
    reservations = db.relationship(
        "Reservation", back_populates="book", cascade="all", passive_deletes=True
    )
    reading_progress = db.relationship(
        "ReadingProgress",
        back_populates="book",
        cascade="all",
        passive_deletes=True,
    )


class BorrowTransaction(TimestampMixin, db.Model):
    __tablename__ = "borrow_transactions"
    __table_args__ = (
        CheckConstraint(
            "renewal_count >= 0", name="ck_borrow_transactions_renewal_count"
        ),
        Index("ix_borrow_status_due", "status", "due_at"),
        Index("ix_borrow_student_status", "student_id", "status"),
        Index("ix_borrow_book_status", "book_id", "status"),
    )

    id = db.Column(db.Integer, primary_key=True)
    student_id = db.Column(
        db.Integer,
        db.ForeignKey("students.id", ondelete="RESTRICT"),
        nullable=False,
    )
    book_id = db.Column(
        db.Integer,
        db.ForeignKey("books.id", ondelete="RESTRICT"),
        nullable=False,
    )
    issued_by_admin_id = db.Column(
        db.Integer,
        db.ForeignKey("admins.id", ondelete="RESTRICT"),
        nullable=True,
    )
    issued_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)
    due_at = db.Column(db.DateTime(timezone=True), nullable=False)
    returned_at = db.Column(db.DateTime(timezone=True), nullable=True)
    status = db.Column(db.String(20), nullable=False, default="issued")
    renewal_count = db.Column(db.Integer, nullable=False, default=0)

    student = db.relationship("Student", back_populates="borrow_transactions")
    book = db.relationship("Book", back_populates="borrow_transactions")
    issued_by = db.relationship("Admin")
    fines = db.relationship(
        "Fine",
        back_populates="borrow_transaction",
        cascade="all",
        passive_deletes=True,
    )


class Reservation(TimestampMixin, db.Model):
    __tablename__ = "reservations"
    __table_args__ = (
        UniqueConstraint(
            "student_id", "book_id", "status", name="uq_reservation_active"
        ),
        Index("ix_reservation_queue", "book_id", "status", "queued_at"),
        Index("ix_reservation_student_status", "student_id", "status"),
    )

    id = db.Column(db.Integer, primary_key=True)
    student_id = db.Column(
        db.Integer,
        db.ForeignKey("students.id", ondelete="CASCADE"),
        nullable=False,
    )
    book_id = db.Column(
        db.Integer,
        db.ForeignKey("books.id", ondelete="CASCADE"),
        nullable=False,
    )
    queued_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)
    expires_at = db.Column(db.DateTime(timezone=True), nullable=True)
    status = db.Column(db.String(20), nullable=False, default="pending")
    notified_at = db.Column(db.DateTime(timezone=True), nullable=True)

    student = db.relationship("Student", back_populates="reservations")
    book = db.relationship("Book", back_populates="reservations")


class Fine(TimestampMixin, db.Model):
    __tablename__ = "fines"
    __table_args__ = (
        UniqueConstraint(
            "borrow_transaction_id", name="uq_fines_borrow_transaction"
        ),
        CheckConstraint("amount >= 0", name="ck_fines_amount"),
        CheckConstraint("amount_paid >= 0", name="ck_fines_amount_paid"),
        Index("ix_fines_status", "status"),
        Index("ix_fines_student_status", "student_id", "status"),
    )

    id = db.Column(db.Integer, primary_key=True)
    student_id = db.Column(
        db.Integer,
        db.ForeignKey("students.id", ondelete="CASCADE"),
        nullable=False,
    )
    borrow_transaction_id = db.Column(
        db.Integer,
        db.ForeignKey("borrow_transactions.id", ondelete="CASCADE"),
        nullable=False,
    )
    amount = db.Column(db.Numeric(10, 2), nullable=False, default=0)
    amount_paid = db.Column(db.Numeric(10, 2), nullable=False, default=0)
    status = db.Column(db.String(20), nullable=False, default="unpaid")
    paid_at = db.Column(db.DateTime(timezone=True), nullable=True)
    notes = db.Column(db.String(500), nullable=True)

    student = db.relationship("Student", back_populates="fines")
    borrow_transaction = db.relationship(
        "BorrowTransaction", back_populates="fines"
    )


class Notification(TimestampMixin, db.Model):
    __tablename__ = "notifications"
    __table_args__ = (
        Index("ix_notifications_student_read", "student_id", "is_read"),
        Index("ix_notifications_type", "notification_type"),
    )

    id = db.Column(db.Integer, primary_key=True)
    student_id = db.Column(
        db.Integer,
        db.ForeignKey("students.id", ondelete="CASCADE"),
        nullable=False,
    )
    title = db.Column(db.String(180), nullable=False)
    message = db.Column(db.Text, nullable=False)
    notification_type = db.Column(db.String(30), nullable=False, default="general")
    is_read = db.Column(db.Boolean, nullable=False, default=False)
    read_at = db.Column(db.DateTime(timezone=True), nullable=True)

    student = db.relationship("Student", back_populates="notifications")


class Announcement(TimestampMixin, db.Model):
    __tablename__ = "announcements"

    id = db.Column(db.Integer, primary_key=True)
    admin_id = db.Column(
        db.Integer,
        db.ForeignKey("admins.id", ondelete="SET NULL"),
        nullable=True,
    )
    title = db.Column(db.String(180), nullable=False)
    content = db.Column(db.Text, nullable=False)
    published_at = db.Column(db.DateTime(timezone=True), nullable=True)
    expires_at = db.Column(db.DateTime(timezone=True), nullable=True)
    is_published = db.Column(db.Boolean, nullable=False, default=False)

    admin = db.relationship("Admin")


class ReadingGoal(TimestampMixin, db.Model):
    __tablename__ = "reading_goals"
    __table_args__ = (
        CheckConstraint("target_books >= 0", name="ck_reading_goals_target"),
        CheckConstraint("target_pages >= 0", name="ck_reading_goals_pages"),
        Index("ix_reading_goals_student", "student_id", "status"),
    )

    id = db.Column(db.Integer, primary_key=True)
    student_id = db.Column(
        db.Integer,
        db.ForeignKey("students.id", ondelete="CASCADE"),
        nullable=False,
    )
    title = db.Column(db.String(180), nullable=False)
    target_books = db.Column(db.Integer, nullable=False, default=0)
    target_pages = db.Column(db.Integer, nullable=False, default=0)
    start_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)
    end_at = db.Column(db.DateTime(timezone=True), nullable=False)
    status = db.Column(db.String(20), nullable=False, default="active")

    student = db.relationship("Student", back_populates="reading_goals")


class ReadingProgress(TimestampMixin, db.Model):
    __tablename__ = "reading_progress"
    __table_args__ = (
        UniqueConstraint("student_id", "book_id", name="uq_reading_progress"),
        CheckConstraint("pages_read >= 0", name="ck_reading_progress_pages"),
        CheckConstraint("percent_complete >= 0", name="ck_reading_progress_min"),
        CheckConstraint(
            "percent_complete <= 100", name="ck_reading_progress_max"
        ),
        Index("ix_reading_progress_status", "status"),
    )

    id = db.Column(db.Integer, primary_key=True)
    student_id = db.Column(
        db.Integer,
        db.ForeignKey("students.id", ondelete="CASCADE"),
        nullable=False,
    )
    book_id = db.Column(
        db.Integer,
        db.ForeignKey("books.id", ondelete="CASCADE"),
        nullable=False,
    )
    pages_read = db.Column(db.Integer, nullable=False, default=0)
    percent_complete = db.Column(db.Integer, nullable=False, default=0)
    status = db.Column(db.String(20), nullable=False, default="reading")
    started_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)
    completed_at = db.Column(db.DateTime(timezone=True), nullable=True)

    student = db.relationship("Student", back_populates="reading_progress")
    book = db.relationship("Book", back_populates="reading_progress")


class Achievement(TimestampMixin, db.Model):
    __tablename__ = "achievements"
    __table_args__ = (
        UniqueConstraint("student_id", "code", name="uq_achievement_student_code"),
        Index("ix_achievements_student", "student_id"),
    )

    id = db.Column(db.Integer, primary_key=True)
    student_id = db.Column(
        db.Integer,
        db.ForeignKey("students.id", ondelete="CASCADE"),
        nullable=False,
    )
    code = db.Column(db.String(60), nullable=False)
    name = db.Column(db.String(120), nullable=False)
    description = db.Column(db.String(500), nullable=True)
    earned_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)

    student = db.relationship("Student", back_populates="achievements")


class FineSetting(TimestampMixin, db.Model):
    __tablename__ = "fine_settings"

    id = db.Column(db.Integer, primary_key=True)
    amount_per_day = db.Column(db.Numeric(10, 2), nullable=False, default=0)
    grace_period_days = db.Column(db.Integer, nullable=False, default=0)
    max_fine_amount = db.Column(db.Numeric(10, 2), nullable=True)


class ActivityLog(TimestampMixin, db.Model):
    __tablename__ = "activity_logs"
    __table_args__ = (
        Index("ix_activity_logs_admin_created", "admin_id", "created_at"),
        Index("ix_activity_logs_action", "action"),
    )

    id = db.Column(db.Integer, primary_key=True)
    admin_id = db.Column(
        db.Integer,
        db.ForeignKey("admins.id", ondelete="SET NULL"),
        nullable=True,
    )
    action = db.Column(db.String(100), nullable=False)
    entity_type = db.Column(db.String(100), nullable=True)
    entity_id = db.Column(db.Integer, nullable=True)
    details = db.Column(db.Text, nullable=True)
    ip_address = db.Column(db.String(45), nullable=True)

    admin = db.relationship("Admin", back_populates="activity_logs")
