import csv
import io
import os
import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation

from flask import (
    Blueprint,
    Response,
    abort,
    current_app,
    flash,
    redirect,
    render_template,
    request,
    url_for,
)
from flask_login import current_user
from sqlalchemy import func, or_
from werkzeug.utils import secure_filename

from extensions import db
from models import (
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
    Reservation,
    Student,
)
from routes.security import admin_required


admin_bp = Blueprint("admin", __name__, url_prefix="/admin")


def utcnow():
    return datetime.now(timezone.utc)


def utcnow_naive():
    return datetime.now(timezone.utc).replace(tzinfo=None)


def naive_utc(value):
    if value is None:
        return None
    if value.tzinfo is not None:
        return value.astimezone(timezone.utc).replace(tzinfo=None)
    return value


def log_activity(action, entity_type=None, entity_id=None, details=None):
    db.session.add(
        ActivityLog(
            admin_id=current_user.id,
            action=action,
            entity_type=entity_type,
            entity_id=entity_id,
            details=details,
            ip_address=request.remote_addr,
        )
    )


def current_fine_setting():
    setting = db.session.query(FineSetting).order_by(FineSetting.id).first()
    if not setting:
        setting = FineSetting(amount_per_day=Decimal("5.00"), grace_period_days=0)
        db.session.add(setting)
        db.session.flush()
    return setting


def safe_date(value, default):
    try:
        return datetime.strptime(value, "%Y-%m-%d").replace(tzinfo=timezone.utc)
    except (TypeError, ValueError):
        return default


def decimal_value(value, default=Decimal("0")):
    try:
        result = Decimal(str(value))
        return result if result >= 0 else default
    except (InvalidOperation, TypeError, ValueError):
        return default


def csv_response(filename, headers, rows):
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(headers)
    writer.writerows(rows)
    response = Response(output.getvalue(), mimetype="text/csv")
    response.headers["Content-Disposition"] = f"attachment; filename={filename}"
    return response


@admin_bp.get("/dashboard")
@admin_required
def dashboard():
    now = utcnow_naive()
    total_books = db.session.query(func.sum(Book.total_copies)).scalar() or 0
    available_copies = db.session.query(func.sum(Book.available_copies)).scalar() or 0
    issued_copies = db.session.query(BorrowTransaction).filter(
        BorrowTransaction.status.in_(["issued", "overdue"])
    ).count()
    student_count = db.session.query(Student).count()
    overdue_count = db.session.query(BorrowTransaction).filter(
        BorrowTransaction.status.in_(["issued", "overdue"]),
        BorrowTransaction.due_at < now,
    ).count()
    pending_reservations = db.session.query(Reservation).filter_by(status="pending").count()
    total_fines = db.session.query(func.coalesce(func.sum(Fine.amount), 0)).scalar() or 0
    collected_fines = db.session.query(func.coalesce(func.sum(Fine.amount_paid), 0)).scalar() or 0

    monthly_labels = []
    monthly_counts = []
    for offset in range(11, -1, -1):
        month = (now.replace(day=1) - timedelta(days=32 * offset)).replace(day=1)
        following = (month.replace(day=28) + timedelta(days=4)).replace(day=1)
        count = db.session.query(BorrowTransaction).filter(
            BorrowTransaction.issued_at >= month,
            BorrowTransaction.issued_at < following,
        ).count()
        monthly_labels.append(month.strftime("%b %Y"))
        monthly_counts.append(count)

    popular = (
        db.session.query(Book.title, func.count(BorrowTransaction.id).label("count"))
        .join(BorrowTransaction, BorrowTransaction.book_id == Book.id)
        .group_by(Book.id, Book.title)
        .order_by(func.count(BorrowTransaction.id).desc())
        .limit(8)
        .all()
    )
    popular_labels = [row.title for row in popular]
    popular_counts = [int(row.count) for row in popular]

    category_rows = (
        db.session.query(Category.name, func.count(BorrowTransaction.id).label("count"))
        .join(Book, Book.category_id == Category.id)
        .join(BorrowTransaction, BorrowTransaction.book_id == Book.id)
        .group_by(Category.id, Category.name)
        .order_by(func.count(BorrowTransaction.id).desc())
        .limit(8)
        .all()
    )
    category_labels = [row.name for row in category_rows]
    category_counts = [int(row.count) for row in category_rows]

    overdue_labels = []
    overdue_counts = []
    for offset in range(11, -1, -1):
        month = (now.replace(day=1) - timedelta(days=32 * offset)).replace(day=1)
        following = (month.replace(day=28) + timedelta(days=4)).replace(day=1)
        count = db.session.query(BorrowTransaction).filter(
            BorrowTransaction.status.in_(["issued", "overdue"]),
            BorrowTransaction.due_at >= month,
            BorrowTransaction.due_at < following,
            BorrowTransaction.due_at < now,
        ).count()
        overdue_labels.append(month.strftime("%b %Y"))
        overdue_counts.append(count)

    return render_template(
        "admin/dashboard.html",
        stats={
            "total_books": int(total_books),
            "available_copies": int(available_copies),
            "issued_copies": issued_copies,
            "student_count": student_count,
            "overdue_count": overdue_count,
            "pending_reservations": pending_reservations,
            "total_fines": Decimal(str(total_fines)),
            "collected_fines": Decimal(str(collected_fines)),
        },
        chart_data={
            "monthly_labels": monthly_labels,
            "monthly_counts": monthly_counts,
            "popular_labels": popular_labels,
            "popular_counts": popular_counts,
            "category_labels": category_labels,
            "category_counts": category_counts,
            "overdue_labels": overdue_labels,
            "overdue_counts": overdue_counts,
            "inventory_labels": ["Available", "Issued"],
            "inventory_counts": [int(available_copies), issued_copies],
        },
        recent_logs=db.session.query(ActivityLog).order_by(ActivityLog.created_at.desc()).limit(8).all(),
    )


