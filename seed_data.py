"""Create the small, repeatable RideLink college-demonstration dataset."""

import json
from contextlib import nullcontext
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal

from flask import has_app_context
from sqlalchemy import or_

from app import create_app
from app.extensions import db
from app.models import (
    AdminAction,
    AdminReview,
    AdminRideRemoval,
    Booking,
    Cancellation,
    EnvironmentalStat,
    LoginAttempt,
    Message,
    Notification,
    PasswordResetToken,
    Payment,
    Ride,
    RideLocation,
    SupportComplaint,
    User,
)
from app.services.environmental_service import record_environmental_impact_for_ride


ADMIN_EMAIL = "admin@gmail.com"
ADMIN_PASSWORD = "Admin@123456"
DEMO_PASSWORD = "RideLinkDemo@123"
DEMO_MARKER = "RideLink demo seed v2"

PASSENGERS = [
    ("demo.passenger1@ridelink.test", "Ananya Rao"),
    ("demo.passenger2@ridelink.test", "Rohan Kumar"),
]

DRIVERS = [
    ("demo.driver1@ridelink.test", "Devika Rao", "approved", "Hyundai i20", "KA03MN4101"),
    ("demo.driver2@ridelink.test", "Arjun Menon", "approved", "Maruti Baleno", "KA05PQ6202"),
    ("demo.driver4@ridelink.test", "Karthik Shetty", "pending", "Tata Nexon", "KA51TU8404"),
]
DEMO_USER_EMAILS = {
    ADMIN_EMAIL,
    *(email for email, _ in PASSENGERS),
    *(email for email, *_rest in DRIVERS),
}

LOCATIONS = {
    "electronic_city": ("Electronic City", 12.8452, 77.6602),
    "koramangala": ("Koramangala", 12.9352, 77.6245),
    "majestic": ("Majestic", 12.9767, 77.5713),
    "kssem": ("KSSEM College, Bengaluru", 12.8719, 77.5477),
    "btm": ("BTM Layout", 12.9166, 77.6101),
    "banashankari": ("Banashankari", 12.9255, 77.5468),
    "rajajinagar": ("Rajajinagar", 13.0109, 77.5550),
    "mg_road": ("MG Road", 12.9756, 77.6066),
    "hsr": ("HSR Layout", 12.9116, 77.6389),
    "silk_board": ("Silk Board", 12.9170, 77.6227),
}


def _route(*keys: str) -> str:
    coordinates = [
        [LOCATIONS[key][2], LOCATIONS[key][1]]
        for key in keys
    ]
    return json.dumps(
        {"type": "LineString", "coordinates": coordinates},
        separators=(",", ":"),
    )


