from functools import wraps

from flask import abort, flash, jsonify, redirect, request, url_for
from flask_login import current_user, login_required

from app.extensions import db
from app.models import Ride

def _role_required(role):
    def decorator(view):
        @login_required
        @wraps(view)
        def wrapped(*args, **kwargs):
            can_use_role = (
                current_user.can_drive() if role == "driver" else current_user.can_book()
            )
            permitted = (
                not current_user.is_admin
                and can_use_role
            )
            if not permitted:
                if request.path.startswith("/api/"):
                    return jsonify({"error": "You do not have permission to access this resource."}), 403
                flash(
                    f"This account cannot access {role} features.",
                    "warning",
                )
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
        if not current_user.is_admin:
            message = "Access Denied! You are not authorized to access the Admin Dashboard."
            if request.path.startswith("/api/"):
                return jsonify({"error": message}), 403
            flash(message, "danger")
            return redirect(url_for("rides.dashboard"))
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
