from datetime import datetime

from flask import Blueprint, abort, flash, redirect, render_template, request, session, url_for
from flask_login import current_user, login_required

from app.extensions import db
from app.models import AdminRideRemoval, Booking, Cancellation, SupportComplaint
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


@bookings_bp.route("/bookings/<int:booking_id>/report-issue", methods=["GET", "POST"])
@login_required
def report_booking_issue(booking_id: int):
    booking = db.session.get(Booking, booking_id)
    if booking is None:
        abort(404)

    ride = booking.ride
    if current_user.id == booking.passenger_id:
        reported_user = ride.driver
    elif current_user.id == ride.driver_id:
        reported_user = booking.passenger
    else:
        abort(403)

    category_options = (
        ("user_conduct", "Participant conduct"),
        ("ride_safety", "Ride or safety concern"),
        ("payment_issue", "Payment issue"),
        ("other", "Other"),
    )
    categories = {key for key, _label in category_options}

    if request.method == "POST":
        category = (request.form.get("category") or "").strip()
        description = (request.form.get("description") or "").strip()
        if category not in categories:
            flash("Choose a valid report category.", "danger")
            return render_template(
                "booking_complaint.html",
                booking=booking,
                reported_user=reported_user,
                category_options=category_options,
            ), 400
        if not description or len(description) > 2000:
            flash("Describe the issue in 1 to 2000 characters.", "danger")
            return render_template(
                "booking_complaint.html",
                booking=booking,
                reported_user=reported_user,
                category_options=category_options,
            ), 400

        complaint = SupportComplaint(
            reporter_id=current_user.id,
            reported_user_id=(
                reported_user.id if category in ("user_conduct", "ride_safety") else None
            ),
            booking_id=booking.id,
            ride_id=ride.id,
            category=category,
            description=description,
        )
        db.session.add(complaint)
        db.session.commit()
        flash("Your report has been sent to the RideLink support team.", "success")
        return redirect(url_for("messages.chat", booking_id=booking.id))

    return render_template(
        "booking_complaint.html",
        booking=booking,
        reported_user=reported_user,
        category_options=category_options,
    )


@bookings_bp.route("/rides/<int:ride_id>/book", methods=["POST"])
@passenger_required
def book_ride(ride_id: int):
    seats = request.form.get("seats_booked", type=int) or 1
    payment_method = (request.form.get("payment_method") or "").strip().lower()
    if payment_method not in ("cash", "upi"):
        flash("Choose cash or UPI before confirming your booking.", "danger")
        return redirect(url_for("rides.ride_detail", ride_id=ride_id))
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
        session["success_popup"] = {
            "title": "Booking Confirmed!",
            "message": (
                f"Booking confirmed for {booking.seats_booked} seat(s) on "
                f"{booking.ride.source_name} \u2192 {booking.ride.destination_name}. "
                f"Total: \u20b9{booking.total_price:.2f} ({booking.payment_method.upper()})."
            ),
            "action_url": url_for("rides.my_rides"),
            "action_label": "View My Bookings",
        }
        if booking.payment_method == "upi":
            return redirect(url_for("payments.payment_page", booking_id=booking.id))
        return redirect(url_for("rides.ride_detail", ride_id=ride_id))
    except BookingError as exc:
        flash(str(exc), "danger")
        return redirect(url_for("rides.ride_detail", ride_id=ride_id))


@bookings_bp.route("/bookings/<int:booking_id>/cancel", methods=["POST"])
@passenger_required
def cancel_booking(booking_id: int):
    reason = (request.form.get("reason") or "").strip()
    wants_json = request.accept_mimetypes.best == "application/json"
    try:
        cancellation = cancel_booking_by_passenger(
            booking_id=booking_id, passenger=current_user, reason=reason
        )
        if wants_json:
            return {
                "message": "Your booking has been cancelled and the reserved seat is available again.",
                "status": "cancelled",
                "alternative_url": url_for(
                    "bookings.alternative_rides", cancellation_id=cancellation.id
                )
                if cancellation.alternative_status
                in ("pending_selection", "none_available")
                else None,
            }
        flash(
            "Booking cancelled and seat(s) released. Review recommended alternative rides below.",
            "info",
        )
        return redirect(
            url_for("bookings.alternative_rides", cancellation_id=cancellation.id)
        )
    except CancellationError as exc:
        if wants_json:
            return {"error": str(exc)}, 400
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