@admin_bp.get("/students")
@admin_required
def students():
    search = request.args.get("search", "").strip()
    query = db.session.query(Student)
    if search:
        like = f"%{search}%"
        query = query.filter(
            or_(Student.name.ilike(like), Student.email.ilike(like), Student.student_number.ilike(like))
        )
    return render_template("admin/students.html", students=query.order_by(Student.name).all(), search=search)


@admin_bp.post("/students")
@admin_required
def create_student():
    student_number = request.form.get("student_number", "").strip()
    name = request.form.get("name", "").strip()
    email = request.form.get("email", "").strip().lower()
    phone = request.form.get("phone", "").strip()
    password = request.form.get("password", "")
    borrowing_limit = max(0, int(request.form.get("borrowing_limit", "5") or 5))
    if not student_number or not name or not email:
        flash("Student number, name and email are required.", "danger")
        return redirect(url_for("admin.students"))
    if len(password) < 10:
        flash("Password must be at least 10 characters.", "danger")
        return redirect(url_for("admin.students"))
    if db.session.query(Student).filter(
        or_(Student.email == email, Student.student_number == student_number)
    ).first():
        flash("A student with that email or student number already exists.", "danger")
        return redirect(url_for("admin.students"))
    student = Student(
        student_number=student_number,
        name=name,
        email=email,
        phone=phone or None,
        borrowing_limit=borrowing_limit,
    )
    student.set_password(password)
    db.session.add(student)
    db.session.flush()
    log_activity("create_student", "student", student.id, f"Created student {email}")
    db.session.commit()
    flash("Student account created.", "success")
    return redirect(url_for("admin.students"))


@admin_bp.post("/students/<int:student_id>/edit")
@admin_required
def edit_student(student_id):
    student = db.session.get(Student, student_id)
    if not student:
        abort(404)
    name = request.form.get("name", "").strip()
    email = request.form.get("email", "").strip().lower()
    phone = request.form.get("phone", "").strip()
    try:
        borrowing_limit = max(0, int(request.form.get("borrowing_limit", "5")))
    except ValueError:
        borrowing_limit = student.borrowing_limit
    if not name or not email:
        flash("Name and email are required.", "danger")
        return redirect(url_for("admin.students"))
    duplicate = db.session.query(Student).filter(
        Student.id != student.id,
        or_(Student.email == email, Student.student_number == request.form.get("student_number", student.student_number)),
    ).first()
    if duplicate:
        flash("Another student already uses that email or number.", "danger")
        return redirect(url_for("admin.students"))
    student.name = name
    student.email = email
    student.phone = phone or None
    student.borrowing_limit = borrowing_limit
    student.student_number = request.form.get("student_number", student.student_number).strip()
    log_activity("edit_student", "student", student.id, f"Updated student {email}")
    db.session.commit()
    flash("Student account updated.", "success")
    return redirect(url_for("admin.students"))


