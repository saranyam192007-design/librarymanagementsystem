from datetime import datetime, timedelta, timezone

from flask import Blueprint, abort, flash, redirect, render_template, request, url_for
from flask_login import current_user
from sqlalchemy import or_
from sqlalchemy.sql import func

from extensions import db
from models import (
    Achievement,
    Announcement,
    Author,
    Book,
    BorrowTransaction,
    Category,
    Fine,
    Notification,
    ReadingGoal,
    ReadingProgress,
    Reservation,
)
from routes.security import student_required


student_bp = Blueprint("student", __name__, url_prefix="/student")


def now_utc():
    return datetime.now(timezone.utc)


def rows_for_current_student(model):
    return db.session.query(model).filter(model.student_id == current_user.id)


def notification(student_id, title, message, notification_type):
    db.session.add(
        Notification(
            student_id=student_id,
            title=title,
            message=message,
            notification_type=notification_type,
        )
    )


def queue_position(reservation):
    if reservation.status != "pending":
        return None
    queued_before = (
        db.session.query(Reservation)
        .filter(
            Reservation.book_id == reservation.book_id,
            Reservation.status == "pending",
            Reservation.queued_at < reservation.queued_at,
        )
        .count()
    )
    earlier_ties = (
        db.session.query(Reservation)
        .filter(
            Reservation.book_id == reservation.book_id,
            Reservation.status == "pending",
            Reservation.queued_at == reservation.queued_at,
            Reservation.id < reservation.id,
        )
        .count()
    )
    return queued_before + earlier_ties + 1


def refresh_smart_notifications(student_id):
    now = now_utc()
    active = (
        db.session.query(BorrowTransaction)
        .filter(
            BorrowTransaction.student_id == student_id,
            BorrowTransaction.status.in_(["issued", "overdue"]),
        )
        .all()
    )
    for transaction in active:
        due_at = transaction.due_at
        if due_at is None:
            continue
        due_at = due_at.replace(tzinfo=timezone.utc) if due_at.tzinfo is None else due_at
        if due_at < now:
            transaction.status = "overdue"
            title = f"Overdue: {transaction.book.title}"
            message = f"{transaction.book.title} was due on {due_at.strftime('%d %b %Y')}."
            notification_type = "overdue"
        elif due_at <= now + timedelta(days=7):
            title = f"Due soon: {transaction.book.title}"
            message = f"{transaction.book.title} is due on {due_at.strftime('%d %b %Y')}."
            notification_type = "due_reminder"
        else:
            continue
        exists = (
            db.session.query(Notification)
            .filter_by(student_id=student_id, title=title)
            .first()
        )
        if not exists:
            notification(student_id, title, message, notification_type)
    db.session.commit()


