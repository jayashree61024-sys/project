"""Seed the existing RideLink SQLite database with repeatable Bengaluru demo data.

Demo passenger/driver login password (new accounts only): RideLinkDemo@123
Demo administrator login: admin@gmail.com / Admin@123456 (password is only set
when the account is first created and is never replaced by this script).
"""

import json
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal

from app import create_app
from app.extensions import db
from app.models import (
    Booking,
    Cancellation,
    EnvironmentalStat,
    Message,
    Notification,
    Payment,
    Ride,
    RideLocation,
    User,
)
from app.services.environmental_service import record_environmental_impact_for_ride


ADMIN_EMAIL = "admin@gmail.com"
ADMIN_PASSWORD = "Admin@123456"
DEMO_PASSWORD = "RideLinkDemo@123"
DEMO_MARKER = "RideLink demo seed v1"

PASSENGERS = [
    ("demo.passenger1@ridelink.test", "Ananya Rao"),
    ("demo.passenger2@ridelink.test", "Rohan Kumar"),
    ("demo.passenger3@ridelink.test", "Priya Hegde"),
    ("demo.passenger4@ridelink.test", "Vivek Nair"),
    ("demo.passenger5@ridelink.test", "Sana Khan"),
]

# Driver verification states: approved, pending, and rejected.
DRIVERS = [
    ("demo.driver1@ridelink.test", "Devika Rao", "approved", "Hyundai i20", "KA03MN4101"),
    ("demo.driver2@ridelink.test", "Arjun Menon", "approved", "Maruti Baleno", "KA05PQ6202"),
    ("demo.driver3@ridelink.test", "Nisha Iyer", "approved", "Honda City", "KA01RS7303"),
    ("demo.driver4@ridelink.test", "Karthik Shetty", "pending", "Tata Nexon", "KA51TU8404"),
    ("demo.driver5@ridelink.test", "Meera Nair", "rejected", "Toyota Glanza", "KA03VW9505"),
]

LOCATIONS = {
    "kssem": ("KSSEM College, Bengaluru", 12.8719, 77.5477),
    "banashankari": ("Banashankari", 12.9255, 77.5468),
    "electronic_city": ("Electronic City", 12.8452, 77.6602),
    "koramangala": ("Koramangala", 12.9352, 77.6245),
    "mg_road": ("MG Road", 12.9756, 77.6066),
    "majestic": ("Majestic", 12.9767, 77.5713),
    "jayanagar": ("Jayanagar", 12.9250, 77.5838),
    "whitefield": ("Whitefield", 12.9698, 77.7500),
    "indiranagar": ("Indiranagar", 12.9784, 77.6408),
    "marathahalli": ("Marathahalli", 12.9591, 77.6974),
    "rajajinagar": ("Rajajinagar", 13.0109, 77.5550),
    "btm": ("BTM Layout", 12.9166, 77.6101),
    "hebbal": ("Hebbal", 13.0358, 77.5970),
    "hosa_road": ("Hosa Road", 12.8795, 77.6470),
    "hsr": ("HSR Layout", 12.9116, 77.6389),
    "silk_board": ("Silk Board", 12.9170, 77.6227),
    "jp_nagar": ("JP Nagar", 12.9070, 77.5850),
    "jayanagar_9": ("Jayanagar 9th Block", 12.8910, 77.5830),
    "cubbon": ("Cubbon Park", 12.9763, 77.5929),
    "vidhana": ("Vidhana Soudha", 12.9797, 77.5907),
    "richmond": ("Richmond Road", 12.9634, 77.6020),
    "kr_puram": ("KR Puram", 13.0070, 77.6950),
    "hennur": ("Hennur Road", 13.0250, 77.6400),
    "bellandur": ("Bellandur", 12.9304, 77.6784),
    "hsr_27": ("HSR Layout Sector 2", 12.9180, 77.6500),
}


def _route(*location_keys: str) -> str:
    coordinates = [
        [LOCATIONS[key][2], LOCATIONS[key][1]] for key in location_keys
    ]
    return json.dumps(
        {"type": "LineString", "coordinates": coordinates},
        separators=(",", ":"),
    )