@admin_bp.post("/students/<int:student_id>/activate")
@admin_required
def activate_student(student_id):
    student = db.session.get(Student, student_id)
    if not student:
        abort(404)
    student.is_active = True
    log_activity("activate_student", "student", student.id)
    db.session.commit()
    flash("Student account activated.", "success")
    return redirect(url_for("admin.students"))


@admin_bp.post("/students/<int:student_id>/deactivate")
@admin_required
def deactivate_student(student_id):
    student = db.session.get(Student, student_id)
    if not student:
        abort(404)
    student.is_active = False
    log_activity("deactivate_student", "student", student.id)
    db.session.commit()
    flash("Student account deactivated.", "success")
    return redirect(url_for("admin.students"))


@admin_bp.post("/students/<int:student_id>/reset-password")
@admin_required
def reset_student_password(student_id):
    student = db.session.get(Student, student_id)
    if not student:
        abort(404)
    new_password = request.form.get("new_password", "")
    if len(new_password) < 10:
        flash("Reset password must be at least 10 characters.", "danger")
        return redirect(url_for("admin.students"))
    student.set_password(new_password)
    log_activity("reset_student_password", "student", student.id)
    db.session.commit()
    flash("Student password reset.", "success")
    return redirect(url_for("admin.students"))


@admin_bp.get("/books")
@admin_required
def books():
    search = request.args.get("search", "").strip()
    category_id = request.args.get("category", "").strip()
    query = db.session.query(Book)
    if search:
        like = f"%{search}%"
        query = query.filter(or_(Book.title.ilike(like), Book.isbn.ilike(like), Book.publisher.ilike(like)))
    if category_id.isdigit():
        query = query.filter(Book.category_id == int(category_id))
    return render_template(
        "admin/books.html",
        books=query.order_by(Book.title).all(),
        categories=db.session.query(Category).order_by(Category.name).all(),
        authors=db.session.query(Author).order_by(Author.name).all(),
        search=search,
        selected_category=category_id,
    )


@admin_bp.post("/categories")
@admin_required
def create_category():
    name = request.form.get("name", "").strip()
    description = request.form.get("description", "").strip()
    if not name:
        flash("Category name is required.", "danger")
        return redirect(url_for("admin.books"))
    if db.session.query(Category).filter_by(name=name).first():
        flash("That category already exists.", "danger")
        return redirect(url_for("admin.books"))
    category = Category(name=name[:100], description=description[:500] or None)
    db.session.add(category)
    db.session.flush()
    log_activity("create_category", "category", category.id)
    db.session.commit()
    flash("Category created.", "success")
    return redirect(url_for("admin.books"))


@admin_bp.post("/categories/<int:category_id>/delete")
@admin_required
def delete_category(category_id):
    category = db.session.get(Category, category_id)
    if not category:
        abort(404)
    if category.books:
        flash("Category cannot be deleted while books use it.", "danger")
        return redirect(url_for("admin.books"))
    db.session.delete(category)
    log_activity("delete_category", "category", category_id)
    db.session.commit()
    flash("Category deleted.", "success")
    return redirect(url_for("admin.books"))


@admin_bp.post("/authors")
@admin_required
def create_author():
    name = request.form.get("name", "").strip()
    bio = request.form.get("bio", "").strip()
    if not name:
        flash("Author name is required.", "danger")
        return redirect(url_for("admin.books"))
    author = db.session.query(Author).filter(func.lower(Author.name) == name.lower()).first()
    if not author:
        author = Author(name=name[:180], bio=bio[:5000] or None)
        db.session.add(author)
        db.session.flush()
        log_activity("create_author", "author", author.id)
    db.session.commit()
    flash("Author saved.", "success")
    return redirect(url_for("admin.books"))


