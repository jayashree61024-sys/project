from datetime import datetime

from flask import Blueprint, abort, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required

from app.extensions import db
from app.models import Cancellation
from app.services.booking_service import BookingError, create_booking
from app.services.cancellation_service import (
    CancellationError,
    cancel_booking_by_passenger,
    cancel_ride_by_driver,
    confirm_alternative_ride,
    find_alternative_rides,
)
from app.security import driver_required, passenger_required, ride_owner_required

bookings_bp = Blueprint("bookings", __name__)


@bookings_bp.route("/rides/<int:ride_id>/book", methods=["POST"])
@passenger_required
def book_ride(ride_id: int):
    seats = request.form.get("seats_booked", type=int) or 1
    payment_method = request.form.get("payment_method", "cash")
    requested_travel_date = None
    requested_date_value = (request.form.get("requested_travel_date") or "").strip()
    if requested_date_value:
        try:
            requested_travel_date = datetime.strptime(
                requested_date_value, "%Y-%m-%d"
            ).date()
        except ValueError:
            flash("Choose a valid travel date and search for rides again.", "danger")
            return redirect(url_for("rides.ride_detail", ride_id=ride_id))

    try:
        booking = create_booking(
            ride_id=ride_id,
            passenger=current_user,
            seats_requested=seats,
            payment_method=payment_method,
            pickup_latitude=request.form.get("pickup_lat", type=float),
            pickup_longitude=request.form.get("pickup_lng", type=float),
            dropoff_latitude=request.form.get("dropoff_lat", type=float),
            dropoff_longitude=request.form.get("dropoff_lng", type=float),
            requested_travel_date=requested_travel_date,
        )
        flash(
            f"Booking confirmed for {booking.seats_booked} seat(s)!",
            "success",
        )
        if booking.payment_method == "upi":
            return redirect(url_for("payments.payment_page", booking_id=booking.id))
        return redirect(url_for("rides.ride_detail", ride_id=ride_id))
    except BookingError as exc:
        flash(str(exc), "danger")
        return redirect(url_for("rides.ride_detail", ride_id=ride_id))


@bookings_bp.route("/bookings/<int:booking_id>/cancel", methods=["POST"])
@passenger_required
def cancel_booking(booking_id: int):
    reason = request.form.get("reason", "")
    try:
        cancellation = cancel_booking_by_passenger(
            booking_id=booking_id, passenger=current_user, reason=reason
        )
        flash(
            "Booking cancelled and seat(s) released. Review recommended alternative rides below.",
            "info",
        )
        return redirect(
            url_for("bookings.alternative_rides", cancellation_id=cancellation.id)
        )
    except CancellationError as exc:
        flash(str(exc), "danger")
        return redirect(url_for("rides.my_rides"))


@bookings_bp.route("/rides/<int:ride_id>/cancel", methods=["POST"])
@driver_required
@ride_owner_required
def cancel_ride(ride_id: int):
    reason = request.form.get("reason", "")
    try:
        cancellations = cancel_ride_by_driver(
            ride_id=ride_id, driver=current_user, reason=reason
        )
        flash(
            f"Ride cancelled. {len(cancellations)} affected passenger(s) were notified with alternative ride recommendations.",
            "info",
        )
    except CancellationError as exc:
        flash(str(exc), "danger")
    return redirect(url_for("rides.my_rides"))


@bookings_bp.route("/alternatives/<int:cancellation_id>")
@passenger_required
def alternative_rides(cancellation_id: int):
    cancellation = db.session.get(Cancellation, cancellation_id)
    if cancellation is None:
        abort(404)
    if cancellation.passenger_id != current_user.id:
        abort(403)

    alternatives = []
    if cancellation.alternative_status not in ("confirmed", "declined"):
        alternatives = find_alternative_rides(
            original_ride=cancellation.ride,
            seats_needed=cancellation.seats_released,
            passenger_id=current_user.id,
        )

    return render_template(
        "alternative_rides.html",
        cancellation=cancellation,
        alternatives=alternatives,
    )


@bookings_bp.route("/alternatives/<int:cancellation_id>/confirm", methods=["POST"])
@passenger_required
def confirm_alternative(cancellation_id: int):
    target_ride_id = request.form.get("target_ride_id", type=int)
    if not target_ride_id:
        flash("Please choose an alternative ride to confirm.", "danger")
        return redirect(
            url_for("bookings.alternative_rides", cancellation_id=cancellation_id)
        )

    try:
        new_booking = confirm_alternative_ride(
            cancellation_id=cancellation_id,
            target_ride_id=target_ride_id,
            passenger=current_user,
            payment_method=request.form.get("payment_method", "cash"),
        )
        if new_booking.payment_method == "upi":
            flash("Alternative ride booked. Complete your UPI payment.", "success")
            return redirect(
                url_for("payments.payment_page", booking_id=new_booking.id)
            )
        flash("Alternative ride confirmed and booked!", "success")
        return redirect(url_for("rides.ride_detail", ride_id=new_booking.ride_id))
    except CancellationError as exc:
        flash(str(exc), "danger")
        return redirect(
            url_for("bookings.alternative_rides", cancellation_id=cancellation_id)
        )


@bookings_bp.route("/alternatives/<int:cancellation_id>/decline", methods=["POST"])
@passenger_required
def decline_alternative(cancellation_id: int):
    cancellation = db.session.get(Cancellation, cancellation_id)
    if cancellation is None:
        abort(404)
    if cancellation.passenger_id != current_user.id:
        abort(403)

    if cancellation.alternative_status != "confirmed":
        cancellation.alternative_status = "declined"
        db.session.commit()
        flash("Alternative ride recommendations dismissed.", "info")

    return redirect(url_for("rides.my_rides"))
