import re

import click
from flask import Flask, flash, jsonify, redirect, render_template, request, session, url_for
from flask_login import current_user, logout_user
from sqlalchemy import MetaData, inspect, text
from sqlalchemy.schema import CreateIndex, CreateTable

from app.extensions import csrf, db, login_manager
from app.models import Message, Notification, User
from config import Config


def _migrate_sqlite_admin_role() -> None:
    """Allow the explicit admin role while preserving existing SQLite user rows."""
    if db.engine.dialect.name != "sqlite":
        return

    connection = db.engine.raw_connection()
    cursor = connection.cursor()
    try:
        cursor.execute(
            "SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'users'"
        )
        table_sql = cursor.fetchone()[0]
        if table_sql and "'admin'" not in table_sql.lower():
            cursor.execute("PRAGMA foreign_keys=OFF")
            cursor.execute("BEGIN")

            migration_metadata = MetaData()
            migration_table = User.__table__.to_metadata(
                migration_metadata, name="users_admin_role_migration"
            )
            create_table = str(
                CreateTable(migration_table).compile(dialect=db.engine.dialect)
            )
            cursor.execute(create_table)

            preparer = db.engine.dialect.identifier_preparer
            column_names = ", ".join(
                preparer.quote(column.name) for column in User.__table__.columns
            )
            cursor.execute(
                f'INSERT INTO "users_admin_role_migration" ({column_names}) '
                f' SELECT {column_names} FROM "users"'
            )
            cursor.execute('DROP TABLE "users"')
            cursor.execute(
                'ALTER TABLE "users_admin_role_migration" RENAME TO "users"'
            )
            for index in User.__table__.indexes:
                cursor.execute(
                    str(CreateIndex(index).compile(dialect=db.engine.dialect))
                )

        cursor.execute(
            "UPDATE users SET role = 'admin', is_admin_account = 1 "
            "WHERE is_admin_account = 1 OR role = 'admin'"
        )
        connection.commit()
    finally:
        if connection.in_transaction:
            connection.rollback()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()
        connection.close()