@admin_bp.post("/books")
@admin_required
def create_book():
    isbn = request.form.get("isbn", "").strip()
    title = request.form.get("title", "").strip()
    category_id = request.form.get("category_id", "")
    try:
        total_copies = max(0, int(request.form.get("total_copies", "1")))
    except ValueError:
        total_copies = 1
    if not isbn or not title or not category_id.isdigit():
        flash("ISBN, title and category are required.", "danger")
        return redirect(url_for("admin.books"))
    if db.session.query(Book).filter_by(isbn=isbn).first():
        flash("A book with that ISBN already exists.", "danger")
        return redirect(url_for("admin.books"))

    cover_name = save_cover(request.files.get("cover"))
    if cover_name is None and request.files.get("cover"):
        flash("Cover must be a PNG, JPG, JPEG or WebP image.", "danger")
        return redirect(url_for("admin.books"))
    book = Book(
        isbn=isbn[:20],
        title=title[:255],
        description=request.form.get("description", "").strip() or None,
        publisher=request.form.get("publisher", "").strip()[:180] or None,
        publication_year=int(request.form.get("publication_year")) if request.form.get("publication_year", "").isdigit() else None,
        category_id=int(category_id),
        total_copies=total_copies,
        available_copies=total_copies,
        cover_image=cover_name,
    )
    author_ids = request.form.getlist("author_ids")
    for raw_id in author_ids:
        if raw_id.isdigit():
            author = db.session.get(Author, int(raw_id))
            if author:
                book.authors.append(author)
    db.session.add(book)
    db.session.flush()
    log_activity("create_book", "book", book.id, f"Created book {title}")
    db.session.commit()
    flash("Book created.", "success")
    return redirect(url_for("admin.books"))


def save_cover(file_storage):
    if not file_storage or not file_storage.filename:
        return None
    filename = secure_filename(file_storage.filename)
    extension = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    if extension not in current_app.config["ALLOWED_COVER_EXTENSIONS"]:
        return False
    unique_name = f"{uuid.uuid4().hex}.{extension}"
    folder = os.path.join(current_app.root_path, current_app.config["UPLOAD_FOLDER"])
    os.makedirs(folder, exist_ok=True)
    file_storage.save(os.path.join(folder, unique_name))
    return unique_name


@admin_bp.post("/books/<int:book_id>/edit")
@admin_required
def edit_book(book_id):
    book = db.session.get(Book, book_id)
    if not book:
        abort(404)
    isbn = request.form.get("isbn", "").strip()
    title = request.form.get("title", "").strip()
    category_id = request.form.get("category_id", "")
    if not isbn or not title or not category_id.isdigit():
        flash("ISBN, title and category are required.", "danger")
        return redirect(url_for("admin.books"))
    duplicate = db.session.query(Book).filter(Book.id != book.id, Book.isbn == isbn).first()
    if duplicate:
        flash("Another book already uses that ISBN.", "danger")
        return redirect(url_for("admin.books"))
    try:
        total_copies = max(0, int(request.form.get("total_copies", str(book.total_copies))))
    except ValueError:
        total_copies = book.total_copies
    active_count = db.session.query(BorrowTransaction).filter(
        BorrowTransaction.book_id == book.id,
        BorrowTransaction.status.in_(["issued", "overdue"]),
    ).count()
    if total_copies < active_count:
        flash("Total copies cannot be less than the number currently issued.", "danger")
        return redirect(url_for("admin.books"))
    available_copies = max(0, total_copies - active_count)
    old_cover = book.cover_image
    cover_name = save_cover(request.files.get("cover"))
    if cover_name is False:
        flash("Cover must be a PNG, JPG, JPEG or WebP image.", "danger")
        return redirect(url_for("admin.books"))
    book.isbn = isbn[:20]
    book.title = title[:255]
    book.description = request.form.get("description", "").strip() or None
    book.publisher = request.form.get("publisher", "").strip()[:180] or None
    book.publication_year = int(request.form.get("publication_year")) if request.form.get("publication_year", "").isdigit() else None
    book.category_id = int(category_id)
    book.total_copies = total_copies
    book.available_copies = available_copies
    if cover_name:
        book.cover_image = cover_name
        if old_cover:
            old_path = os.path.join(current_app.root_path, current_app.config["UPLOAD_FOLDER"], old_cover)
            if os.path.isfile(old_path):
                os.remove(old_path)
    book.authors.clear()
    for raw_id in request.form.getlist("author_ids"):
        if raw_id.isdigit():
            author = db.session.get(Author, int(raw_id))
            if author:
                book.authors.append(author)
    log_activity("edit_book", "book", book.id, f"Updated book {title}")
    db.session.commit()
    flash("Book updated.", "success")
    return redirect(url_for("admin.books"))


