from datetime import date, timedelta
from decimal import Decimal

from app.extensions import db
from app.models import (
    Booking,
    Cancellation,
    EnvironmentalStat,
    Message,
    Payment,
    Ride,
    RideLocation,
    User,
)
from seed_data import (
    ADMIN_EMAIL,
    ADMIN_PASSWORD,
    DEMO_PASSWORD,
    DRIVERS,
    PASSENGERS,
    seed_demo_data,
)
from app.services.cancellation_service import find_alternative_rides
from app.services.route_matching_service import find_matching_rides
from tests.conftest import create_ride, login_as


def test_compact_seed_is_idempotent_and_has_real_relationships(client, app):
    first_run = seed_demo_data(app)
    assert first_run["demo_users"] == 6
    assert first_run["demo_rides"] == 5
    assert first_run["demo_bookings"] == 5

    with app.app_context():
        initial_counts = (
            User.query.count(),
            Ride.query.count(),
            Booking.query.count(),
            Payment.query.count(),
        )
        admin = User.query.filter_by(email=ADMIN_EMAIL).one()
        assert admin.role == "admin"
        assert admin.is_admin_account is True
        assert admin.check_password(ADMIN_PASSWORD)

        for email, _name in PASSENGERS:
            passenger = User.query.filter_by(email=email).one()
            assert passenger.role == "passenger"
            assert passenger.check_password(DEMO_PASSWORD)

        approved = 0
        pending = 0
        for email, _name, verification, _vehicle, _plate in DRIVERS:
            driver = User.query.filter_by(email=email).one()
            assert driver.role == "driver"
            assert driver.check_password(DEMO_PASSWORD)
            assert driver.driver_verification_status == verification
            approved += verification == "approved"
            pending += verification == "pending"
        assert approved == 2
        assert pending == 1

        assert Ride.query.count() == 5
        assert Booking.query.count() == 5
        assert Payment.query.count() == 5
        assert Cancellation.query.count() == 1
        assert Message.query.count() == 2
        assert RideLocation.query.count() == 1
        assert EnvironmentalStat.query.count() >= 1

    second_run = seed_demo_data(app)
    assert second_run["demo_rides"] == 5
    assert second_run["demo_bookings"] == 5

    with app.app_context():
        assert (
            User.query.count(),
            Ride.query.count(),
            Booking.query.count(),
            Payment.query.count(),
        ) == initial_counts


def test_compact_seed_preserves_registered_users_and_updates_dates(app):
    with app.app_context():
        real_user = User(
            full_name="Registered Project User",
            email="registered.user@gmail.com",
            role="passenger",
        )
        real_user.set_password("RegisteredPass123!")
        db.session.add(real_user)
        db.session.commit()
        original_hash = real_user.password_hash
        real_ride = create_ride(real_user)
        real_ride_id = real_ride.id
        genuine_booking = Booking(
            ride_id=real_ride.id,
            passenger_id=real_user.id,
            seats_booked=1,
            total_price=Decimal("15.00"),
            payment_method="cash",
            status="confirmed",
        )
        db.session.add(genuine_booking)
        db.session.flush()
        real_ride.available_seats -= 1
        db.session.add(
            Payment(
                booking_id=genuine_booking.id,
                passenger_id=real_user.id,
                driver_id=real_user.id,
                amount=Decimal("15.00"),
                payment_method="cash",
                payment_status="paid",
            )
        )
        genuine_booking_id = genuine_booking.id
        db.session.commit()

    seed_demo_data(app)

    with app.app_context():
        preserved = User.query.filter_by(email="registered.user@gmail.com").one()
        assert preserved.full_name == "Registered Project User"
        assert preserved.password_hash == original_hash

        scheduled = Ride.query.filter(
            Ride.notes.like("%ride-electronic-koramangala")
        ).one()
        assert scheduled.travel_date == date.today() + timedelta(days=1)
        assert db.session.get(Ride, real_ride_id) is not None
        assert db.session.get(Booking, genuine_booking_id) is not None
        assert Payment.query.filter_by(booking_id=genuine_booking_id).count() == 1


def test_compact_seed_supports_passenger_and_driver_login(client, app):
    seed_demo_data(app)

    login_as(client, PASSENGERS[0][0], password=DEMO_PASSWORD)
    assert client.get("/dashboard").status_code == 200
    assert client.get("/rides/search").status_code == 200
    client.post("/logout")

    login_as(client, DRIVERS[0][0], password=DEMO_PASSWORD)
    assert client.get("/dashboard").status_code == 200
    assert client.get("/driver/travel-as-passenger").status_code == 200
    assert client.get("/driver/passenger-bookings").status_code == 200


def test_real_demo_records_support_exact_search_and_cancelled_ride_alternatives(app):
    seed_demo_data(app)
    with app.app_context():
        exact_matches = find_matching_rides(
            pickup_name="Electronic City",
            dropoff_name="Koramangala",
            travel_date=date.today() + timedelta(days=1),
            seats=1,
        )
        assert exact_matches
        assert any(
            match.ride.source_name == "Electronic City"
            and match.ride.destination_name == "Koramangala"
            for match in exact_matches
        )

        nearby_matches = find_matching_rides(
            pickup_name="HSR Layout",
            dropoff_name="Koramangala",
            travel_date=date.today() + timedelta(days=1),
            seats=1,
        )
        assert nearby_matches

        cancelled_ride = Ride.query.filter(
            Ride.notes.like("%ride-rajajinagar-mgroad")
        ).one()
        passenger = User.query.filter_by(email=PASSENGERS[1][0]).one()
        alternatives = find_alternative_rides(
            cancelled_ride,
            1,
            passenger.id,
        )
        assert alternatives
        assert any(
            item["ride"].source_name == "Majestic"
            and item["ride"].destination_name == "MG Road"
            for item in alternatives
        )
