import os

from flask import Flask, jsonify, render_template
from flask_migrate import Migrate

from config import Config
from extensions import csrf, db, login_manager
import models  # Register all SQLAlchemy models with the application


migrate = Migrate()


def create_app(config_class=Config):
    app = Flask(__name__)
    app.config.from_object(config_class)

    db.init_app(app)
    migrate.init_app(app, db)
    login_manager.init_app(app)
    csrf.init_app(app)
    login_manager.login_view = "auth.student_login"
    login_manager.login_message_category = "warning"

    @app.after_request
    def apply_security_headers(response):
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        response.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
        return response

    @login_manager.unauthorized_handler
    def unauthorized():
        from flask import abort

        abort(401)

    @app.errorhandler(401)
    def unauthorized_error(error):
        return render_template("errors/http.html", code=401, title="Authentication required", message="Please sign in to access this page."), 401

    @app.errorhandler(403)
    def forbidden_error(error):
        return render_template("errors/http.html", code=403, title="Access denied", message="You do not have permission to access this resource."), 403

    @app.errorhandler(404)
    def not_found_error(error):
        return render_template("errors/http.html", code=404, title="Page not found", message="The requested resource does not exist."), 404

    @app.errorhandler(400)
    def bad_request_error(error):
        return render_template("errors/http.html", code=400, title="Invalid request", message="The request could not be processed."), 400

    @app.errorhandler(500)
    def internal_server_error(error):
        db.session.rollback()
        return render_template("errors/http.html", code=500, title="Unexpected error", message="The request could not be completed. Please try again."), 500

    from models import Admin, Student

    @login_manager.user_loader
    def load_user(user_id):
        if not user_id or ":" not in user_id:
            return None
        role, raw_id = user_id.split(":", 1)
        if not raw_id.isdigit():
            return None
        if role == "admin":
            user = db.session.get(Admin, int(raw_id))
            return user if user and user.is_active else None
        if role == "student":
            user = db.session.get(Student, int(raw_id))
            return user if user and user.is_active else None
        return None

    @app.cli.command("create-admin")
    def create_admin():
        import click

        name = click.prompt("Admin name")
        email = click.prompt("Admin email").strip().lower()
        password = click.prompt("Password", hide_input=True, confirmation_prompt=True)
        if len(password) < 10:
            raise click.ClickException("Password must be at least 10 characters.")
        if db.session.query(Admin).filter_by(email=email).first():
            raise click.ClickException("An admin account already uses that email.")
        admin = Admin(name=name, email=email)
        admin.set_password(password)
        db.session.add(admin)
        db.session.commit()
        click.echo(f"Created admin account: {email}")

    from routes.auth import auth_bp
    from routes.student import student_bp
    from routes.admin import admin_bp

    app.register_blueprint(auth_bp)
    app.register_blueprint(student_bp)
    app.register_blueprint(admin_bp)

    @app.get("/")
    def index():
        return render_template("index.html")

    @app.get("/health")
    def health():
        try:
            with db.engine.connect() as connection:
                connection.exec_driver_sql("SELECT 1")
            return jsonify(status="healthy", database="connected"), 200
        except Exception:
            app.logger.exception("Database health check failed")
            return (
                jsonify(
                    status="unhealthy",
                    database="unavailable",
                    message="Database connection failed. Check your environment configuration.",
                ),
                503,
            )

    return app


app = create_app()


if __name__ == "__main__":
    app.run(
        host=os.getenv("FLASK_RUN_HOST", "127.0.0.1"),
        port=int(os.getenv("FLASK_RUN_PORT", "5000")),
        debug=os.getenv("FLASK_DEBUG", "0") == "1",
    )
