from datetime import date, timedelta

from app.extensions import db
from app.models import (
    Booking,
    Cancellation,
    EnvironmentalStat,
    Payment,
    Ride,
    User,
)
from app.services.cancellation_service import find_alternative_rides
from app.services.route_matching_service import (
    find_matching_rides,
    match_ride_segment,
)
from seed_data import (
    ADMIN_EMAIL,
    ADMIN_PASSWORD,
    DEMO_PASSWORD,
    PASSENGERS,
    seed_demo_data,
)
from tests.conftest import login_as


def test_seed_data_is_idempotent_and_supports_demo_flows(client, app):
    first_run = seed_demo_data(app)
    assert first_run["users_added"] == 11
    assert first_run["rides_added"] == 15

    with app.app_context():
        initial_counts = (
            User.query.count(),
            Ride.query.count(),
            Booking.query.count(),
            Payment.query.count(),
        )
        admin = User.query.filter_by(email=ADMIN_EMAIL).one()
        assert admin.is_admin_account is True
        assert admin.role == "admin"
        assert admin.check_password(ADMIN_PASSWORD)
        assert User.query.filter_by(
            email=PASSENGERS[0][0]
        ).one().check_password(DEMO_PASSWORD)
        assert Ride.query.filter(
            Ride.notes.like("RideLink demo seed v1:ride-12 |%")
        ).one().available_seats == 0
        exact_ride = Ride.query.filter(
            Ride.notes.like("RideLink demo seed v1:ride-02 |%")
        ).one()
        assert exact_ride.status == "scheduled"
        assert exact_ride.available_seats == 2
        assert {payment.payment_method for payment in Payment.query.all()} == {
            "cash",
            "upi",
        }
        assert {payment.payment_status for payment in Payment.query.all()} >= {
            "paid",
            "pending",
            "failed",
            "cancelled",
        }
        assert Cancellation.query.count() >= 1
        assert EnvironmentalStat.query.count() >= 1

        match_date = date.today() + timedelta(days=1)
        exact_matches = find_matching_rides(
            pickup_name="  electronic   CITY ",
            dropoff_name="koramangala",
            travel_date=match_date,
            seats=1,
        )
        assert any(
            match.ride.notes.startswith("RideLink demo seed v1:ride-02 |")
            for match in exact_matches
        )

        segment_ride = Ride.query.filter(
            Ride.notes.like("RideLink demo seed v1:ride-04 |%")
        ).one()
        assert match_ride_segment(
            segment_ride,
            12.9166,
            77.6101,
            12.8452,
            77.6602,
        ) is not None

        cancelled_ride = Ride.query.filter(
            Ride.notes.like("RideLink demo seed v1:ride-10 |%")
        ).one()
        alternatives = find_alternative_rides(
            cancelled_ride,
            1,
            passenger_id=User.query.filter_by(email=PASSENGERS[2][0]).one().id,
        )
        assert alternatives

        sample_routes = [
            ("KSSEM College", "Banashankari"),
            ("Electronic City", "Koramangala"),
            ("MG Road", "Majestic"),
            ("Banashankari", "Electronic City"),
            ("Koramangala", "MG Road"),
            ("Majestic", "KSSEM College"),
            ("Jayanagar", "Electronic City"),
            ("Whitefield", "Indiranagar"),
            ("Marathahalli", "Koramangala"),
            ("BTM Layout", "Banashankari"),
        ]
        for source, destination in sample_routes:
            route_matches = find_matching_rides(
                pickup_name=source,
                dropoff_name=destination,
                travel_date=match_date,
                seats=1,
            )
            assert route_matches, f"Expected a future published ride for {source} -> {destination}"

    second_run = seed_demo_data(app)
    assert second_run["users_added"] == 0
    assert second_run["rides_added"] == 0
    assert second_run["bookings_added"] == 0
    assert second_run["payments_added"] == 0

    with app.app_context():
        assert (
            User.query.count(),
            Ride.query.count(),
            Booking.query.count(),
            Payment.query.count(),
        ) == initial_counts

        matching_ride = Ride.query.filter(
            Ride.notes.like("RideLink demo seed v1:ride-02 |%")
        ).one()
        matching_ride.travel_date = date.today() - timedelta(days=1)
        db.session.commit()
    refreshed_run = seed_demo_data(app)
    assert refreshed_run["rides_added"] == 0
    with app.app_context():
        matching_ride = Ride.query.filter(
            Ride.notes.like("RideLink demo seed v1:ride-02 |%")
        ).one()
        assert matching_ride.travel_date == date.today() + timedelta(days=1)
        assert matching_ride.available_seats == 2

    login_as(
        client,
        PASSENGERS[4][0],
        password=DEMO_PASSWORD,
    )
    passenger_dashboard = client.get("/dashboard")
    assert passenger_dashboard.status_code == 200
    assert b"Marathahalli" in passenger_dashboard.data
    search_response = client.get(
        "/rides/search",
        query_string={
            "source": " Electronic   CITY ",
            "destination": "Koramangala",
            "travel_date": (date.today() + timedelta(days=1)).isoformat(),
            "seats": 1,
        },
    )
    assert search_response.status_code == 200
    assert b"Electronic City" in search_response.data
    assert b"Koramangala" in search_response.data
    for source, destination in sample_routes:
        route_response = client.get(
            "/rides/search",
            query_string={
                "source": source,
                "destination": destination,
                "travel_date": (date.today() + timedelta(days=1)).isoformat(),
                "seats": 1,
            },
        )
        assert route_response.status_code == 200
        assert b"Best Route Matches" in route_response.data

    with app.app_context():
        bookable_ride_id = Ride.query.filter(
            Ride.notes.like("RideLink demo seed v1:ride-02 |%")
        ).one().id
        driver_booking_ride_id = Ride.query.filter(
            Ride.notes.like("RideLink demo seed v1:ride-05 |%")
        ).one().id
    overbooked_response = client.post(
        f"/rides/{bookable_ride_id}/book",
        data={"seats_booked": "3", "payment_method": "cash"},
        follow_redirects=True,
    )
    assert b"Not enough available seats" in overbooked_response.data
    with app.app_context():
        assert db.session.get(Ride, bookable_ride_id).available_seats == 2

    passenger_booking_response = client.post(
        f"/rides/{bookable_ride_id}/book",
        data={"seats_booked": "1", "payment_method": "cash"},
        follow_redirects=True,
    )
    assert passenger_booking_response.status_code == 200
    assert b"Booking confirmed" in passenger_booking_response.data
    my_bookings_response = client.get("/my-rides")
    assert my_bookings_response.status_code == 200
    assert b"Electronic City" in my_bookings_response.data
    with app.app_context():
        passenger_booking = Booking.query.filter_by(
            ride_id=bookable_ride_id,
            passenger_id=User.query.filter_by(email=PASSENGERS[4][0]).one().id,
            status="confirmed",
        ).one()
        passenger_booking_id = passenger_booking.id
        assert db.session.get(Ride, bookable_ride_id).available_seats == 1

    cancel_response = client.post(
        f"/bookings/{passenger_booking_id}/cancel",
        data={"reason": "Demo cancellation test"},
        follow_redirects=True,
    )
    assert cancel_response.status_code == 200
    with app.app_context():
        assert db.session.get(Booking, passenger_booking_id).status == "cancelled"
        assert Cancellation.query.filter_by(
            booking_id=passenger_booking_id
        ).one()
        assert db.session.get(Ride, bookable_ride_id).available_seats == 2

    login_as(
        client,
        "demo.driver2@ridelink.test",
        password=DEMO_PASSWORD,
    )
    driver_dashboard = client.get("/dashboard")
    assert driver_dashboard.status_code == 200
    assert b"Electronic City" in driver_dashboard.data
    assert b"Koramangala" in driver_dashboard.data
    assert b"Travel as Passenger" in driver_dashboard.data
    assert b'href="/rides/search"' in driver_dashboard.data
    driver_search_response = client.get(
        "/rides/search",
        query_string={
            "source": "Koramangala",
            "destination": "MG Road",
            "travel_date": (date.today() + timedelta(days=1)).isoformat(),
            "seats": 1,
        },
    )
    assert driver_search_response.status_code == 200
    assert b"Koramangala" in driver_search_response.data
    driver_email = "demo.driver2@ridelink.test"
    with app.app_context():
        driver = User.query.filter_by(email=driver_email).one()
        original_role = driver.role
        original_verification = driver.driver_verified
    driver_booking_response = client.post(
        f"/rides/{driver_booking_ride_id}/book",
        data={"seats_booked": "1", "payment_method": "cash"},
        follow_redirects=True,
    )
    assert driver_booking_response.status_code == 200
    assert b"Booking confirmed" in driver_booking_response.data

    with app.app_context():
        driver = User.query.filter_by(email=driver_email).one()
        assert driver.role == original_role == "driver"
        assert driver.driver_verified == original_verification is True
        assert Booking.query.filter_by(
            ride_id=driver_booking_ride_id,
            passenger_id=driver.id,
            status="confirmed",
        ).one().payment.payment_status == "pending"

    client.post("/logout")
    response = client.post(
        "/login",
        data={"email": ADMIN_EMAIL, "password": ADMIN_PASSWORD},
    )
    assert response.status_code == 302
    assert response.location.endswith("/admin/")
    assert client.get(response.location).status_code == 200
    client.post("/logout")
    response = client.post(
        "/login",
        data={"email": ADMIN_EMAIL, "password": ADMIN_PASSWORD},
    )
    assert response.status_code == 302
    assert response.location.endswith("/admin/")


def test_seed_promotes_requested_admin_without_replacing_password(app):
    with app.app_context():
        existing_admin_email = User(
            full_name="Existing Account",
            email=ADMIN_EMAIL,
            role="passenger",
            is_admin_account=False,
        )
        existing_admin_email.set_password("ExistingPass@123")
        db.session.add(existing_admin_email)
        db.session.commit()
        original_hash = existing_admin_email.password_hash

    seed_demo_data(app)

    with app.app_context():
        administrator = User.query.filter_by(email=ADMIN_EMAIL).one()
        assert administrator.is_admin_account is True
        assert administrator.role == "admin"
        assert administrator.password_hash == original_hash