@admin_bp.post("/books/<int:book_id>/delete")
@admin_required
def delete_book(book_id):
    book = db.session.get(Book, book_id)
    if not book:
        abort(404)
    if book.borrow_transactions or book.reservations:
        flash("Book cannot be deleted while borrowing or reservation records exist.", "danger")
        return redirect(url_for("admin.books"))
    cover = book.cover_image
    db.session.delete(book)
    log_activity("delete_book", "book", book_id, f"Deleted book {book.title}")
    db.session.commit()
    if cover:
        path = os.path.join(current_app.root_path, current_app.config["UPLOAD_FOLDER"], cover)
        if os.path.isfile(path):
            os.remove(path)
    flash("Book deleted.", "success")
    return redirect(url_for("admin.books"))


@admin_bp.get("/borrowing")
@admin_required
def borrowing():
    now = utcnow_naive()
    rows = db.session.query(BorrowTransaction).order_by(BorrowTransaction.issued_at.desc()).all()
    for row in rows:
        if row.status in {"issued", "overdue"} and naive_utc(row.due_at) < now:
            row.status = "overdue"
    db.session.commit()
    return render_template(
        "admin/borrowing.html",
        transactions=rows,
        students=db.session.query(Student).filter_by(is_active=True).order_by(Student.name).all(),
        books=db.session.query(Book).filter(Book.available_copies > 0).order_by(Book.title).all(),
    )


@admin_bp.post("/borrowing/issue")
@admin_required
def issue_book():
    student_id = request.form.get("student_id", "")
    book_id = request.form.get("book_id", "")
    if not student_id.isdigit() or not book_id.isdigit():
        abort(400)
    student = db.session.get(Student, int(student_id))
    book = db.session.get(Book, int(book_id))
    if not student or not student.is_active:
        flash("A valid active student is required.", "danger")
        return redirect(url_for("admin.borrowing"))
    if not book or book.available_copies < 1:
        flash("The selected book has no available copies.", "danger")
        return redirect(url_for("admin.borrowing"))
    active_count = db.session.query(BorrowTransaction).filter(
        BorrowTransaction.student_id == student.id,
        BorrowTransaction.status.in_(["issued", "overdue"]),
    ).count()
    if active_count >= student.borrowing_limit:
        flash("The student has reached the borrowing limit.", "danger")
        return redirect(url_for("admin.borrowing"))
    existing = db.session.query(BorrowTransaction).filter(
        BorrowTransaction.student_id == student.id,
        BorrowTransaction.book_id == book.id,
        BorrowTransaction.status.in_(["issued", "overdue"]),
    ).first()
    if existing:
        flash("The student already has an active copy of this book.", "danger")
        return redirect(url_for("admin.borrowing"))
    issued_at = safe_date(request.form.get("issued_at"), utcnow())
    due_at = safe_date(request.form.get("due_at"), issued_at + timedelta(days=14))
    if due_at < issued_at:
        flash("Due date cannot be before the issue date.", "danger")
        return redirect(url_for("admin.borrowing"))
    transaction = BorrowTransaction(
        student_id=student.id,
        book_id=book.id,
        issued_by_admin_id=current_user.id,
        issued_at=issued_at,
        due_at=due_at,
        status="issued",
    )
    book.available_copies -= 1
    db.session.add(transaction)
    db.session.flush()
    log_activity("issue_book", "borrow_transaction", transaction.id, f"Issued {book.title} to {student.email}")
    db.session.commit()
    flash("Book issued successfully.", "success")
    return redirect(url_for("admin.borrowing"))


