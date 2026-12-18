from functools import wraps

from flask import abort, session
from flask_login import current_user


def student_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if not current_user.is_authenticated:
            abort(401)
        if session.get("role") != "student" or current_user.__class__.__name__ != "Student":
            abort(403)
        if not current_user.is_active:
            abort(403)
        return view(*args, **kwargs)

    return wrapped


def admin_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if not current_user.is_authenticated:
            abort(401)
        if session.get("role") != "admin" or current_user.__class__.__name__ != "Admin":
            abort(403)
        if not current_user.is_active:
            abort(403)
        return view(*args, **kwargs)

    return wrapped
