from datetime import datetime, timedelta
from flask import current_app
from sqlalchemy import update

from app.extensions import db
from app.models import Booking, Cancellation, Notification, Ride, User
from app.services.booking_service import BookingError, create_booking
from app.services.maps_service import (
    angular_difference_deg,
    haversine_km,
    initial_bearing_deg,
)
from app.services.route_matching_service import match_ride_segment
from app.services.tracking_service import stop_ride_tracking


class CancellationError(ValueError):
    """Domain error raised when a cancellation or alternative action is invalid."""


def find_alternative_rides(
    original_ride: Ride,
    seats_needed: int,
    passenger_id: int,
) -> list[dict]:
    """Search and rank suitable alternative scheduled rides for a cancelled booking.

    Evaluates source, destination, route similarity, travel date, departure time,
    available seats, and price. Never automatically books a ride.
    """
    max_radius_km = float(current_app.config.get("ALT_RIDE_MAX_RADIUS_KM", 25.0))
    date_window = int(current_app.config.get("ALT_RIDE_DATE_WINDOW_DAYS", 7))

    min_date = original_ride.travel_date - timedelta(days=date_window)
    max_date = original_ride.travel_date + timedelta(days=date_window)

    # Exclude rides where the passenger already holds a confirmed booking
    existing_ride_ids = {
        row[0]
        for row in db.session.query(Booking.ride_id)
        .filter(Booking.passenger_id == passenger_id, Booking.status == "confirmed")
        .all()
    }

    candidates = (
        Ride.query.filter(
            Ride.id != original_ride.id,
            Ride.driver_id != passenger_id,
            Ride.status == "scheduled",
            Ride.started_at.is_(None),
            Ride.available_seats >= seats_needed,
            Ride.travel_date >= min_date,
            Ride.travel_date <= max_date,
        )
        .order_by(Ride.travel_date.asc(), Ride.departure_time.asc())
        .all()
    )

    orig_bearing = initial_bearing_deg(
        original_ride.source_lat,
        original_ride.source_lng,
        original_ride.destination_lat,
        original_ride.destination_lng,
    )
    orig_dt = datetime.combine(original_ride.travel_date, original_ride.departure_time)
    orig_price = float(original_ride.price_per_seat)

    ranked: list[dict] = []
    for ride in candidates:
        if ride.id in existing_ride_ids:
            continue
        src_dist = haversine_km(
            original_ride.source_lat,
            original_ride.source_lng,
            ride.source_lat,
            ride.source_lng,
        )
        dst_dist = haversine_km(
            original_ride.destination_lat,
            original_ride.destination_lng,
            ride.destination_lat,
            ride.destination_lng,
        )
        endpoint_match = (
            src_dist <= max_radius_km and dst_dist <= max_radius_km
        )
        route_segment_match = match_ride_segment(
            ride,
            original_ride.source_lat,
            original_ride.source_lng,
            original_ride.destination_lat,
            original_ride.destination_lng,
            max_pickup_detour_km=max_radius_km,
            max_dropoff_detour_km=max_radius_km,
        )
        if not endpoint_match and route_segment_match is None:
            continue

        cand_bearing = initial_bearing_deg(
            ride.source_lat, ride.source_lng, ride.destination_lat, ride.destination_lng
        )
        bearing_diff = angular_difference_deg(orig_bearing, cand_bearing)

        # Route similarity score [0..1]: proximity of endpoints + directional alignment
        endpoint_score = max(
            0.0, 1.0 - ((src_dist + dst_dist) / (2.0 * max_radius_km))
        )
        direction_score = max(0.0, 1.0 - (bearing_diff / 90.0))
        route_similarity_pct = round((0.7 * endpoint_score + 0.3 * direction_score) * 100, 1)

        cand_dt = datetime.combine(ride.travel_date, ride.departure_time)
        time_diff_minutes = abs(int((cand_dt - orig_dt).total_seconds() // 60))
        date_score = 1.0 if ride.travel_date == original_ride.travel_date else 0.5
        time_score = max(0.0, 1.0 - (time_diff_minutes / 720.0))

        cand_price = float(ride.price_per_seat)
        if orig_price > 0:
            price_ratio = cand_price / orig_price
            price_score = 1.0 if price_ratio <= 1.0 else max(0.0, 1.5 - price_ratio)
        else:
            price_score = 1.0 if cand_price == 0 else 0.7

        seats_bonus = min(1.0, ride.available_seats / max(1, seats_needed))

        composite_score = round(
            (
                0.45 * (route_similarity_pct / 100.0)
                + 0.20 * date_score
                + 0.15 * time_score
                + 0.12 * price_score
                + 0.08 * seats_bonus
            )
            * 100.0,
            1,
        )

        ranked.append(
            {
                "ride": ride,
                "score": composite_score,
                "route_similarity_pct": route_similarity_pct,
                "source_offset_km": round(src_dist, 1),
                "destination_offset_km": round(dst_dist, 1),
                "time_diff_minutes": time_diff_minutes,
                "same_day": ride.travel_date == original_ride.travel_date,
            }
        )

    ranked.sort(key=lambda item: (-item["score"], item["time_diff_minutes"]))
    return ranked


def cancel_booking_by_passenger(
    booking_id: int, passenger: User, reason: str = ""
) -> Cancellation:
    """Cancel an eligible booking, release seats atomically, and search alternatives."""
    booking = db.session.get(Booking, booking_id)
    if booking is None:
        raise CancellationError("Booking not found.")

    if booking.passenger_id != passenger.id:
        raise CancellationError("You are not authorized to cancel this booking.")

    if booking.status != "confirmed":
        raise CancellationError("Only confirmed bookings can be cancelled.")

    ride = booking.ride
    if ride.status != "scheduled":
        raise CancellationError("Bookings can only be cancelled for scheduled rides.")
    if datetime.combine(ride.travel_date, ride.departure_time) <= datetime.now():
        raise CancellationError("This booking is no longer eligible for cancellation.")

    clean_reason = (reason or "").strip()
    if len(clean_reason) > 255:
        raise CancellationError("Cancellation reason cannot exceed 255 characters.")
    clean_reason = clean_reason or "Cancelled by passenger"

    booking_update = db.session.execute(
        update(Booking)
        .where(
            Booking.id == booking.id,
            Booking.passenger_id == passenger.id,
            Booking.status == "confirmed",
        )
        .values(status="cancelled")
        .execution_options(synchronize_session=False)
    )
    if booking_update.rowcount != 1:
        db.session.rollback()
        raise CancellationError("This booking has already been cancelled or changed.")

    seat_update = db.session.execute(
        update(Ride)
        .where(
            Ride.id == ride.id,
            Ride.status == "scheduled",
            Ride.available_seats + booking.seats_booked <= Ride.total_seats,
        )
        .values(available_seats=Ride.available_seats + booking.seats_booked)
        .execution_options(synchronize_session=False)
    )
    if seat_update.rowcount != 1:
        db.session.rollback()
        raise CancellationError(
            "The ride changed before the booking could be cancelled. Please try again."
        )

    booking.status = "cancelled"
    if booking.payment and booking.payment.payment_status == "pending":
        booking.payment.payment_status = "cancelled"

    alternatives = find_alternative_rides(ride, booking.seats_booked, passenger.id)
    alt_status = "pending_selection" if alternatives else "none_available"

    cancellation = Cancellation(
        booking_id=booking.id,
        ride_id=ride.id,
        passenger_id=passenger.id,
        cancelled_by_user_id=passenger.id,
        cancelled_by_role="passenger",
        seats_released=booking.seats_booked,
        reason=clean_reason,
        alternative_status=alt_status,
    )
    db.session.add(cancellation)
    db.session.flush()

    # Notify driver about released seats
    db.session.add(
        Notification(
            user_id=ride.driver_id,
            notification_type="booking_cancelled",
            title="Passenger Cancelled Booking",
            message=(
                f"{passenger.full_name} cancelled {booking.seats_booked} seat(s) on "
                f"{ride.source_name} -> {ride.destination_name} ({ride.travel_date}). "
                f"Seats have been automatically released. Reason: {clean_reason}."
            ),
            related_ride_id=ride.id,
            related_booking_id=booking.id,
            action_url=f"/rides/{ride.id}",
        )
    )

    # Notify passenger with alternative ride link if available
    alt_msg = (
        f"Your booking for {ride.source_name} -> {ride.destination_name} was cancelled. "
        + (
            f"{len(alternatives)} alternative ride(s) are available for your confirmation."
            if alternatives
            else "No matching alternative rides were found right now."
        )
    )
    db.session.add(
        Notification(
            user_id=passenger.id,
            notification_type="alternative_available"
            if alternatives
            else "booking_cancelled",
            title="Booking Cancelled & Alternatives Checked",
            message=alt_msg,
            related_ride_id=ride.id,
            related_booking_id=booking.id,
            action_url=f"/alternatives/{cancellation.id}",
        )
    )

    db.session.commit()
    return cancellation


def cancel_ride_by_driver(
    ride_id: int, driver: User, reason: str = ""
) -> list[Cancellation]:
    """Cancel a ride as its driver, release all bookings, and notify affected passengers."""
    ride = db.session.get(Ride, ride_id)
    if ride is None:
        raise CancellationError("Ride not found.")

    if ride.driver_id != driver.id:
        raise CancellationError("Only the ride driver can cancel this ride.")

    if ride.status not in ("scheduled", "active"):
        raise CancellationError("This ride cannot be cancelled in its current status.")

    clean_reason = (reason or "").strip()[:255] or "Cancelled by driver"
    stop_ride_tracking(ride)
    ride.status = "cancelled"

    confirmed_bookings = Booking.query.filter_by(
        ride_id=ride.id, status="confirmed"
    ).all()

    cancellations: list[Cancellation] = []
    for booking in confirmed_bookings:
        booking.status = "cancelled"
        if booking.payment and booking.payment.payment_status == "pending":
            booking.payment.payment_status = "cancelled"
        ride.available_seats = min(
            ride.total_seats, ride.available_seats + booking.seats_booked
        )

        alternatives = find_alternative_rides(
            ride, booking.seats_booked, booking.passenger_id
        )
        alt_status = "pending_selection" if alternatives else "none_available"

        cancellation = Cancellation(
            booking_id=booking.id,
            ride_id=ride.id,
            passenger_id=booking.passenger_id,
            cancelled_by_user_id=driver.id,
            cancelled_by_role="driver",
            seats_released=booking.seats_booked,
            reason=clean_reason,
            alternative_status=alt_status,
        )
        db.session.add(cancellation)
        db.session.flush()
        cancellations.append(cancellation)

        alt_note = (
            f" We found {len(alternatives)} alternative ride(s) for you to review and confirm."
            if alternatives
            else " Check the alternatives page for updates."
        )
        db.session.add(
            Notification(
                user_id=booking.passenger_id,
                notification_type="ride_cancelled",
                title="Ride Cancelled by Driver",
                message=(
                    f"Your ride {ride.source_name} -> {ride.destination_name} on "
                    f"{ride.travel_date} was cancelled by the driver.{alt_note}"
                ),
                related_ride_id=ride.id,
                related_booking_id=booking.id,
                action_url=f"/alternatives/{cancellation.id}",
            )
        )

    db.session.commit()
    return cancellations


def confirm_alternative_ride(
    cancellation_id: int,
    target_ride_id: int,
    passenger: User,
    payment_method: str = "cash",
) -> Booking:
    """Confirm and book a passenger-selected alternative ride after cancellation."""
    cancellation = db.session.get(Cancellation, cancellation_id)
    if cancellation is None:
        raise CancellationError("Cancellation record not found.")

    if cancellation.passenger_id != passenger.id:
        raise CancellationError("You are not authorized to confirm this alternative.")

    if cancellation.alternative_status == "confirmed":
        raise CancellationError("An alternative ride has already been confirmed for this cancellation.")

    try:
        new_booking = create_booking(
            ride_id=target_ride_id,
            passenger=passenger,
            seats_requested=cancellation.seats_released,
            rebooked_from_cancellation_id=cancellation.id,
            payment_method=payment_method,
        )
    except BookingError as exc:
        raise CancellationError(str(exc)) from exc

    cancellation.alternative_status = "confirmed"
    cancellation.replacement_booking_id = new_booking.id
    db.session.commit()
    return new_booking