@student_bp.get("/dashboard")
@student_required
def dashboard():
    student_id = current_user.id
    now = now_utc()
    refresh_smart_notifications(student_id)
    borrowed = (
        db.session.query(BorrowTransaction)
        .filter_by(student_id=student_id)
        .order_by(BorrowTransaction.issued_at.desc())
        .all()
    )
    active_borrowed = [
        row for row in borrowed if row.status in {"issued", "overdue"}
    ]
    overdue = [
        row
        for row in active_borrowed
        if row.due_at
        and (
            row.due_at.replace(tzinfo=timezone.utc)
            if row.due_at.tzinfo is None
            else row.due_at
        )
        < now
    ]
    due_window_end = now + timedelta(days=7)
    for transaction in active_borrowed:
        due_at = transaction.due_at
        if not due_at:
            continue
        due_at = due_at.replace(tzinfo=timezone.utc) if due_at.tzinfo is None else due_at
        if due_at < now:
            title = f"Overdue: {transaction.book.title}"
            message = f"{transaction.book.title} was due on {due_at.strftime('%d %b %Y')}."
            notification_type = "overdue"
        elif due_at <= due_window_end:
            title = f"Due soon: {transaction.book.title}"
            message = f"{transaction.book.title} is due on {due_at.strftime('%d %b %Y')}."
            notification_type = "due_reminder"
        else:
            continue
        existing = (
            db.session.query(Notification)
            .filter_by(student_id=student_id, title=title)
            .first()
        )
        if not existing:
            notification(student_id, title, message, notification_type)
    db.session.commit()
    reservations = (
        db.session.query(Reservation)
        .filter_by(student_id=student_id)
        .order_by(Reservation.queued_at.desc())
        .all()
    )
    fines = db.session.query(Fine).filter_by(student_id=student_id).all()
    notifications = (
        db.session.query(Notification)
        .filter_by(student_id=student_id)
        .order_by(Notification.created_at.desc())
        .limit(10)
        .all()
    )
    goals = (
        db.session.query(ReadingGoal)
        .filter_by(student_id=student_id)
        .order_by(ReadingGoal.created_at.desc())
        .limit(3)
        .all()
    )
    progress = (
        db.session.query(ReadingProgress)
        .filter_by(student_id=student_id)
        .order_by(ReadingProgress.updated_at.desc())
        .limit(5)
        .all()
    )
    announcements = (
        db.session.query(Announcement)
        .filter(
            Announcement.is_published.is_(True),
            or_(Announcement.expires_at.is_(None), Announcement.expires_at > now_utc()),
        )
        .order_by(Announcement.published_at.desc())
        .limit(5)
        .all()
    )
    return render_template(
        "student/dashboard.html",
        student=current_user,
        borrowed=borrowed,
        active_borrowed=active_borrowed,
        overdue=overdue,
        reservations=reservations,
        fines=fines,
        notifications=notifications,
        goals=goals,
        progress=progress,
        announcements=announcements,
    )


@student_bp.get("/profile")
@student_required
def profile():
    return render_template("student/profile.html", student=current_user)


@student_bp.post("/password")
@student_required
def change_password():
    current_password = request.form.get("current_password", "")
    new_password = request.form.get("new_password", "")
    confirm_password = request.form.get("confirm_password", "")
    if not current_user.check_password(current_password):
        flash("Your current password is incorrect.", "danger")
        return redirect(url_for("student.profile"))
    if len(new_password) < 10:
        flash("New password must be at least 10 characters.", "danger")
        return redirect(url_for("student.profile"))
    if new_password != confirm_password:
        flash("New passwords do not match.", "danger")
        return redirect(url_for("student.profile"))
    current_user.set_password(new_password)
    db.session.commit()
    flash("Your password was changed.", "success")
    return redirect(url_for("student.profile"))


@student_bp.post("/profile")
@student_required
def update_profile():
    name = request.form.get("name", "").strip()
    phone = request.form.get("phone", "").strip()
    interests = request.form.get("reading_interests", "").strip()
    if not name:
        flash("Name cannot be empty.", "danger")
        return redirect(url_for("student.profile"))
    current_user.name = name[:120]
    current_user.phone = phone[:30] or None
    current_user.reading_interests = interests[:500] or None
    db.session.commit()
    flash("Profile updated.", "success")
    return redirect(url_for("student.profile"))


@student_bp.get("/books")
@student_required
def books():
    query_text = request.args.get("q", "").strip()
    category_id = request.args.get("category", "").strip()
    availability = request.args.get("availability", "all")
    query = db.session.query(Book)
    if query_text:
        like = f"%{query_text}%"
        query = query.outerjoin(Book.authors).filter(
            or_(
                Book.title.ilike(like),
                Book.isbn.ilike(like),
                func.lower(Book.description).like(func.lower(like)),
                Author.name.ilike(like),
            )
        )
    if category_id.isdigit():
        query = query.filter(Book.category_id == int(category_id))
    if availability == "available":
        query = query.filter(Book.available_copies > 0)
    elif availability == "unavailable":
        query = query.filter(Book.available_copies == 0)
    books = query.distinct().order_by(Book.title).all()
    categories = db.session.query(Category).order_by(Category.name).all()
    return render_template(
        "student/books.html",
        books=books,
        categories=categories,
        query_text=query_text,
        selected_category=category_id,
        availability=availability,
    )