@admin_bp.post("/borrowing/<int:transaction_id>/return")
@admin_required
def return_book(transaction_id):
    transaction = db.session.get(BorrowTransaction, transaction_id)
    if not transaction or transaction.status == "returned":
        abort(404)
    transaction.status = "returned"
    transaction.returned_at = utcnow()
    transaction.book.available_copies = min(
        transaction.book.total_copies,
        transaction.book.available_copies + 1,
    )
    due_at = naive_utc(transaction.due_at)
    if due_at and transaction.returned_at.replace(tzinfo=None) > due_at:
        setting = current_fine_setting()
        overdue_days = max(0, (transaction.returned_at.replace(tzinfo=None) - due_at).days - setting.grace_period_days)
        amount = Decimal(overdue_days) * setting.amount_per_day
        if setting.max_fine_amount is not None:
            amount = min(amount, setting.max_fine_amount)
        fine = db.session.query(Fine).filter_by(borrow_transaction_id=transaction.id).first()
        if not fine:
            fine = Fine(
                student_id=transaction.student_id,
                borrow_transaction_id=transaction.id,
                amount=amount,
                status="unpaid",
            )
            db.session.add(fine)
    reservation = (
        db.session.query(Reservation)
        .filter(
            Reservation.book_id == transaction.book_id,
            Reservation.status == "pending",
        )
        .order_by(Reservation.queued_at, Reservation.id)
        .first()
    )
    if reservation:
        reservation.status = "available"
        reservation.notified_at = utcnow()
        reservation.expires_at = utcnow() + timedelta(days=3)
        db.session.add(
            Notification(
                student_id=reservation.student_id,
                title="Reserved book available",
                message=f"{transaction.book.title} is now available for collection.",
                notification_type="reservation",
            )
        )
    db.session.flush()
    log_activity("return_book", "borrow_transaction", transaction.id, f"Returned {transaction.book.title}")
    db.session.commit()
    flash("Book return recorded.", "success")
    return redirect(url_for("admin.borrowing"))


@admin_bp.get("/reservations")
@admin_required
def reservations():
    now = utcnow()
    expired = db.session.query(Reservation).filter(
        Reservation.status == "available",
        Reservation.expires_at.isnot(None),
        Reservation.expires_at < now,
    ).all()
    for reservation in expired:
        reservation.status = "expired"
        log_activity("expire_reservation", "reservation", reservation.id)
    db.session.commit()
    rows = db.session.query(Reservation).order_by(
        Reservation.status,
        Reservation.queued_at,
    ).all()
    return render_template("admin/reservations.html", reservations=rows)


@admin_bp.post("/reservations/<int:reservation_id>/process")
@admin_required
def process_reservation(reservation_id):
    reservation = db.session.get(Reservation, reservation_id)
    if not reservation:
        abort(404)
    if reservation.status != "pending":
        flash("Only pending reservations can be processed.", "warning")
        return redirect(url_for("admin.reservations"))
    if reservation.book.available_copies < 1:
        flash("The book is not currently available.", "warning")
        return redirect(url_for("admin.reservations"))
    reservation.status = "available"
    reservation.notified_at = utcnow()
    reservation.expires_at = utcnow() + timedelta(days=3)
    db.session.add(
        Notification(
            student_id=reservation.student_id,
            title="Reserved book available",
            message=f"{reservation.book.title} is ready for collection.",
            notification_type="reservation",
        )
    )
    log_activity("process_reservation", "reservation", reservation.id)
    db.session.commit()
    flash("Reservation processed and student notified.", "success")
    return redirect(url_for("admin.reservations"))


@admin_bp.post("/reservations/<int:reservation_id>/cancel")
@admin_required
def cancel_reservation(reservation_id):
    reservation = db.session.get(Reservation, reservation_id)
    if not reservation:
        abort(404)
    reservation.status = "cancelled"
    log_activity("cancel_reservation", "reservation", reservation.id)
    db.session.commit()
    flash("Reservation cancelled.", "success")
    return redirect(url_for("admin.reservations"))


@admin_bp.get("/fines")
@admin_required
def fines():
    setting = current_fine_setting()
    rows = db.session.query(Fine).order_by(Fine.created_at.desc()).all()
    db.session.commit()
    return render_template(
        "admin/fines.html",
        fines=rows,
        setting=setting,
    )


