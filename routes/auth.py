from datetime import datetime, timezone

from flask import Blueprint, flash, redirect, render_template, request, session, url_for
from flask_login import login_required, login_user, logout_user

from extensions import db
from models import Admin, Student


auth_bp = Blueprint("auth", __name__)


@auth_bp.get("/student/login")
def student_login():
    return render_template("auth/login.html", role="Student", action=url_for("auth.student_login_post"))


@auth_bp.post("/student/login")
def student_login_post():
    email = request.form.get("email", "").strip().lower()
    password = request.form.get("password", "")
    student = db.session.query(Student).filter_by(email=email).first()
    if not student or not student.check_password(password):
        flash("Invalid email or password.", "danger")
        return redirect(url_for("auth.student_login"))
    if not student.is_active:
        flash("Your account is inactive. Contact the library administrator.", "warning")
        return redirect(url_for("auth.student_login"))

    login_user(student)
    session.permanent = True
    session["role"] = "student"
    session["student_id"] = student.id
    student.last_login_at = datetime.now(timezone.utc)
    db.session.commit()
    return redirect(url_for("student.dashboard"))


@auth_bp.get("/admin/login")
def admin_login():
    return render_template("auth/login.html", role="Admin", action=url_for("auth.admin_login_post"))


@auth_bp.post("/admin/login")
def admin_login_post():
    email = request.form.get("email", "").strip().lower()
    password = request.form.get("password", "")
    admin = db.session.query(Admin).filter_by(email=email).first()
    if not admin or not admin.check_password(password):
        flash("Invalid email or password.", "danger")
        return redirect(url_for("auth.admin_login"))
    if not admin.is_active:
        flash("This administrator account is inactive.", "warning")
        return redirect(url_for("auth.admin_login"))

    login_user(admin)
    session.permanent = True
    session["role"] = "admin"
    session["admin_id"] = admin.id
    admin.last_login_at = datetime.now(timezone.utc)
    db.session.commit()
    return redirect(url_for("admin.dashboard"))


@auth_bp.post("/logout")
@login_required
def logout():
    logout_user()
    session.clear()
    flash("You have been logged out.", "info")
    return redirect(url_for("auth.student_login"))