def _location_values(key: str) -> tuple[str, float, float]:
    return LOCATIONS[key]


def _find_seeded_ride(key: str) -> Ride | None:
    marker = f"{DEMO_MARKER}:{key} |%"
    return Ride.query.filter(Ride.notes.like(marker)).first()


def _ensure_demo_user(
    email: str,
    full_name: str,
    role: str,
    *,
    vehicle: str | None = None,
    plate: str | None = None,
    verification: str | None = None,
) -> User:
    user = User.query.filter_by(email=email).first()
    if user is not None:
        if (
            verification == "rejected"
            and not user.driver_verified
            and not user.driver_verification_requested
            and user.driver_verification_status == "unverified"
        ):
            user.driver_verification_status = "rejected"
            user.driver_rejection_reason = (
                "Vehicle registration plate could not be verified. "
                "Please review your vehicle details and resubmit."
            )
        return user

    verification_status = verification or "unverified"
    rejection_reason = (
        "Vehicle registration plate could not be verified. "
        "Please review your vehicle details and resubmit."
        if verification_status == "rejected"
        else None
    )
    user = User(
        email=email,
        full_name=full_name,
        role=role,
        phone_number=None,
        vehicle_make_model=vehicle,
        vehicle_plate=plate,
        driver_verified=verification_status == "approved",
        driver_verification_requested=verification_status == "pending",
        driver_verification_status=verification_status,
        driver_rejection_reason=rejection_reason,
        driver_verified_at=datetime.now(timezone.utc) if verification_status == "approved" else None,
    )
    user.set_password(DEMO_PASSWORD)
    db.session.add(user)
    db.session.flush()
    return user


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
        db.session.flush()
        return admin

    # Keep the existing password intact while synchronizing the admin role flag.
    admin.role = "admin"
    admin.is_admin_account = True
    return admin