@admin_bp.post("/fines/settings")
@admin_required
def update_fine_settings():
    setting = current_fine_setting()
    setting.amount_per_day = decimal_value(request.form.get("amount_per_day"), Decimal("0"))
    try:
        setting.grace_period_days = max(0, int(request.form.get("grace_period_days", "0")))
    except ValueError:
        setting.grace_period_days = 0
    max_value = request.form.get("max_fine_amount", "").strip()
    setting.max_fine_amount = decimal_value(max_value) if max_value else None
    log_activity("update_fine_settings", "fine_setting", setting.id)
    db.session.commit()
    flash("Fine settings saved.", "success")
    return redirect(url_for("admin.fines"))


@admin_bp.post("/fines/<int:fine_id>/payment")
@admin_required
def record_fine_payment(fine_id):
    fine = db.session.get(Fine, fine_id)
    if not fine:
        abort(404)
    amount = decimal_value(request.form.get("amount"))
    if amount <= 0:
        flash("Payment amount must be greater than zero.", "danger")
        return redirect(url_for("admin.fines"))
    remaining = fine.amount - fine.amount_paid
    if amount > remaining:
        flash("Payment cannot exceed the unpaid balance.", "danger")
        return redirect(url_for("admin.fines"))
    fine.amount_paid = fine.amount_paid + amount
    if fine.amount_paid >= fine.amount:
        fine.status = "paid"
        fine.paid_at = utcnow()
    else:
        fine.status = "partially_paid"
    log_activity("record_fine_payment", "fine", fine.id, f"Recorded payment {amount}")
    db.session.commit()
    flash("Fine payment recorded.", "success")
    return redirect(url_for("admin.fines"))


@admin_bp.get("/notifications")
@admin_required
def notifications():
    students = db.session.query(Student).filter_by(is_active=True).order_by(Student.name).all()
    announcements = db.session.query(Announcement).order_by(Announcement.created_at.desc()).all()
    sent = db.session.query(Notification).order_by(Notification.created_at.desc()).limit(100).all()
    return render_template(
        "admin/notifications.html",
        students=students,
        announcements=announcements,
        sent=sent,
    )


@admin_bp.post("/notifications")
@admin_required
def send_notification():
    title = request.form.get("title", "").strip()
    message = request.form.get("message", "").strip()
    student_id = request.form.get("student_id", "").strip()
    if not title or not message:
        flash("Title and message are required.", "danger")
        return redirect(url_for("admin.notifications"))
    if student_id == "all":
        student_ids = [
            row.id
            for row in db.session.query(Student.id).filter_by(is_active=True).all()
        ]
    elif student_id.isdigit():
        student_ids = [int(student_id)]
    else:
        flash("Choose a student or all active students.", "danger")
        return redirect(url_for("admin.notifications"))
    for sid in student_ids:
        db.session.add(
            Notification(
                student_id=sid,
                title=title[:180],
                message=message,
                notification_type="admin",
            )
        )
    log_activity("send_notification", "notification", None, f"Sent {title} to {len(student_ids)} student(s)")
    db.session.commit()
    flash("Notification sent.", "success")
    return redirect(url_for("admin.notifications"))


@admin_bp.post("/announcements")
@admin_required
def create_announcement():
    title = request.form.get("title", "").strip()
    content = request.form.get("content", "").strip()
    expires_at_text = request.form.get("expires_at", "").strip()
    if not title or not content:
        flash("Announcement title and content are required.", "danger")
        return redirect(url_for("admin.notifications"))
    expires_at = datetime.strptime(expires_at_text, "%Y-%m-%d").replace(tzinfo=timezone.utc) if expires_at_text else None
    announcement = Announcement(
        admin_id=current_user.id,
        title=title[:180],
        content=content,
        published_at=utcnow(),
        expires_at=expires_at,
        is_published=True,
    )
    db.session.add(announcement)
    db.session.flush()
    log_activity("create_announcement", "announcement", announcement.id)
    db.session.commit()
    flash("Announcement published.", "success")
    return redirect(url_for("admin.notifications"))


