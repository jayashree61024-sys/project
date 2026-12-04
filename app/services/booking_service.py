from decimal import Decimal
from sqlalchemy import update

from app.extensions import db
from app.models import Booking, Notification, Payment, Ride, User


class BookingError(ValueError):
    """Domain error raised when a booking operation violates business rules."""


def create_booking(
    ride_id: int,
    passenger: User,
    seats_requested: int,
    rebooked_from_cancellation_id: int | None = None,
    payment_method: str = "cash",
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

    if ride.status != "scheduled":
        raise BookingError("Only scheduled rides can be booked.")

    existing = Booking.query.filter_by(
        ride_id=ride_id, passenger_id=passenger.id, status="confirmed"
    ).first()
    if existing is not None:
        raise BookingError("You already have a confirmed booking on this ride.")

    # Atomic conditional update prevents race-condition overbooking
    stmt = (
        update(Ride)
        .where(
            Ride.id == ride_id,
            Ride.status == "scheduled",
            Ride.available_seats >= seats_requested,
        )
        .values(available_seats=Ride.available_seats - seats_requested)
    )
    result = db.session.execute(stmt)
    if result.rowcount == 0:
        db.session.rollback()
        raise BookingError("Not enough available seats for this ride.")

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

    db.session.commit()
    return booking