def _ride_specs() -> list[dict]:
    active_departure = (
        (datetime.now() - timedelta(minutes=45))
        .time()
        .replace(second=0, microsecond=0)
    )
    return [
        {
            "key": "ride-01",
            "driver": 0,
            "source": "kssem",
            "destination": "banashankari",
            "day": 1,
            "departure": time(7, 30),
            "seats": 3,
            "price": "90.00",
            "vehicle": "Hyundai i20",
            "plate": "KA03MN4101",
            "distance": 12.8,
            "duration": 35,
            "status": "scheduled",
            "route": ("kssem", "jp_nagar", "banashankari"),
            "notes": "Morning college commute; one confirmed passenger.",
        },
        {
            "key": "ride-02",
            "driver": 1,
            "source": "electronic_city",
            "destination": "koramangala",
            "day": 1,
            "departure": time(8, 0),
            "seats": 5,
            "price": "140.00",
            "vehicle": "Maruti Baleno",
            "plate": "KA05PQ6202",
            "distance": 17.2,
            "duration": 48,
            "status": "scheduled",
            "route": (
                "electronic_city",
                "hosa_road",
                "hsr",
                "silk_board",
                "btm",
                "koramangala",
            ),
            "notes": "Exact Electronic City to Koramangala match; route includes HSR, Silk Board and BTM.",
        },
        {
            "key": "ride-03",
            "driver": 2,
            "source": "mg_road",
            "destination": "majestic",
            "day": 1,
            "departure": time(8, 45),
            "seats": 3,
            "price": "75.00",
            "vehicle": "Honda City",
            "plate": "KA01RS7303",
            "distance": 5.1,
            "duration": 25,
            "status": "scheduled",
            "route": ("mg_road", "cubbon", "vidhana", "majestic"),
            "notes": "Central Bengaluru commute via Cubbon Park and Vidhana Soudha.",
        },
        {
            "key": "ride-04",
            "driver": 0,
            "source": "banashankari",
            "destination": "electronic_city",
            "day": 1,
            "departure": time(9, 0),
            "seats": 3,
            "price": "125.00",
            "vehicle": "Hyundai i20",
            "plate": "KA03MN4101",
            "distance": 18.4,
            "duration": 52,
            "status": "scheduled",
            "route": ("banashankari", "jayanagar_9", "btm", "hsr", "electronic_city"),
            "notes": "Route segment example: BTM Layout to Electronic City.",
        },
        {
            "key": "ride-05",
            "driver": 2,
            "source": "koramangala",
            "destination": "mg_road",
            "day": 1,
            "departure": time(9, 30),
            "seats": 3,
            "price": "85.00",
            "vehicle": "Honda City",
            "plate": "KA01RS7303",
            "distance": 7.0,
            "duration": 28,
            "status": "scheduled",
            "route": ("koramangala", "richmond", "mg_road"),
            "notes": "Nearby alternative to the Electronic City-Koramangala ride.",
        },
        {
            "key": "ride-06",
            "driver": 2,
            "source": "majestic",
            "destination": "kssem",
            "day": -3,
            "departure": time(8, 15),
            "seats": 3,
            "price": "110.00",
            "vehicle": "Honda City",
            "plate": "KA01RS7303",
            "distance": 14.8,
            "duration": 42,
            "status": "completed",
            "route": ("majestic", "jayanagar", "jp_nagar", "kssem"),
            "notes": "Completed demonstration trip for environmental calculations.",
        },
        {
            "key": "ride-07",
            "driver": 1,
            "source": "jayanagar",
            "destination": "electronic_city",
            "day": 1,
            "departure": time(10, 0),
            "seats": 4,
            "price": "115.00",
            "vehicle": "Maruti Baleno",
            "plate": "KA05PQ6202",
            "distance": 15.6,
            "duration": 45,
            "status": "scheduled",
            "route": ("jayanagar", "jayanagar_9", "btm", "hsr", "electronic_city"),
            "notes": "Route segment example: BTM Layout to Electronic City.",
        },
        {
            "key": "ride-08",
            "driver": 2,
            "source": "whitefield",
            "destination": "indiranagar",
            "day": -2,
            "departure": time(18, 0),
            "seats": 3,
            "price": "130.00",
            "vehicle": "Honda City",
            "plate": "KA01RS7303",
            "distance": 16.7,
            "duration": 46,
            "status": "completed",
            "route": ("whitefield", "kr_puram", "indiranagar"),
            "notes": "Completed demonstration trip for environmental calculations.",
        },
        {
            "key": "ride-09",
            "driver": 2,
            "source": "marathahalli",
            "destination": "koramangala",
            "day": 1,
            "departure": time(8, 10),
            "seats": 3,
            "price": "105.00",
            "vehicle": "Honda City",
            "plate": "KA01RS7303",
            "distance": 12.4,
            "duration": 38,
            "status": "scheduled",
            "route": ("marathahalli", "bellandur", "hsr_27", "koramangala"),
            "notes": "Nearby pickup/drop-off route via Bellandur and HSR Layout.",
        },
        {
            "key": "ride-10",
            "driver": 4,
            "source": "rajajinagar",
            "destination": "mg_road",
            "day": 1,
            "departure": time(11, 0),
            "seats": 3,
            "price": "100.00",
            "vehicle": "Toyota Glanza",
            "plate": "KA03VW9505",
            "distance": 10.5,
            "duration": 36,
            "status": "cancelled",
            "route": ("rajajinagar", "majestic", "mg_road"),
            "notes": "Cancelled demonstration ride with cancellation history.",
        },
        {
            "key": "ride-11",
            "driver": 0,
            "source": "btm",
            "destination": "banashankari",
            "day": 0,
            "departure": active_departure,
            "seats": 3,
            "price": "65.00",
            "vehicle": "Hyundai i20",
            "plate": "KA03MN4101",
            "distance": 6.8,
            "duration": 24,
            "status": "active",
            "route": ("btm", "jayanagar_9", "banashankari"),
            "notes": "Active ride with a consented sample location for live-tracking demonstration.",
        },
        {
            "key": "ride-12",
            "driver": 1,
            "source": "hebbal",
            "destination": "whitefield",
            "day": 2,
            "departure": time(17, 30),
            "seats": 3,
            "price": "180.00",
            "vehicle": "Maruti Baleno",
            "plate": "KA05PQ6202",
            "distance": 25.8,
            "duration": 65,
            "status": "scheduled",
            "route": ("hebbal", "hennur", "kr_puram", "whitefield"),
            "notes": "All seats booked; useful for testing no-seat availability.",
        },
        {
            "key": "ride-13-searchable",
            "driver": 2,
            "source": "majestic",
            "destination": "kssem",
            "day": 1,
            "departure": time(11, 15),
            "seats": 3,
            "price": "110.00",
            "vehicle": "Honda City",
            "plate": "KA01RS7303",
            "distance": 14.8,
            "duration": 42,
            "status": "scheduled",
            "route": ("majestic", "jayanagar", "jp_nagar", "kssem"),
            "notes": "Future searchable version; completed historical ride is retained separately.",
        },
        {
            "key": "ride-14-searchable",
            "driver": 2,
            "source": "whitefield",
            "destination": "indiranagar",
            "day": 1,
            "departure": time(13, 0),
            "seats": 3,
            "price": "130.00",
            "vehicle": "Honda City",
            "plate": "KA01RS7303",
            "distance": 16.7,
            "duration": 46,
            "status": "scheduled",
            "route": ("whitefield", "kr_puram", "indiranagar"),
            "notes": "Future searchable version; completed historical ride is retained separately.",
        },
        {
            "key": "ride-15-searchable",
            "driver": 0,
            "source": "btm",
            "destination": "banashankari",
            "day": 1,
            "departure": time(16, 0),
            "seats": 3,
            "price": "65.00",
            "vehicle": "Hyundai i20",
            "plate": "KA03MN4101",
            "distance": 6.8,
            "duration": 24,
            "status": "scheduled",
            "route": ("btm", "jayanagar_9", "banashankari"),
            "notes": "Future searchable version; active tracking demonstration remains separate.",
        },
    ]