@student_bp.get("/books/<int:book_id>")
@student_required
def book_detail(book_id):
    book = db.session.get(Book, book_id)
    if not book:
        abort(404)
    existing_reservation = (
        db.session.query(Reservation)
        .filter_by(student_id=current_user.id, book_id=book.id, status="pending")
        .first()
    )
    position = queue_position(existing_reservation) if existing_reservation else None
    return render_template(
        "student/book_detail.html",
        book=book,
        existing_reservation=existing_reservation,
        queue_position=position,
    )


@student_bp.get("/borrowings")
@student_required
def borrowings():
    transactions = (
        db.session.query(BorrowTransaction)
        .filter_by(student_id=current_user.id)
        .order_by(BorrowTransaction.issued_at.desc())
        .all()
    )
    now = now_utc()
    for transaction in transactions:
        if transaction.status in {"issued", "overdue"}:
            due_at = (
                transaction.due_at.replace(tzinfo=timezone.utc)
                if transaction.due_at.tzinfo is None
                else transaction.due_at
            )
            if due_at < now:
                transaction.status = "overdue"
    db.session.commit()
    active = [row for row in transactions if row.status in {"issued", "overdue"}]
    history = [row for row in transactions if row.status == "returned"]
    return render_template(
        "student/borrowings.html",
        active=active,
        history=history,
        transactions=transactions,
    )


@student_bp.get("/reservations")
@student_required
def reservations():
    rows = (
        db.session.query(Reservation)
        .filter_by(student_id=current_user.id)
        .order_by(Reservation.queued_at.desc())
        .all()
    )
    positions = {row.id: queue_position(row) for row in rows}
    return render_template(
        "student/reservations.html",
        reservations=rows,
        positions=positions,
    )


@student_bp.post("/reservations")
@student_required
def reserve_book():
    book_id = request.form.get("book_id", "")
    if not book_id.isdigit():
        abort(400)
    book = db.session.get(Book, int(book_id))
    if not book:
        abort(404)
    if book.available_copies > 0:
        flash("This book is currently available and does not need a reservation.", "warning")
        return redirect(url_for("student.book_detail", book_id=book.id))
    existing = (
        db.session.query(Reservation)
        .filter_by(student_id=current_user.id, book_id=book.id, status="pending")
        .first()
    )
    if existing:
        flash("You are already waiting in this book's reservation queue.", "info")
        return redirect(url_for("student.reservations"))
    reservation = Reservation(student_id=current_user.id, book_id=book.id, status="pending")
    db.session.add(reservation)
    db.session.flush()
    position = queue_position(reservation)
    db.session.commit()
    flash(f"Reservation added. Your queue position is {position}.", "success")
    return redirect(url_for("student.reservations"))


@student_bp.post("/reservations/<int:reservation_id>/cancel")
@student_required
def cancel_reservation(reservation_id):
    reservation = db.session.get(Reservation, reservation_id)
    if not reservation:
        abort(404)
    if reservation.student_id != current_user.id:
        abort(403)
    if reservation.status not in {"pending", "available"}:
        flash("This reservation can no longer be cancelled.", "warning")
        return redirect(url_for("student.reservations"))
    reservation.status = "cancelled"
    if reservation.book.available_copies > 0:
        next_reservation = (
            db.session.query(Reservation)
            .filter(
                Reservation.book_id == reservation.book_id,
                Reservation.status == "pending",
            )
            .order_by(Reservation.queued_at, Reservation.id)
            .first()
        )
        if next_reservation:
            next_reservation.status = "available"
            next_reservation.notified_at = now_utc()
            next_reservation.expires_at = now_utc() + timedelta(days=3)
            notification(
                next_reservation.student_id,
                "Reserved book available",
                f"{reservation.book.title} is now available for collection.",
                "reservation",
            )
    db.session.commit()
    flash("Reservation cancelled.", "success")
    return redirect(url_for("student.reservations"))