def _cleanup_old_records() -> None:
    """Remove demo records exactly, preserving genuine registered users and records."""
    demo_users = User.query.filter(User.email.in_(DEMO_USER_EMAILS)).all()
    demo_user_ids = {user.id for user in demo_users}

    demo_rides = Ride.query.filter(
        or_(
            Ride.notes.like(f"{DEMO_MARKER}:%"),
            Ride.driver_id.in_(demo_user_ids) if demo_user_ids else False,
        )
    ).all()
    demo_ride_ids = {ride.id for ride in demo_rides}

    demo_booking_ids = {
        booking.id
        for booking in Booking.query.filter(
            or_(
                Booking.ride_id.in_(demo_ride_ids) if demo_ride_ids else False,
                Booking.passenger_id.in_(demo_user_ids) if demo_user_ids else False,
            )
        ).all()
    }

    demo_message_ids = {
        message.id
        for message in Message.query.filter(
            or_(
                Message.ride_id.in_(demo_ride_ids) if demo_ride_ids else False,
                Message.booking_id.in_(demo_booking_ids) if demo_booking_ids else False,
                Message.sender_id.in_(demo_user_ids) if demo_user_ids else False,
                Message.recipient_id.in_(demo_user_ids) if demo_user_ids else False,
            )
        ).all()
    }

    # Delete dependants before the records they reference.
    if demo_message_ids:
        db.session.query(AdminReview).filter(
            AdminReview.message_id.in_(demo_message_ids)
        ).delete(synchronize_session=False)
    db.session.query(SupportComplaint).filter(
        or_(
            SupportComplaint.ride_id.in_(demo_ride_ids) if demo_ride_ids else False,
            SupportComplaint.booking_id.in_(demo_booking_ids) if demo_booking_ids else False,
            SupportComplaint.reporter_id.in_(demo_user_ids) if demo_user_ids else False,
            SupportComplaint.reported_user_id.in_(demo_user_ids) if demo_user_ids else False,
        )
    ).delete(synchronize_session=False)
    db.session.query(AdminRideRemoval).filter(
        or_(
            AdminRideRemoval.booking_id.in_(demo_booking_ids) if demo_booking_ids else False,
            AdminRideRemoval.replacement_booking_id.in_(demo_booking_ids)
            if demo_booking_ids else False,
        )
    ).delete(synchronize_session=False)
    db.session.query(Cancellation).filter(
        or_(
            Cancellation.booking_id.in_(demo_booking_ids) if demo_booking_ids else False,
            Cancellation.ride_id.in_(demo_ride_ids) if demo_ride_ids else False,
            Cancellation.passenger_id.in_(demo_user_ids) if demo_user_ids else False,
            Cancellation.cancelled_by_user_id.in_(demo_user_ids) if demo_user_ids else False,
            Cancellation.replacement_booking_id.in_(demo_booking_ids)
            if demo_booking_ids else False,
        )
    ).delete(synchronize_session=False)
    db.session.query(Payment).filter(
        or_(
            Payment.booking_id.in_(demo_booking_ids) if demo_booking_ids else False,
            Payment.passenger_id.in_(demo_user_ids) if demo_user_ids else False,
            Payment.driver_id.in_(demo_user_ids) if demo_user_ids else False,
        )
    ).delete(synchronize_session=False)
    db.session.query(Message).filter(
        or_(
            Message.ride_id.in_(demo_ride_ids) if demo_ride_ids else False,
            Message.booking_id.in_(demo_booking_ids) if demo_booking_ids else False,
            Message.sender_id.in_(demo_user_ids) if demo_user_ids else False,
            Message.recipient_id.in_(demo_user_ids) if demo_user_ids else False,
        )
    ).delete(synchronize_session=False)
    db.session.query(Notification).filter(
        or_(
            Notification.related_ride_id.in_(demo_ride_ids) if demo_ride_ids else False,
            Notification.related_booking_id.in_(demo_booking_ids) if demo_booking_ids else False,
            Notification.user_id.in_(demo_user_ids) if demo_user_ids else False,
        )
    ).delete(synchronize_session=False)
    db.session.query(RideLocation).filter(
        or_(
            RideLocation.ride_id.in_(demo_ride_ids) if demo_ride_ids else False,
            RideLocation.driver_id.in_(demo_user_ids) if demo_user_ids else False,
        )
    ).delete(synchronize_session=False)
    db.session.query(EnvironmentalStat).filter(
        or_(
            EnvironmentalStat.ride_id.in_(demo_ride_ids) if demo_ride_ids else False,
            EnvironmentalStat.user_id.in_(demo_user_ids) if demo_user_ids else False,
        )
    ).delete(synchronize_session=False)

    if demo_ride_ids:
        db.session.query(AdminAction).filter(
            or_(
                (AdminAction.entity_type == "ride")
                & (AdminAction.entity_id.in_(demo_ride_ids)),
                (AdminAction.entity_type == "booking")
                & (AdminAction.entity_id.in_(demo_booking_ids)),
            )
        ).delete(synchronize_session=False)
    db.session.query(Booking).filter(
        or_(
            Booking.ride_id.in_(demo_ride_ids) if demo_ride_ids else False,
            Booking.passenger_id.in_(demo_user_ids) if demo_user_ids else False,
        )
    ).delete(synchronize_session=False)
    db.session.query(Ride).filter(
        or_(
            Ride.id.in_(demo_ride_ids) if demo_ride_ids else False,
        )
    ).delete(synchronize_session=False)

    # Remove demo accounts except the preserved admin account.
    demo_passenger_driver_ids = {
        user_id for user_id in demo_user_ids
        if user_id not in {
            admin.id for admin in User.query.filter(
                User.email == ADMIN_EMAIL
            ).all()
        }
    }
    if demo_passenger_driver_ids:
        db.session.query(PasswordResetToken).filter(
            PasswordResetToken.user_id.in_(demo_passenger_driver_ids)
        ).delete(synchronize_session=False)
        for user in User.query.filter(User.id.in_(demo_passenger_driver_ids)).all():
            db.session.delete(user)

    db.session.query(LoginAttempt).filter(
        LoginAttempt.email.in_(DEMO_USER_EMAILS)
    ).delete(synchronize_session=False)
    db.session.flush()


