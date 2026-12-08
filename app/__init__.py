from flask import Flask, flash, jsonify, redirect, render_template, request, url_for
from flask_login import current_user
from sqlalchemy import inspect, text

from app.extensions import csrf, db, login_manager
from app.models import Message, Notification
from config import Config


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
        if current_user.is_authenticated or request.endpoint == "static":
            return None
        if request.endpoint and request.endpoint.startswith("auth."):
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
        return {
            "unread_messages_count": unread_messages,
            "unread_notifications_count": unread_notifications,
        }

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

    return app