BOOKING_SPECS = [
    ("ride-01", 0, 1, "confirmed", "cash", "paid"),
    ("ride-02", 1, 1, "confirmed", "cash", "paid"),
    ("ride-02", 2, 1, "confirmed", "upi", "pending"),
    ("ride-02", 3, 1, "confirmed", "upi", "failed"),
    ("ride-03", 4, 1, "confirmed", "cash", "pending"),
    ("ride-04", 0, 1, "confirmed", "upi", "paid"),
    ("ride-06", 1, 1, "completed", "cash", "paid"),
    ("ride-06", 2, 1, "completed", "upi", "paid"),
    ("ride-07", 3, 1, "confirmed", "cash", "pending"),
    ("ride-08", 0, 1, "completed", "upi", "paid"),
    ("ride-09", 4, 1, "confirmed", "upi", "failed"),
    ("ride-10", 2, 1, "cancelled", "cash", "cancelled"),
    ("ride-11", 1, 1, "confirmed", "cash", "pending"),
    ("ride-12", 0, 1, "confirmed", "cash", "paid"),
    ("ride-12", 3, 1, "confirmed", "upi", "pending"),
    ("ride-12", 4, 1, "confirmed", "cash", "pending"),
    ("ride-13-searchable", 2, 1, "confirmed", "upi", "paid"),
    ("ride-14-searchable", 3, 1, "confirmed", "cash", "pending"),
    ("ride-15-searchable", 0, 1, "confirmed", "cash", "pending"),
]