def _ensure_admin() -> User:
    admin = User.query.filter_by(email=ADMIN_EMAIL).first()
    if admin is None:
        admin = User(
            full_name="RideLink Demo Administrator",
            email=ADMIN_EMAIL,
            role="admin",
            is_admin_account=True,
        )
        admin.set_password(ADMIN_PASSWORD)
        db.session.add(admin)
    admin.full_name = "RideLink Demo Administrator"
    admin.role = "admin"
    admin.is_admin_account = True
    return admin


def _ensure_passenger(email: str, name: str) -> User:
    user = User.query.filter_by(email=email).first()
    if user is None:
        user = User(email=email, full_name=name, role="passenger")
        user.set_password(DEMO_PASSWORD)
        db.session.add(user)
    else:
        user.set_password(DEMO_PASSWORD)
    user.full_name = name
    user.role = "passenger"
    user.is_admin_account = False
    user.is_blocked = False
    user.is_active_account = True
    return user


def _ensure_driver(
    email: str,
    name: str,
    verification: str,
    vehicle: str,
    plate: str,
) -> User:
    user = User.query.filter_by(email=email).first()
    if user is None:
        user = User(email=email, full_name=name, role="driver")
        user.set_password(DEMO_PASSWORD)
        db.session.add(user)
    else:
        user.set_password(DEMO_PASSWORD)
    user.full_name = name
    user.role = "driver"
    user.is_admin_account = False
    user.is_blocked = False
    user.is_active_account = True
    user.vehicle_make_model = vehicle
    user.vehicle_plate = plate
    user.driver_verified = verification == "approved"
    user.driver_verification_requested = verification == "pending"
    user.driver_verification_status = verification
    user.driver_rejection_reason = None
    user.driver_verified_at = (
        datetime.now(timezone.utc) if verification == "approved" else None
    )
    return user


def _create_ride(
    key: str,
    driver: User,
    source_key: str,
    destination_key: str,
    travel_date: date,
    departure: time,
    seats: int,
    price: str,
    distance: float,
    duration: int,
    status: str,
    route_keys: tuple[str, ...],
) -> Ride:
    source_name, source_lat, source_lng = LOCATIONS[source_key]
    destination_name, destination_lat, destination_lng = LOCATIONS[destination_key]
    ride = Ride(
        driver_id=driver.id,
        source_name=source_name,
        source_lat=source_lat,
        source_lng=source_lng,
        destination_name=destination_name,
        destination_lat=destination_lat,
        destination_lng=destination_lng,
        travel_date=travel_date,
        departure_time=departure,
        total_seats=seats,
        available_seats=seats,
        price_per_seat=Decimal(price),
        distance_km=distance,
        duration_minutes=duration,
        encoded_polyline=_route(*route_keys),
        notes=f"{DEMO_MARKER}:{key}",
        status=status,
    )
    db.session.add(ride)
    db.session.flush()
    if status in ("active", "completed"):
        ride.started_at = datetime.now(timezone.utc) - timedelta(hours=1)
        if status == "completed":
            ride.completed_at = ride.started_at + timedelta(minutes=duration)
    if status == "active":
        ride.is_tracking_enabled = True
        ride.tracking_consent_at = datetime.now(timezone.utc)
    return ride


