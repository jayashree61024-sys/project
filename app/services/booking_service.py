from datetime import date, datetime
from decimal import Decimal
from flask import current_app
from sqlalchemy import and_, or_, update
from sqlalchemy.exc import IntegrityError

from app.extensions import db
from app.models import Booking, Notification, Payment, Ride, User
from app.services.maps_service import haversine_km
from app.services.route_matching_service import match_ride_segment


class BookingError(ValueError):
    """Domain error raised when a booking operation violates business rules."""


def create_booking(
    ride_id: int,
    passenger: User,
    seats_requested: int,
    rebooked_from_cancellation_id: int | None = None,
    payment_method: str = "cash",
    pickup_latitude: float | None = None,
    pickup_longitude: float | None = None,
    dropoff_latitude: float | None = None,
    dropoff_longitude: float | None = None,
    requested_travel_date: date | None = None,
) -> Booking:
    """Atomically reserve seats on a scheduled ride and notify the driver.

    Prevents overbooking, self-booking by the ride's driver, and duplicate active
    bookings by the same passenger on the same ride.
    """
    if not passenger.can_book():
        raise BookingError("Your account role does not permit booking rides.")

    if seats_requested < 1:
        raise BookingError("You must book at least 1 seat.")

    payment_method = (payment_method or "").strip().lower()
    if payment_method not in ("cash", "upi"):
        raise BookingError("Choose cash or UPI as your payment method.")

    ride = db.session.get(Ride, ride_id)
    if ride is None:
        raise BookingError("Ride not found.")

    if ride.driver_id == passenger.id:
        raise BookingError("Drivers cannot book seats on their own ride.")

    if ride.status != "scheduled" or ride.started_at is not None:
        raise BookingError("Only scheduled rides can be booked.")
    if requested_travel_date is not None and ride.travel_date != requested_travel_date:
        raise BookingError("This ride's travel date changed. Search for rides again.")
    booking_time = datetime.now()
    if datetime.combine(ride.travel_date, ride.departure_time) <= booking_time:
        raise BookingError("This ride has already departed and is no longer available for booking.")

    provided_coordinates = (
        pickup_latitude,
        pickup_longitude,
        dropoff_latitude,
        dropoff_longitude,
    )
    if all(value is None for value in provided_coordinates):
        pickup_latitude = ride.source_lat
        pickup_longitude = ride.source_lng
        dropoff_latitude = ride.destination_lat
        dropoff_longitude = ride.destination_lng
    elif any(value is None for value in provided_coordinates):
        raise BookingError("Valid pickup and drop-off coordinates are required.")

    route_match = match_ride_segment(
        ride,
        pickup_latitude,
        pickup_longitude,
        dropoff_latitude,
        dropoff_longitude,
        max_pickup_detour_km=current_app.config[
            "RIDE_MATCH_MAX_PICKUP_DETOUR_KM"
        ],
        max_dropoff_detour_km=current_app.config[
            "RIDE_MATCH_MAX_DROPOFF_DETOUR_KM"
        ],
    )
    is_exact_full_ride = (
        not ride.encoded_polyline
        and haversine_km(
            pickup_latitude,
            pickup_longitude,
            ride.source_lat,
            ride.source_lng,
        ) <= 0.05
        and haversine_km(
            dropoff_latitude,
            dropoff_longitude,
            ride.destination_lat,
            ride.destination_lng,
        ) <= 0.05
    )
    if route_match is None and not is_exact_full_ride:
        raise BookingError(
            "This ride's saved route cannot accommodate the selected pickup and drop-off."
        )

    existing = Booking.query.filter_by(
        ride_id=ride_id, passenger_id=passenger.id, status="confirmed"
    ).first()
    if existing is not None:
        raise BookingError("You already have a confirmed booking on this ride.")

    booking_time = datetime.now()
    if datetime.combine(ride.travel_date, ride.departure_time) <= booking_time:
        raise BookingError("This ride has already departed and is no longer available for booking.")

    # Atomic conditional update prevents race-condition overbooking
    booking_conditions = [
        Ride.id == ride_id,
        Ride.status == "scheduled",
        Ride.started_at.is_(None),
        Ride.available_seats >= seats_requested,
        or_(
            Ride.travel_date > booking_time.date(),
            and_(
                Ride.travel_date == booking_time.date(),
                Ride.departure_time > booking_time.time(),
            ),
        ),
    ]
    if requested_travel_date is not None:
        booking_conditions.append(Ride.travel_date == requested_travel_date)
    stmt = (
        update(Ride)
        .where(*booking_conditions)
        .values(available_seats=Ride.available_seats - seats_requested)
    )
    result = db.session.execute(stmt)
    if result.rowcount == 0:
        db.session.rollback()
        latest_ride = db.session.get(Ride, ride_id)
        if latest_ride is None:
            raise BookingError("Ride not found.")
        if latest_ride.status != "scheduled" or latest_ride.started_at is not None:
            raise BookingError("This ride is no longer available for booking.")
        if datetime.combine(
            latest_ride.travel_date, latest_ride.departure_time
        ) <= datetime.now():
            raise BookingError(
                "This ride has already departed and is no longer available for booking."
            )
        if (
            requested_travel_date is not None
            and latest_ride.travel_date != requested_travel_date
        ):
            raise BookingError("This ride's travel date changed. Search for rides again.")
        if latest_ride.available_seats < seats_requested:
            raise BookingError("Not enough available seats for this ride.")
        raise BookingError("This ride changed while you were booking. Please search again.")

    total_price = (Decimal(str(ride.price_per_seat)) * Decimal(seats_requested)).quantize(
        Decimal("0.01")
    )

    booking = Booking(
        ride_id=ride_id,
        passenger_id=passenger.id,
        seats_booked=seats_requested,
        total_price=total_price,
        payment_method=payment_method,
        status="confirmed",
        rebooked_from_cancellation_id=rebooked_from_cancellation_id,
    )
    db.session.add(booking)
    db.session.flush()

    db.session.add(
        Payment(
            booking_id=booking.id,
            passenger_id=passenger.id,
            driver_id=ride.driver_id,
            amount=total_price,
            payment_method=payment_method,
            payment_status="pending",
        )
    )

    db.session.add(
        Notification(
            user_id=ride.driver_id,
            notification_type="booking_created",
            title="New Ride Booking",
            message=(
                f"{passenger.full_name} booked {seats_requested} seat(s) for "
                f"{ride.source_name} -> {ride.destination_name} on {ride.travel_date}."
            ),
            related_ride_id=ride.id,
            related_booking_id=booking.id,
            action_url=f"/chat/{booking.id}",
        )
    )

    try:
        db.session.commit()
    except IntegrityError as exc:
        db.session.rollback()
        raise BookingError(
            "You already have a confirmed booking on this ride."
        ) from exc
    return booking