@student_bp.get("/fines")
@student_required
def fines():
    rows = (
        db.session.query(Fine)
        .filter_by(student_id=current_user.id)
        .order_by(Fine.created_at.desc())
        .all()
    )
    unpaid = [row for row in rows if row.status != "paid"]
    paid = [row for row in rows if row.status == "paid"]
    return render_template(
        "student/fines.html",
        fines=rows,
        unpaid=unpaid,
        paid=paid,
    )


@student_bp.get("/notifications")
@student_required
def notifications():
    refresh_smart_notifications(current_user.id)
    rows = (
        db.session.query(Notification)
        .filter_by(student_id=current_user.id)
        .order_by(Notification.created_at.desc())
        .all()
    )
    announcements = (
        db.session.query(Announcement)
        .filter(
            Announcement.is_published.is_(True),
            or_(Announcement.expires_at.is_(None), Announcement.expires_at > now_utc()),
        )
        .order_by(Announcement.published_at.desc())
        .all()
    )
    return render_template(
        "student/notifications.html",
        notifications=rows,
        announcements=announcements,
    )


@student_bp.post("/notifications/<int:notification_id>/read")
@student_required
def mark_notification_read(notification_id):
    row = db.session.get(Notification, notification_id)
    if not row:
        abort(404)
    if row.student_id != current_user.id:
        abort(403)
    row.is_read = True
    row.read_at = now_utc()
    db.session.commit()
    return redirect(url_for("student.notifications"))


@student_bp.get("/reading")
@student_required
def reading():
    goals = (
        db.session.query(ReadingGoal)
        .filter_by(student_id=current_user.id)
        .order_by(ReadingGoal.created_at.desc())
        .all()
    )
    progress = (
        db.session.query(ReadingProgress)
        .filter_by(student_id=current_user.id)
        .order_by(ReadingProgress.updated_at.desc())
        .all()
    )
    achievements = (
        db.session.query(Achievement)
        .filter_by(student_id=current_user.id)
        .order_by(Achievement.earned_at.desc())
        .all()
    )
    completed_count = sum(1 for row in progress if row.status == "completed")
    now = now_utc()
    for goal in goals:
        if goal.status == "active":
            completed_for_goal = sum(
                1
                for row in progress
                if row.status == "completed"
                and row.completed_at is not None
                and row.completed_at.replace(tzinfo=timezone.utc) >= goal.start_at.replace(tzinfo=timezone.utc)
            )
            pages_for_goal = sum(
                row.pages_read
                for row in progress
                if row.started_at.replace(tzinfo=timezone.utc) >= goal.start_at.replace(tzinfo=timezone.utc)
            )
            if (
                (goal.target_books == 0 or completed_for_goal >= goal.target_books)
                and (goal.target_pages == 0 or pages_for_goal >= goal.target_pages)
            ):
                goal.status = "completed"
                exists = (
                    db.session.query(Achievement)
                    .filter_by(student_id=current_user.id, code=f"goal-{goal.id}")
                    .first()
                )
                if not exists:
                    db.session.add(
                        Achievement(
                            student_id=current_user.id,
                            code=f"goal-{goal.id}",
                            name="Goal Achiever",
                            description=f"Completed reading goal: {goal.title}",
                        )
                    )
            elif goal.end_at.replace(tzinfo=timezone.utc) < now:
                goal.status = "expired"
    db.session.commit()
    books = db.session.query(Book).order_by(Book.title).all()
    return render_template(
        "student/reading.html",
        goals=goals,
        progress=progress,
        achievements=achievements,
        completed_count=completed_count,
        books=books,
    )


