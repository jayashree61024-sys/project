def register_blueprints(app):
    """Register all application blueprints."""
    from app.routes.auth import auth_bp
    from app.routes.admin import admin_bp
    from app.routes.bookings import bookings_bp
    from app.routes.environmental import env_bp
    from app.routes.messages import messages_bp
    from app.routes.notifications import notifications_bp
    from app.routes.payments import payments_bp
    from app.routes.rides import rides_bp
    from app.routes.tracking import tracking_bp

    app.register_blueprint(auth_bp)
    app.register_blueprint(admin_bp)
    app.register_blueprint(rides_bp)
    app.register_blueprint(bookings_bp)
    app.register_blueprint(messages_bp)
    app.register_blueprint(notifications_bp)
    app.register_blueprint(env_bp)
    app.register_blueprint(tracking_bp)
    app.register_blueprint(payments_bp)
