from flask import Blueprint, abort, flash, jsonify, redirect, render_template, request, url_for
from flask_login import current_user, login_required

from app.extensions import db
from app.models import Ride
from app.services.tracking_service import (
    TrackingError,
    can_view_ride_tracking,
    get_latest_driver_location,
    record_driver_location,
    set_driver_tracking_consent,
)
from app.security import driver_required, ride_owner_required

tracking_bp = Blueprint("tracking", __name__)


@tracking_bp.route("/tracking/<int:ride_id>")
@login_required
def live_tracking_page(ride_id: int):
    ride = db.session.get(Ride, ride_id)
    if ride is None:
        abort(404)
    if not can_view_ride_tracking(ride, current_user.id):
        abort(403)

    is_driver = ride.driver_id == current_user.id
    return render_template("live_tracking.html", ride=ride, is_driver=is_driver)


@tracking_bp.route("/tracking/start/<int:ride_id>", methods=["POST"])
@driver_required
@ride_owner_required
def start_tracking_from_dashboard(ride_id: int):
    if request.form.get("consent") != "yes":
        flash("Please confirm consent before sharing your location.", "warning")
        return redirect(url_for("rides.my_rides"))

    try:
        set_driver_tracking_consent(ride_id, current_user.id, True)
        flash("Live tracking started. Your browser may ask for location permission.", "success")
    except TrackingError as exc:
        flash(str(exc), "danger")
        return redirect(url_for("rides.my_rides"))
    return redirect(url_for("tracking.live_tracking_page", ride_id=ride_id))


@tracking_bp.route("/tracking/stop/<int:ride_id>", methods=["POST"])
@driver_required
@ride_owner_required
def stop_tracking_from_dashboard(ride_id: int):
    try:
        set_driver_tracking_consent(ride_id, current_user.id, False)
        flash("Live tracking stopped and the saved location was cleared.", "info")
    except TrackingError as exc:
        flash(str(exc), "danger")
    return redirect(url_for("rides.my_rides"))


@tracking_bp.route("/api/tracking/<int:ride_id>/consent", methods=["POST"])
@driver_required
def toggle_tracking_consent(ride_id: int):
    payload = request.get_json(silent=True) or request.form
    raw_enable = payload.get("enable")
    if isinstance(raw_enable, bool):
        enable = raw_enable
    elif isinstance(raw_enable, str):
        enable = raw_enable.lower() in ("true", "1", "yes", "on")
    else:
        enable = False

    try:
        ride = set_driver_tracking_consent(ride_id, current_user.id, enable)
        return jsonify(
            {
                "ride_id": ride.id,
                "ride_status": ride.status,
                "is_tracking_enabled": ride.is_tracking_enabled,
                "tracking_has_been_enabled": ride.tracking_consent_at is not None,
            }
        )
    except TrackingError as exc:
        status_code = 403 if "only the ride driver" in str(exc).lower() else 400
        return jsonify({"error": str(exc)}), status_code


@tracking_bp.route("/api/tracking/<int:ride_id>/location", methods=["POST"])
@driver_required
def push_driver_location(ride_id: int):
    payload = request.get_json(silent=True) or {}
    latitude = payload.get("latitude")
    longitude = payload.get("longitude")
    accuracy = payload.get("accuracy")
    heading = payload.get("heading")
    speed = payload.get("speed")

    try:
        loc = record_driver_location(
            ride_id=ride_id,
            driver_id=current_user.id,
            latitude=latitude,
            longitude=longitude,
            accuracy_meters=accuracy,
            heading=heading,
            speed_mps=speed,
        )
        return (
            jsonify(
                {
                    "status": "recorded",
                    "location": {
                        "latitude": loc.latitude,
                        "longitude": loc.longitude,
                        "recorded_at": loc.recorded_at.isoformat(),
                        "display_time": loc.recorded_at.strftime("%H:%M:%S UTC"),
                    },
                }
            ),
            201,
        )
    except TrackingError as exc:
        msg = str(exc).lower()
        status_code = 403 if "only the ride driver" in msg else 400
        return jsonify({"error": str(exc)}), status_code


@tracking_bp.route("/api/tracking/<int:ride_id>/location", methods=["GET"])
@login_required
def fetch_driver_location(ride_id: int):
    try:
        data = get_latest_driver_location(ride_id, current_user.id)
        return jsonify(data)
    except TrackingError as exc:
        msg = str(exc).lower()
        if "not found" in msg:
            status_code = 404
        elif "authorized" in msg:
            status_code = 403
        else:
            status_code = 400
        return jsonify({"error": str(exc)}), status_code