@admin_bp.get("/reports")
@admin_required
def reports():
    return render_template(
        "admin/reports.html",
        student_count=db.session.query(Student).count(),
        transaction_count=db.session.query(BorrowTransaction).count(),
        fine_count=db.session.query(Fine).count(),
        reservation_count=db.session.query(Reservation).count(),
    )


@admin_bp.get("/reports/<report_name>.csv")
@admin_required
def export_report(report_name):
    if report_name == "borrowing":
        rows = db.session.query(BorrowTransaction).order_by(BorrowTransaction.issued_at.desc()).all()
        data = [
            [
                row.id,
                row.student.student_number,
                row.student.name,
                row.book.isbn,
                row.book.title,
                naive_utc(row.issued_at),
                naive_utc(row.due_at),
                naive_utc(row.returned_at),
                row.status,
            ]
            for row in rows
        ]
        log_activity("export_report", "report", None, "borrowing")
        db.session.commit()
        return csv_response(
            "librix_borrowing_report.csv",
            ["ID", "Student Number", "Student", "ISBN", "Book", "Issued", "Due", "Returned", "Status"],
            data,
        )
    if report_name == "inventory":
        rows = db.session.query(Book).order_by(Book.title).all()
        data = [[row.isbn, row.title, row.category.name, row.total_copies, row.available_copies] for row in rows]
        log_activity("export_report", "report", None, "inventory")
        db.session.commit()
        return csv_response(
            "librix_inventory_report.csv",
            ["ISBN", "Title", "Category", "Total Copies", "Available Copies"],
            data,
        )
    if report_name == "students":
        rows = db.session.query(Student).order_by(Student.name).all()
        data = [[row.student_number, row.name, row.email, row.phone or "", row.borrowing_limit, "Active" if row.is_active else "Inactive"] for row in rows]
        log_activity("export_report", "report", None, "students")
        db.session.commit()
        return csv_response(
            "librix_students_report.csv",
            ["Student Number", "Name", "Email", "Phone", "Borrowing Limit", "Status"],
            data,
        )
    if report_name == "fines":
        rows = db.session.query(Fine).order_by(Fine.created_at.desc()).all()
        data = [[row.id, row.student.student_number, row.student.name, row.amount, row.amount_paid, row.status, naive_utc(row.paid_at)] for row in rows]
        log_activity("export_report", "report", None, "fines")
        db.session.commit()
        return csv_response(
            "librix_fines_report.csv",
            ["Fine ID", "Student Number", "Student", "Amount", "Amount Paid", "Status", "Paid At"],
            data,
        )
    if report_name == "overdue":
        now = utcnow_naive()
        rows = db.session.query(BorrowTransaction).filter(
            BorrowTransaction.status.in_(["issued", "overdue"]),
            BorrowTransaction.due_at < now,
        ).order_by(BorrowTransaction.due_at).all()
        data = [[row.id, row.student.student_number, row.student.name, row.book.title, naive_utc(row.due_at), row.status] for row in rows]
        log_activity("export_report", "report", None, "overdue")
        db.session.commit()
        return csv_response(
            "librix_overdue_report.csv",
            ["Transaction ID", "Student Number", "Student", "Book", "Due At", "Status"],
            data,
        )
    abort(404)


@admin_bp.get("/activity")
@admin_required
def activity():
    action = request.args.get("action", "").strip()
    query = db.session.query(ActivityLog)
    if action:
        query = query.filter(ActivityLog.action.ilike(f"%{action}%"))
    logs = query.order_by(ActivityLog.created_at.desc()).limit(250).all()
    return render_template("admin/activity.html", logs=logs, action=action)


@admin_bp.post("/password")
@admin_required
def change_password():
    current_password = request.form.get("current_password", "")
    new_password = request.form.get("new_password", "")
    confirm_password = request.form.get("confirm_password", "")
    if not current_user.check_password(current_password):
        flash("Your current password is incorrect.", "danger")
    elif len(new_password) < 10:
        flash("New password must be at least 10 characters.", "danger")
    elif new_password != confirm_password:
        flash("New passwords do not match.", "danger")
    else:
        current_user.set_password(new_password)
        log_activity("change_admin_password", "admin", current_user.id)
        db.session.commit()
        flash("Your password was changed.", "success")
    return redirect(url_for("admin.dashboard"))