@student_bp.post("/reading/goals")
@student_required
def create_reading_goal():
    title = request.form.get("title", "").strip()
    target_books = request.form.get("target_books", "0").strip()
    target_pages = request.form.get("target_pages", "0").strip()
    end_at_text = request.form.get("end_at", "").strip()
    if not title or not end_at_text:
        flash("Goal title and end date are required.", "danger")
        return redirect(url_for("student.reading"))
    try:
        target_books_int = max(0, int(target_books))
        target_pages_int = max(0, int(target_pages))
        end_at = datetime.strptime(end_at_text, "%Y-%m-%d").replace(tzinfo=timezone.utc)
    except (ValueError, TypeError):
        flash("Enter valid goal targets and an end date.", "danger")
        return redirect(url_for("student.reading"))
    if target_books_int == 0 and target_pages_int == 0:
        flash("Set at least one target.", "danger")
        return redirect(url_for("student.reading"))
    if end_at <= now_utc():
        flash("The goal end date must be in the future.", "danger")
        return redirect(url_for("student.reading"))
    db.session.add(
        ReadingGoal(
            student_id=current_user.id,
            title=title[:180],
            target_books=target_books_int,
            target_pages=target_pages_int,
            end_at=end_at,
            status="active",
        )
    )
    db.session.commit()
    flash("Reading goal created.", "success")
    return redirect(url_for("student.reading"))


@student_bp.post("/reading/progress")
@student_required
def update_reading_progress():
    book_id = request.form.get("book_id", "")
    pages_read_text = request.form.get("pages_read", "0")
    percent_text = request.form.get("percent_complete", "0")
    if not book_id.isdigit():
        abort(400)
    book = db.session.get(Book, int(book_id))
    if not book:
        abort(404)
    try:
        pages_read = max(0, int(pages_read_text))
        percent_complete = max(0, min(100, int(percent_text)))
    except (ValueError, TypeError):
        flash("Enter valid reading progress.", "danger")
        return redirect(url_for("student.reading"))
    row = (
        db.session.query(ReadingProgress)
        .filter_by(student_id=current_user.id, book_id=book.id)
        .first()
    )
    if not row:
        row = ReadingProgress(
            student_id=current_user.id,
            book_id=book.id,
            pages_read=pages_read,
            percent_complete=percent_complete,
            status="completed" if percent_complete == 100 else "reading",
            completed_at=now_utc() if percent_complete == 100 else None,
        )
        db.session.add(row)
    else:
        row.pages_read = pages_read
        row.percent_complete = percent_complete
        row.status = "completed" if percent_complete == 100 else "reading"
        row.completed_at = now_utc() if percent_complete == 100 else None
    db.session.flush()
    completed_count = (
        db.session.query(ReadingProgress)
        .filter_by(student_id=current_user.id, status="completed")
        .count()
    )
    achievement_codes = []
    if completed_count >= 1:
        achievement_codes.append(("first-book", "First Chapter", "Completed your first book."))
    if completed_count >= 5:
        achievement_codes.append(("five-books", "Page Turner", "Completed five books."))
    if completed_count >= 10:
        achievement_codes.append(("ten-books", "Library Explorer", "Completed ten books."))
    for code, name, description in achievement_codes:
        exists = (
            db.session.query(Achievement)
            .filter_by(student_id=current_user.id, code=code)
            .first()
        )
        if not exists:
            db.session.add(
                Achievement(
                    student_id=current_user.id,
                    code=code,
                    name=name,
                    description=description,
                )
            )
    db.session.commit()
    flash("Reading progress saved.", "success")
    return redirect(url_for("student.reading"))