def create_app(config_class=Config) -> Flask:
    """Create and configure the Flask application instance."""
    app = Flask(__name__)
    app.config.from_object(config_class)

    db.init_app(app)
    login_manager.init_app(app)
    secret_key = app.config.get("SECRET_KEY")
    if not secret_key or len(secret_key) < 32 or secret_key.startswith("replace-with-"):
        raise RuntimeError(
            "Set SECRET_KEY to a cryptographically random value of at least 32 characters."
        )

    from app.routes import register_blueprints

    register_blueprints(app)

    @login_manager.unauthorized_handler
    def unauthorized():
        if request.path.startswith("/api/"):
            return jsonify({"error": "Authentication is required."}), 401
        flash(login_manager.login_message, login_manager.login_message_category)
        return redirect(url_for("auth.login", next=request.full_path.rstrip("?")))

    @app.before_request
    def enforce_authentication():
        if current_user.is_authenticated and not current_user.is_active:
            logout_user()
            flash(
                "Your account is currently unavailable. Please contact RideLink support.",
                "warning",
            )
            if request.path.startswith("/api/"):
                return jsonify({"error": "This account is currently unavailable."}), 403
            return redirect(url_for("auth.login"))
        if current_user.is_authenticated or request.endpoint == "static":
            return None
        if request.endpoint and (
            request.endpoint.startswith("auth.") or request.endpoint == "rides.index"
        ):
            return None
        if request.endpoint is None:
            return None
        return login_manager.unauthorized()

    csrf.init_app(app)

    @app.context_processor
    def inject_global_template_context():
        unread_messages = 0
        unread_notifications = 0
        if current_user.is_authenticated:
            unread_messages = Message.query.filter_by(
                recipient_id=current_user.id, is_read=False
            ).count()
            unread_notifications = Notification.query.filter_by(
                user_id=current_user.id, is_read=False
            ).count()
        success_popup = session.pop("success_popup", None)
        return {
            "unread_messages_count": unread_messages,
            "unread_notifications_count": unread_notifications,
            "success_popup": success_popup,
        }

    @app.cli.command("create-admin")
    def create_admin():
        """Create a non-public administrator account using interactive prompts."""
        if db.session.query(User.is_admin).filter(User.is_admin.is_(True)).first():
            raise click.ClickException("An Admin account already exists.")

        email = click.prompt("Administrator email").strip().lower()
        full_name = click.prompt("Administrator name").strip()
        password = click.prompt(
            "Administrator password", hide_input=True, confirmation_prompt=True
        )
        if len(full_name) < 2 or len(full_name) > 120:
            raise click.ClickException("Administrator name must be between 2 and 120 characters.")
        if len(email) > 120 or not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
            raise click.ClickException("Enter a valid email address.")
        if (
            len(password) < 12
            or len(password) > 128
            or not re.search(r"[a-z]", password)
            or not re.search(r"[A-Z]", password)
            or not re.search(r"\d", password)
            or not re.search(r"[^A-Za-z0-9]", password)
        ):
            raise click.ClickException(
                "Password must be 12+ characters and include uppercase, lowercase, a number, and a symbol."
            )
        if User.query.filter_by(email=email).first() is not None:
            raise click.ClickException(
                "That email already belongs to an account. No existing account was changed."
            )

        administrator = User(
            full_name=full_name,
            email=email,
            role="admin",
            is_admin_account=True,
        )
        administrator.set_password(password)
        db.session.add(administrator)
        db.session.commit()
        click.echo(f"Administrator account created for {email}. Sign in at /login.")

    def _error_response(code: int, title: str, description: str):
        if request.path.startswith("/api/"):
            return jsonify({"error": description}), code
        return (
            render_template(
                "error.html", code=code, title=title, description=description
            ),
            code,
        )

    @app.errorhandler(403)
    def forbidden(_err):
        return _error_response(403, "Access Denied", "You do not have permission to view this resource.")

    @app.errorhandler(404)
    def not_found(_err):
        return _error_response(404, "Page Not Found", "The requested resource could not be found.")

    @app.errorhandler(500)
    def server_error(_err):
        db.session.rollback()
        return _error_response(500, "Server Error", "An unexpected error occurred. Please try again.")

    @app.after_request
    def add_security_headers(response):
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        response.headers.setdefault("Permissions-Policy", "geolocation=(self)")
        return response

    with app.app_context():
        db.create_all()
        booking_columns = {
            column["name"] for column in inspect(db.engine).get_columns("bookings")
        }
        if "payment_method" not in booking_columns:
            with db.engine.begin() as connection:
                connection.execute(
                    text(
                        "ALTER TABLE bookings ADD COLUMN payment_method "
                        "VARCHAR(20) NOT NULL DEFAULT 'cash'"
                    )
                )
        user_columns = {
            column["name"] for column in inspect(db.engine).get_columns("users")
        }
        with db.engine.begin() as connection:
            if "is_admin_account" not in user_columns:
                connection.execute(
                    text(
                        "ALTER TABLE users ADD COLUMN is_admin_account "
                        "BOOLEAN NOT NULL DEFAULT 0"
                    )
                )
            if "is_blocked" not in user_columns:
                connection.execute(
                    text("ALTER TABLE users ADD COLUMN is_blocked BOOLEAN NOT NULL DEFAULT 0")
                )
            if "driver_verified" not in user_columns:
                connection.execute(
                    text("ALTER TABLE users ADD COLUMN driver_verified BOOLEAN NOT NULL DEFAULT 0")
                )
            if "driver_verification_requested" not in user_columns:
                connection.execute(
                    text(
                        "ALTER TABLE users ADD COLUMN driver_verification_requested "
                        "BOOLEAN NOT NULL DEFAULT 0"
                    )
                )
            if "driver_verification_status" not in user_columns:
                connection.execute(
                    text(
                        "ALTER TABLE users ADD COLUMN driver_verification_status "
                        "VARCHAR(20) NOT NULL DEFAULT 'unverified'"
                    )
                )
                connection.execute(
                    text(
                        "UPDATE users SET driver_verification_status = CASE "
                        "WHEN driver_verified = 1 THEN 'approved' "
                        "WHEN driver_verification_requested = 1 THEN 'pending' "
                        "ELSE 'unverified' END"
                    )
                )
            if "driver_rejection_reason" not in user_columns:
                connection.execute(
                    text("ALTER TABLE users ADD COLUMN driver_rejection_reason VARCHAR(255)")
                )
            if "driver_verified_at" not in user_columns:
                connection.execute(
                    text("ALTER TABLE users ADD COLUMN driver_verified_at DATETIME")
                )
        _migrate_sqlite_admin_role()

    return app