def _create_booking(
    ride: Ride,
    passenger: User,
    seats: int,
    status: str,
    payment_method: str,
    payment_status: str,
) -> Booking:
    booking = Booking(
        ride_id=ride.id,
        passenger_id=passenger.id,
        seats_booked=seats,
        total_price=(Decimal(str(ride.price_per_seat)) * seats).quantize(
            Decimal("0.01")
        ),
        payment_method=payment_method,
        status=status,
    )
    db.session.add(booking)
    db.session.flush()
    if status in ("confirmed", "completed"):
        ride.available_seats -= seats

    payment = Payment(
        booking_id=booking.id,
        passenger_id=passenger.id,
        driver_id=ride.driver_id,
        amount=booking.total_price,
        payment_method=payment_method,
        payment_status=payment_status,
        transaction_id=(
            f"DEMO-UPI-{booking.id}"
            if payment_method == "upi" and payment_status in ("paid", "failed")
            else None
        ),
        payment_date=(
            datetime.now(timezone.utc) if payment_status == "paid" else None
        ),
    )
    db.session.add(payment)
    return booking


def _seed_demo_data_unwrapped(app=None) -> dict[str, int]:
    """Reset presentation records safely; preserve existing real registered users."""
    app = app or create_app()
    app_context = nullcontext() if has_app_context() else app.app_context()
    with app_context:
        existing_counts = {
            "users": User.query.count(),
            "rides": Ride.query.count(),
            "bookings": Booking.query.count(),
        }

        _cleanup_old_records()
        _ensure_admin()
        passengers = {
            email: _ensure_passenger(email, name)
            for email, name in PASSENGERS
        }
        drivers = {
            email: _ensure_driver(email, name, verification, vehicle, plate)
            for email, name, verification, vehicle, plate in DRIVERS
        }
        db.session.flush()

        tomorrow = date.today() + timedelta(days=1)
        ride_scheduled = _create_ride(
            "ride-electronic-koramangala",
            drivers[DRIVERS[1][0]],
            "electronic_city",
            "koramangala",
            tomorrow,
            time(8, 0),
            3,
            "140.00",
            17.2,
            48,
            "scheduled",
            ("electronic_city", "hsr", "silk_board", "koramangala"),
        )
        ride_completed = _create_ride(
            "ride-majestic-kssem",
            drivers[DRIVERS[0][0]],
            "majestic",
            "kssem",
            date.today() - timedelta(days=3),
            time(8, 15),
            3,
            "110.00",
            14.8,
            42,
            "completed",
            ("majestic", "kssem"),
        )
        ride_active = _create_ride(
            "ride-btm-banashankari",
            drivers[DRIVERS[0][0]],
            "btm",
            "banashankari",
            date.today(),
            (datetime.now() - timedelta(minutes=45)).time().replace(
                second=0, microsecond=0
            ),
            3,
            "65.00",
            6.8,
            24,
            "active",
            ("btm", "banashankari"),
        )
        ride_cancelled = _create_ride(
            "ride-rajajinagar-mgroad",
            drivers[DRIVERS[1][0]],
            "rajajinagar",
            "mg_road",
            tomorrow,
            time(11, 0),
            3,
            "100.00",
            10.5,
            36,
            "cancelled",
            ("rajajinagar", "mg_road"),
        )
        _create_ride(
            "ride-majestic-mgroad",
            drivers[DRIVERS[0][0]],
            "majestic",
            "mg_road",
            tomorrow,
            time(9, 30),
            3,
            "85.00",
            7.0,
            25,
            "scheduled",
            ("majestic", "mg_road"),
        )

        booking_confirmed = _create_booking(
            ride_scheduled,
            passengers[PASSENGERS[0][0]],
            1,
            "confirmed",
            "cash",
            "paid",
        )
        _create_booking(
            ride_scheduled,
            passengers[PASSENGERS[1][0]],
            1,
            "confirmed",
            "upi",
            "pending",
        )
        completed_booking = _create_booking(
            ride_completed,
            passengers[PASSENGERS[0][0]],
            1,
            "completed",
            "cash",
            "paid",
        )
        active_booking = _create_booking(
            ride_active,
            passengers[PASSENGERS[1][0]],
            1,
            "confirmed",
            "cash",
            "pending",
        )
        cancelled_booking = _create_booking(
            ride_cancelled,
            passengers[PASSENGERS[1][0]],
            1,
            "cancelled",
            "upi",
            "cancelled",
        )

        db.session.add(
            Cancellation(
                booking_id=cancelled_booking.id,
                ride_id=ride_cancelled.id,
                passenger_id=cancelled_booking.passenger_id,
                cancelled_by_user_id=cancelled_booking.passenger_id,
                cancelled_by_role="passenger",
                seats_released=1,
                reason="Demonstration cancellation",
                alternative_status="pending_selection",
            )
        )

        db.session.add_all([
            Message(
                booking_id=booking_confirmed.id,
                ride_id=ride_scheduled.id,
                sender_id=ride_scheduled.driver_id,
                recipient_id=booking_confirmed.passenger_id,
                content="Hi Ananya, I can pick you up near HSR Layout.",
            ),
            Message(
                booking_id=booking_confirmed.id,
                ride_id=ride_scheduled.id,
                sender_id=booking_confirmed.passenger_id,
                recipient_id=ride_scheduled.driver_id,
                content="Thank you. I will be at the selected pickup point.",
            ),
            RideLocation(
                ride_id=ride_active.id,
                driver_id=ride_active.driver_id,
                latitude=12.9166,
                longitude=77.6101,
                accuracy_meters=25.0,
            ),
            Notification(
                user_id=active_booking.passenger_id,
                notification_type="ride_reminder",
                title="RideLink demo: active ride",
                message="The BTM Layout to Banashankari ride is active.",
                related_ride_id=ride_active.id,
                related_booking_id=active_booking.id,
            ),
        ])

        db.session.flush()
        record_environmental_impact_for_ride(ride_completed)

        return {
            "users_added": max(
                0,
                User.query.count()
                - existing_counts["users"],
            ),
            "rides_added": Ride.query.count(),
            "bookings_added": Booking.query.count(),
            "payments_added": Payment.query.count(),
            "demo_users": 6,
            "demo_rides": 5,
            "demo_bookings": Booking.query.count(),
            "environmental_records": EnvironmentalStat.query.count(),
        }


def seed_demo_data(app=None) -> dict[str, int]:
    """Reset and recreate the demo dataset in one rollback-safe transaction."""
    app = app or create_app()
    with app.app_context():
        try:
            db.session.begin()
            summary = _seed_demo_data_unwrapped(app)
            db.session.commit()
            return summary
        except Exception:
            db.session.rollback()
            raise


def main() -> None:
    summary = seed_demo_data()
    print("RideLink compact demo data is ready.")
    print(
        f"Demo users/rides/bookings/payments: "
        f"{summary['demo_users']}/{summary['rides_added']}/"
        f"{summary['demo_bookings']}/{summary['payments_added']}"
    )
    print(f"Admin login: {ADMIN_EMAIL} / {ADMIN_PASSWORD}")
    print(f"Driver/passenger demo password: {DEMO_PASSWORD}")
    for email, name in PASSENGERS:
        print(f"  Passenger: {name} - {email}")
    for email, name, verification, _vehicle, _plate in DRIVERS:
        print(f"  Driver ({verification}): {name} - {email}")


if __name__ == "__main__":
    main()