@student_bp.get("/recommendations")
@student_required
def recommendations():
    interest_text = (current_user.reading_interests or "").lower()
    interest_words = {word.strip() for word in interest_text.replace(",", " ").split() if len(word.strip()) > 2}

    borrowed_category_rows = (
        db.session.query(Book.category_id, func.count(BorrowTransaction.id).label("borrow_count"))
        .join(BorrowTransaction, BorrowTransaction.book_id == Book.id)
        .filter(BorrowTransaction.student_id == current_user.id)
        .group_by(Book.category_id)
        .all()
    )
    borrowed_category_weights = {
        row.category_id: int(row.borrow_count) for row in borrowed_category_rows
    }
    completed_ids = {
        row.book_id
        for row in db.session.query(ReadingProgress.book_id)
        .filter_by(student_id=current_user.id, status="completed")
        .all()
    }
    borrowed_ids = {
        row.book_id
        for row in db.session.query(BorrowTransaction.book_id)
        .filter_by(student_id=current_user.id)
        .distinct()
        .all()
    }
    popular = (
        db.session.query(
            Book,
            func.count(BorrowTransaction.id).label("borrow_count"),
        )
        .outerjoin(BorrowTransaction, BorrowTransaction.book_id == Book.id)
        .group_by(Book.id)
        .order_by(func.count(BorrowTransaction.id).desc())
        .all()
    )

    scored = []
    already_read_ids = {
        row.book_id
        for row in db.session.query(ReadingProgress.book_id)
        .filter_by(student_id=current_user.id)
        .all()
    }
    for book, borrow_count in popular:
        if book.id in completed_ids:
            continue
        popularity_score = int(borrow_count or 0)
        score = popularity_score
        category_weight = borrowed_category_weights.get(book.category_id, 0)
        score += category_weight * 4
        haystack = f"{book.title} {book.description or ''} {book.category.name}".lower()
        score += sum(3 for word in interest_words if word in haystack)
        if book.available_copies > 0:
            score += 2
        if book.id in borrowed_ids:
            score += 1
        if score > 0:
            scored.append((score, book, popularity_score))
    scored.sort(key=lambda item: (-item[0], item[1].title.lower()))
    return render_template(
        "student/recommendations.html",
        recommendations=scored[:12],
        interests=current_user.reading_interests,
    )


@student_bp.get("/insights")
@student_required
def insights():
    progress_rows = (
        db.session.query(ReadingProgress)
        .filter_by(student_id=current_user.id)
        .all()
    )
    completed = [row for row in progress_rows if row.status == "completed"]
    total_pages = sum(row.pages_read for row in progress_rows)
    category_counts = (
        db.session.query(Category.name, func.count(BorrowTransaction.id).label("borrow_count"))
        .join(Book, Book.category_id == Category.id)
        .join(BorrowTransaction, BorrowTransaction.book_id == Book.id)
        .filter(BorrowTransaction.student_id == current_user.id)
        .group_by(Category.id, Category.name)
        .order_by(func.count(BorrowTransaction.id).desc())
        .all()
    )
    most_borrowed_category = category_counts[0].name if category_counts else "Not enough data"
    active_goals = (
        db.session.query(ReadingGoal)
        .filter_by(student_id=current_user.id, status="active")
        .all()
    )
    goal_progress = []
    for goal in active_goals:
        completed_books = sum(
            1
            for row in completed
            if row.completed_at
            and row.completed_at.replace(tzinfo=timezone.utc) >= goal.start_at.replace(tzinfo=timezone.utc)
        )
        goal_pages = sum(
            row.pages_read
            for row in progress_rows
            if row.started_at.replace(tzinfo=timezone.utc) >= goal.start_at.replace(tzinfo=timezone.utc)
        )
        book_percent = 100 if goal.target_books and completed_books >= goal.target_books else (
            int(completed_books * 100 / goal.target_books) if goal.target_books else 100
        )
        page_percent = 100 if goal.target_pages and goal_pages >= goal.target_pages else (
            int(goal_pages * 100 / goal.target_pages) if goal.target_pages else 100
        )
        goal_progress.append({
            "goal": goal,
            "completed_books": completed_books,
            "goal_pages": goal_pages,
            "book_percent": min(100, book_percent),
            "page_percent": min(100, page_percent),
        })
    achievements = (
        db.session.query(Achievement)
        .filter_by(student_id=current_user.id)
        .order_by(Achievement.earned_at.desc())
        .all()
    )
    return render_template(
        "student/insights.html",
        completed_count=len(completed),
        total_pages=total_pages,
        active_goal_count=len(active_goals),
        most_borrowed_category=most_borrowed_category,
        category_labels=[row.name for row in category_counts],
        category_counts=[int(row.borrow_count) for row in category_counts],
        goal_progress=goal_progress,
        achievements=achievements,
    )