@bookings_bp.route("/admin-alternatives/<int:removal_id>")
@passenger_required
def admin_alternative_rides(removal_id: int):
    removal = db.session.get(AdminRideRemoval, removal_id)
    if removal is None:
        abort(404)
    if removal.passenger_id != current_user.id:
        abort(403)

    alternatives = []
    if removal.alternative_status not in ("confirmed", "declined"):
        alternatives = find_alternative_rides(
            original_ride=removal.ride,
            seats_needed=removal.seats_released,
            passenger_id=current_user.id,
        )

    return render_template(
        "alternative_rides.html",
        cancellation=removal,
        alternatives=alternatives,
        admin_removal=True,
    )


@bookings_bp.route(
    "/admin-alternatives/<int:removal_id>/confirm", methods=["POST"]
)
@passenger_required
def confirm_admin_alternative(removal_id: int):
    removal = db.session.get(AdminRideRemoval, removal_id)
    if removal is None:
        abort(404)
    if removal.passenger_id != current_user.id:
        abort(403)
    if removal.alternative_status != "pending_selection":
        flash("This alternative ride request is no longer available.", "warning")
        return redirect(
            url_for("bookings.admin_alternative_rides", removal_id=removal.id)
        )

    target_ride_id = request.form.get("target_ride_id", type=int)
    payment_method = (request.form.get("payment_method") or "").strip().lower()
    if not target_ride_id:
        flash("Please choose an alternative ride to confirm.", "danger")
        return redirect(
            url_for("bookings.admin_alternative_rides", removal_id=removal.id)
        )
    if payment_method not in ("cash", "upi"):
        flash("Choose cash or UPI before confirming your booking.", "danger")
        return redirect(
            url_for("bookings.admin_alternative_rides", removal_id=removal.id)
        )

    alternatives = find_alternative_rides(
        original_ride=removal.ride,
        seats_needed=removal.seats_released,
        passenger_id=current_user.id,
    )
    if target_ride_id not in {item["ride"].id for item in alternatives}:
        flash("That ride is no longer a recommended alternative. Please review the list again.", "danger")
        return redirect(
            url_for("bookings.admin_alternative_rides", removal_id=removal.id)
        )

    try:
        replacement = create_booking(
            ride_id=target_ride_id,
            passenger=current_user,
            seats_requested=removal.seats_released,
            payment_method=payment_method,
        )
    except BookingError as exc:
        flash(str(exc), "danger")
        return redirect(
            url_for("bookings.admin_alternative_rides", removal_id=removal.id)
        )

    removal.alternative_status = "confirmed"
    removal.replacement_booking_id = replacement.id
    db.session.commit()
    flash("Alternative ride confirmed and booked!", "success")
    if replacement.payment_method == "upi":
        return redirect(
            url_for("payments.payment_page", booking_id=replacement.id)
        )
    return redirect(url_for("rides.ride_detail", ride_id=replacement.ride_id))


@bookings_bp.route(
    "/admin-alternatives/<int:removal_id>/decline", methods=["POST"]
)
@passenger_required
def decline_admin_alternative(removal_id: int):
    removal = db.session.get(AdminRideRemoval, removal_id)
    if removal is None:
        abort(404)
    if removal.passenger_id != current_user.id:
        abort(403)
    if removal.alternative_status != "confirmed":
        removal.alternative_status = "declined"
        db.session.commit()
        flash("Alternative ride recommendations dismissed.", "info")
    return redirect(url_for("rides.my_rides"))


@bookings_bp.route("/alternatives/<int:cancellation_id>/confirm", methods=["POST"])
@passenger_required
def confirm_alternative(cancellation_id: int):
    target_ride_id = request.form.get("target_ride_id", type=int)
    if not target_ride_id:
        flash("Please choose an alternative ride to confirm.", "danger")
        return redirect(
            url_for("bookings.alternative_rides", cancellation_id=cancellation_id)
        )
    payment_method = (request.form.get("payment_method") or "").strip().lower()
    if payment_method not in ("cash", "upi"):
        flash("Choose cash or UPI before confirming your booking.", "danger")
        return redirect(
            url_for("bookings.alternative_rides", cancellation_id=cancellation_id)
        )

    try:
        new_booking = confirm_alternative_ride(
            cancellation_id=cancellation_id,
            target_ride_id=target_ride_id,
            passenger=current_user,
            payment_method=payment_method,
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