def seed_demo_data(app=None) -> dict[str, int]:
    """Insert the demo dataset without replacing existing users or ride records."""
    app = app or create_app()
    with app.app_context():
        existing_counts = {
            "users": User.query.count(),
            "rides": Ride.query.count(),
            "bookings": Booking.query.count(),
            "payments": Payment.query.count(),
            "environmental_records": EnvironmentalStat.query.count(),
        }

        passengers = {
            email: _ensure_demo_user(email, name, "passenger")
            for email, name in PASSENGERS
        }
        drivers = {}
        for email, name, verification, vehicle, plate in DRIVERS:
            drivers[email] = _ensure_demo_user(
                email,
                name,
                "driver",
                vehicle=vehicle,
                plate=plate,
                verification=verification,
            )
        _ensure_admin()
        db.session.flush()

        ride_records = {}
        specs = _ride_specs()
        for spec in specs:
            marker = f"{DEMO_MARKER}:{spec['key']}"
            ride = _find_seeded_ride(spec["key"])
            driver = drivers[DRIVERS[spec["driver"]][0]]
            if ride is None:
                source_name, source_lat, source_lng = _location_values(spec["source"])
                destination_name, destination_lat, destination_lng = _location_values(
                    spec["destination"]
                )
                ride = Ride(
                    driver_id=driver.id,
                    source_name=source_name,
                    source_lat=source_lat,
                    source_lng=source_lng,
                    destination_name=destination_name,
                    destination_lat=destination_lat,
                    destination_lng=destination_lng,
                    travel_date=date.today() + timedelta(days=spec["day"]),
                    departure_time=spec["departure"],
                    total_seats=spec["seats"],
                    available_seats=spec["seats"],
                    price_per_seat=Decimal(spec["price"]),
                    distance_km=spec["distance"],
                    duration_minutes=spec["duration"],
                    encoded_polyline=_route(*spec["route"]),
                    notes=f"{marker} | {spec['notes']}",
                    status=spec["status"],
                )
                if spec["status"] in ("active", "completed"):
                    started_at = datetime.now(timezone.utc) - timedelta(hours=1)
                    ride.started_at = started_at
                    if spec["status"] == "completed":
                        ride.completed_at = started_at + timedelta(minutes=spec["duration"])
                if spec["status"] == "active":
                    ride.is_tracking_enabled = True
                    ride.tracking_consent_at = datetime.now(timezone.utc)
                db.session.add(ride)
                db.session.flush()
            else:
                ride.driver_id = driver.id
                for payment in Payment.query.join(Booking).filter(
                    Booking.ride_id == ride.id
                ).all():
                    payment.driver_id = driver.id
            if spec["status"] == "scheduled" and ride.status == "scheduled":
                ride.travel_date = date.today() + timedelta(days=spec["day"])
                ride.departure_time = spec["departure"]
                occupied_seats = sum(
                    booking.seats_booked
                    for booking in Booking.query.filter_by(
                        ride_id=ride.id, status="confirmed"
                    ).all()
                )
                ride.total_seats = max(spec["seats"], occupied_seats)
                ride.available_seats = ride.total_seats - occupied_seats
            ride_records[spec["key"]] = ride

        db.session.flush()
        booking_records = {}
        for index, (ride_key, passenger_index, seats, status, method, payment_status) in enumerate(
            BOOKING_SPECS, start=1
        ):
            ride = ride_records[ride_key]
            passenger_email = PASSENGERS[passenger_index][0]
            passenger = passengers[passenger_email]
            booking = Booking.query.filter_by(
                ride_id=ride.id, passenger_id=passenger.id
            ).first()
            if booking is None:
                amount = (Decimal(str(ride.price_per_seat)) * seats).quantize(
                    Decimal("0.01")
                )
                booking = Booking(
                    ride_id=ride.id,
                    passenger_id=passenger.id,
                    seats_booked=seats,
                    total_price=amount,
                    payment_method=method,
                    status=status,
                )
                db.session.add(booking)
                db.session.flush()
                if status in ("confirmed", "completed"):
                    ride.available_seats -= seats
            booking_records[(ride_key, passenger_index)] = booking

            payment = Payment.query.filter_by(booking_id=booking.id).first()
            if payment is None:
                amount = booking.total_price
                transaction_id = None
                payment_date = None
                if method == "upi" and payment_status in ("paid", "failed"):
                    transaction_id = f"DEMO-UPI-{booking.id}-{index}"
                if payment_status == "paid":
                    payment_date = datetime.now(timezone.utc)
                payment = Payment(
                    booking_id=booking.id,
                    passenger_id=passenger.id,
                    driver_id=ride.driver_id,
                    amount=amount,
                    payment_method=method,
                    payment_status=payment_status,
                    transaction_id=transaction_id,
                    payment_date=payment_date,
                )
                db.session.add(payment)

            if status == "cancelled":
                cancellation = Cancellation.query.filter_by(
                    booking_id=booking.id
                ).first()
                if cancellation is None:
                    db.session.add(
                        Cancellation(
                            booking_id=booking.id,
                            ride_id=ride.id,
                            passenger_id=passenger.id,
                            cancelled_by_user_id=ride.driver_id,
                            cancelled_by_role="driver",
                            seats_released=seats,
                            reason="Seeded cancellation example",
                            alternative_status="pending_selection",
                        )
                    )

        db.session.flush()

        # Generate only real, idempotent environmental records through the app logic.
        for spec in specs:
            if spec["status"] == "completed":
                record_environmental_impact_for_ride(ride_records[spec["key"]])

        # Add a sample booking-based conversation to the exact-match ride.
        chat_booking = booking_records[("ride-02", 1)]
        chat_ride = ride_records["ride-02"]
        passenger = passengers[PASSENGERS[1][0]]
        messages = [
            (
                chat_ride.driver_id,
                passenger.id,
                "Hi Rohan, I can pick you up near HSR Layout on the way.",
            ),
            (
                passenger.id,
                chat_ride.driver_id,
                "Thanks, I will be at the selected pickup point.",
            ),
        ]
        for sender_id, recipient_id, content in messages:
            if not Message.query.filter_by(
                booking_id=chat_booking.id, sender_id=sender_id, content=content
            ).first():
                db.session.add(
                    Message(
                        booking_id=chat_booking.id,
                        ride_id=chat_ride.id,
                        sender_id=sender_id,
                        recipient_id=recipient_id,
                        content=content,
                    )
                )

        active_ride = ride_records["ride-11"]
        active_driver = drivers[DRIVERS[0][0]]
        active_lat, active_lng = LOCATIONS["btm"][1:]
        if not RideLocation.query.filter_by(
            ride_id=active_ride.id,
            driver_id=active_driver.id,
            latitude=active_lat,
            longitude=active_lng,
        ).first():
            db.session.add(
                RideLocation(
                    ride_id=active_ride.id,
                    driver_id=active_driver.id,
                    latitude=active_lat,
                    longitude=active_lng,
                    accuracy_meters=25.0,
                )
            )

        reminder_passenger = passengers[PASSENGERS[1][0]]
        if not Notification.query.filter_by(
            user_id=reminder_passenger.id,
            related_ride_id=chat_ride.id,
            title="RideLink demo: upcoming ride",
        ).first():
            db.session.add(
                Notification(
                    user_id=reminder_passenger.id,
                    notification_type="ride_reminder",
                    title="RideLink demo: upcoming ride",
                    message="Your Bengaluru ride is ready to view in your dashboard.",
                    related_ride_id=chat_ride.id,
                )
            )

        db.session.commit()
        return {
            "users_added": User.query.count() - existing_counts["users"],
            "rides_added": Ride.query.count() - existing_counts["rides"],
            "bookings_added": Booking.query.count() - existing_counts["bookings"],
            "payments_added": Payment.query.count() - existing_counts["payments"],
            "demo_rides": len(specs),
            "environmental_records": (
                EnvironmentalStat.query.count()
                - existing_counts["environmental_records"]
            ),
        }


def main() -> None:
    summary = seed_demo_data()
    print("RideLink demo data is ready.")
    print(
        f"New users/rides/bookings/payments: {summary['users_added']}/"
        f"{summary['rides_added']}/{summary['bookings_added']}/"
        f"{summary['payments_added']}"
    )
    print(
        "Environmental calculation records added: "
        f"{summary['environmental_records']}"
    )
    print("Passenger/driver accounts created by this script:")
    print(f"  Password: {DEMO_PASSWORD}")
    for email, _name in PASSENGERS + [(row[0], row[1]) for row in DRIVERS]:
        print(f"  {email}")
    print(f"Admin login: {ADMIN_EMAIL} / {ADMIN_PASSWORD}")
    print("Existing account passwords are not changed.")
    print("Pending bookings are represented by confirmed bookings with pending payments;")
    print("the database schema does not define a pending booking status.")
    print("Driver verification records cover approved, pending, and rejected states.")


if __name__ == "__main__":
    main()
