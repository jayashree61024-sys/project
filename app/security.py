from functools import wraps

from flask import abort, flash, jsonify, redirect, request, session, url_for
from flask_login import current_user, login_required

from app.extensions import db
from app.models import Ride


def current_operating_mode() -> str | None:
    if not current_user.is_authenticated or current_user.is_admin_account:
        return None
    mode = session.get("operating_mode")
    if mode in ("passenger", "driver"):
        return mode
    return "driver" if current_user.role == "driver" else "passenger"


def _role_required(role):
    def decorator(view):
        @login_required
        @wraps(view)
        def wrapped(*args, **kwargs):
            can_use_role = (
                current_user.can_drive() if role == "driver" else current_user.can_book()
            )
            permitted = (
                not current_user.is_admin_account
                and can_use_role
                and current_operating_mode() == role
            )
            if not permitted:
                if request.path.startswith("/api/"):
                    return jsonify({"error": "You do not have permission to access this resource."}), 403
                if role == "driver":
                    message = "Switch to Driver Mode to access driver features."
                else:
                    message = "Switch to Passenger Mode to access passenger features."
                flash(message, "warning")
                return redirect(url_for("rides.dashboard"))
            return view(*args, **kwargs)

        return wrapped

    return decorator


passenger_required = _role_required("passenger")
driver_required = _role_required("driver")


def admin_required(view):
    @login_required
    @wraps(view)
    def wrapped(*args, **kwargs):
        if not current_user.is_admin_account:
            abort(403)
        return view(*args, **kwargs)

    return wrapped


def ride_owner_required(view):
    @login_required
    @wraps(view)
    def wrapped(ride_id, *args, **kwargs):
        ride = db.session.get(Ride, ride_id)
        if ride is None:
            abort(404)
        if ride.driver_id != current_user.id:
            if request.path.startswith("/api/"):
                return jsonify({"error": "You do not have permission to manage this ride."}), 403
            abort(403)
        return view(ride_id, *args, **kwargs)

    return wrapped
