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
            user_role = current_user.role
            permitted = user_role == role or user_role == "both"
            if not permitted:
                if request.path.startswith("/api/"):
                    return jsonify({"error": "You do not have permission to access this resource."}), 403
                flash("That page is not available for your account role.", "warning")
                return redirect(url_for("rides.dashboard"))
            return view(*args, **kwargs)

        return wrapped

    return decorator


passenger_required = _role_required("passenger")
driver_required = _role_required("driver")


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
