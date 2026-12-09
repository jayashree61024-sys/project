import json
from datetime import date, timedelta
from app.extensions import db
from app.models import PasswordResetToken, Ride, User
from tests.conftest import create_ride, create_user, login_as


def test_register_and_login_flow(client, app):
    res = client.post(
        "/register",
        data={
            "full_name": "Alice Driver",
            "email": "alice@example.com",
            "password": "SecurePassword123!",
            "confirm_password": "SecurePassword123!",
            "role": "driver",
            "phone_number": "555-0101",
            "vehicle_make_model": "Honda Civic",
        },
        follow_redirects=True,
    )
    assert res.status_code == 200
    assert b"Alice Driver" in res.data
    assert b"Passenger dashboard" in res.data
    assert b"Offer a ride" not in res.data

    with app.app_context():
        user = User.query.filter_by(email="alice@example.com").first()
        assert user is not None
        assert user.check_password("SecurePassword123!")
        assert user.password_hash != "SecurePassword123!"
        assert user.role == "both"
        assert user.can_book() and user.can_drive()
        assert user.driver_verified is False


def test_passenger_registration_opens_passenger_dashboard(client, app):
    response = client.post(
        "/register",
        data={
            "full_name": "Asha Passenger",
            "email": "asha@example.com",
            "password": "SecurePassword123!",
            "confirm_password": "SecurePassword123!",
            "role": "passenger",
            "phone_number": "+1 555 010 1234",
        },
        follow_redirects=True,
    )
    assert response.status_code == 200
    assert b"Passenger dashboard" in response.data
    assert b"Find Rides" in response.data
    assert b"Offer Ride" not in response.data
    assert b"Switch to Driver Mode" in response.data


def test_new_account_switches_modes_without_creating_another_user(client, app):
    registration = client.post(
        "/register",
        data={
            "full_name": "Dual Mode User",
            "email": "dual-mode@example.com",
            "password": "SecurePassword123!",
            "confirm_password": "SecurePassword123!",
            "role": "admin",
            "phone_number": "555-0101",
        },
        follow_redirects=True,
    )
    assert registration.status_code == 200
    assert b"Passenger dashboard" in registration.data

    with app.app_context():
        user = User.query.filter_by(email="dual-mode@example.com").one()
        user_id = user.id
        assert user.role == "both"
        assert user.is_admin_account is False
        assert User.query.filter_by(email="dual-mode@example.com").count() == 1

    driver_mode = client.post(
        "/switch-mode", data={"mode": "driver"}, follow_redirects=True
    )
    assert driver_mode.status_code == 200
    assert b"Driver dashboard" in driver_mode.data
    assert b"Complete driver verification" in driver_mode.data
    assert b"Offer a ride" not in driver_mode.data

    blocked_creation = client.get("/rides/create", follow_redirects=True)
    assert b"Complete your vehicle details and receive driver verification" in blocked_creation.data
    with app.app_context():
        assert Ride.query.count() == 0

    passenger_mode = client.post(
        "/switch-mode", data={"mode": "passenger"}, follow_redirects=True
    )
    assert passenger_mode.status_code == 200
    assert b"Passenger dashboard" in passenger_mode.data

    with app.app_context():
        assert User.query.filter_by(email="dual-mode@example.com").count() == 1
        assert db.session.get(User, user_id).id == user_id


def test_duplicate_registration_is_rejected(client, app):
    with app.app_context():
        create_user("duplicate@example.com", "Existing User")

    response = client.post(
        "/register",
        data={
            "full_name": "Duplicate User",
            "email": "duplicate@example.com",
            "password": "SecurePassword123!",
            "confirm_password": "SecurePassword123!",
            "role": "passenger",
            "phone_number": "555-0101",
        },
    )
    assert response.status_code == 400
    assert b"account with this email already exists" in response.data


def test_login_attempts_are_rate_limited(client):
    for _ in range(5):
        response = client.post(
            "/login", data={"email": "missing@example.com", "password": "wrong"}
        )
        assert response.status_code == 401

    limited = client.post(
        "/login", data={"email": "missing@example.com", "password": "wrong"}
    )
    assert limited.status_code == 429


def test_create_ride_and_search(client, app):
    with app.app_context():
        create_user("driver@example.com", "Bob Driver", role="driver")
        create_user("searcher@example.com", "Passenger", role="passenger")

    login_as(client, "driver@example.com")
    tomorrow = (date.today() + timedelta(days=2)).isoformat()
    res = client.post(
        "/rides/create",
        data={
            "source_name": "Central Station",
            "source_lat": "12.9756",
            "source_lng": "77.6066",
            "destination_name": "Airport Terminal",
            "destination_lat": "13.1986",
            "destination_lng": "77.7066",
            "travel_date": tomorrow,
            "departure_time": "08:30",
            "total_seats": "3",
            "price_per_seat": "12.50",
            "distance_km": "35.4",
            "duration_minutes": "45",
            "encoded_polyline": json.dumps({
                "type": "LineString",
                "coordinates": [
                    [77.6066, 12.9756],
                    [77.7066, 13.1986],
                ],
            }),
        },
        follow_redirects=True,
    )
    assert res.status_code == 200
    assert b"Central Station" in res.data

    login_as(client, "searcher@example.com")
    search_res = client.get(
        "/rides/search?"
        "source=Central&source_lat=12.9756&source_lng=77.6066"
        "&destination=Airport&dest_lat=13.1986&dest_lng=77.7066"
        f"&travel_date={tomorrow}&seats=1"
    )
    assert search_res.status_code == 200
    assert b"Airport Terminal" in search_res.data
    assert b"Best Route Matches" in search_res.data
    assert b'id="search-route-summary"' in search_res.data

    no_coordinates_res = client.get(
        f"/rides/search?source=Central&travel_date={tomorrow}&seats=1"
    )
    assert no_coordinates_res.status_code == 200
    assert b"Choose pickup and drop-off locations" in no_coordinates_res.data
    assert b"Airport Terminal" not in no_coordinates_res.data

    unmatched_res = client.get(
        "/rides/search?"
        "source=Far&source_lat=40&source_lng=-120"
        "&destination=Elsewhere&dest_lat=41&dest_lng=-121"
        f"&travel_date={tomorrow}&seats=1"
    )
    assert unmatched_res.status_code == 200
    assert (
        b"No rides available for your selected route and travel date."
        in unmatched_res.data
    )

    zero_coordinate_res = client.get(
        f"/rides/search?source=Zero&source_lat=0&source_lng=0"
        f"&destination=Zero&dest_lat=0&dest_lng=0&travel_date={tomorrow}&seats=1"
    )
    assert zero_coordinate_res.status_code == 200
    assert b'id="search-source-lat" name="source_lat" value="0.0"' in zero_coordinate_res.data


def test_non_driver_cannot_start_ride(client, app):
    with app.app_context():
        driver = create_user("d@example.com", "Driver")
        other = create_user("p@example.com", "Passenger", role="passenger")
        ride = create_ride(driver)
        ride_id = ride.id

    login_as(client, "p@example.com")
    res = client.post(f"/rides/{ride_id}/start")
    assert res.status_code == 302
    assert res.headers["Location"].endswith("/dashboard")


def test_driver_cannot_access_passenger_ride_search(client, app):
    with app.app_context():
        create_user("driver-search@example.com", "Driver", role="driver")

    login_as(client, "driver-search@example.com")
    response = client.get("/rides/search")
    assert response.status_code == 302
    assert response.headers["Location"].endswith("/dashboard")


def test_unauthenticated_pages_and_apis_require_login(client):
    landing = client.get("/")
    assert landing.status_code == 200
    assert b"Share Your Journey, Save More, Travel Greener." in landing.data
    assert b'id="email"' not in landing.data
    assert b"About Us" in landing.data
    assert b"How It Works" in landing.data
    assert b"Features" in landing.data
    assert b"Contact" in landing.data
    assert b'href="/login"' in landing.data
    assert b'href="/register"' in landing.data
    assert b"/login?next=/dashboard" in landing.data

    for path in ("/dashboard", "/rides/search", "/rides/create"):
        response = client.get(path)
        assert response.status_code == 302
        assert "/login" in response.headers["Location"]

    for path in ("/api/maps/search?q=Central", "/api/maps/route"):
        response = client.get(path)
        assert response.status_code == 401
        assert response.get_json()["error"] == "Authentication is required."

    api_post = client.post(
        "/api/tracking/1/location",
        json={"latitude": 12.9, "longitude": 77.5},
    )
    assert api_post.status_code == 401
    assert api_post.get_json()["error"] == "Authentication is required."


def test_landing_find_ride_cta_returns_to_passenger_dashboard_after_login(client, app):
    with app.app_context():
        create_user("landing-passenger@example.com", "Passenger", role="passenger")

    response = client.post(
        "/login?next=/dashboard",
        data={"email": "landing-passenger@example.com", "password": "secret123"},
    )
    assert response.status_code == 302
    assert response.headers["Location"].endswith("/dashboard")
    dashboard = client.get(response.headers["Location"])
    assert b"Passenger dashboard" in dashboard.data


def test_passenger_mode_cannot_publish_ride_or_change_legacy_role(client, app):
    with app.app_context():
        passenger = create_user("secure-passenger@example.com", "Passenger", role="passenger")
        passenger_id = passenger.id

    login_as(client, "secure-passenger@example.com")
    response = client.post(
        "/rides/create",
        data={
            "source_name": "A",
            "destination_name": "B",
            "travel_date": "2027-01-01",
            "departure_time": "09:00",
            "total_seats": "1",
        },
    )
    assert response.status_code == 302
    assert response.headers["Location"].endswith("/dashboard")

    client.post(
        "/profile",
        data={
            "full_name": "Passenger",
            "role": "driver",
            "vehicle_make_model": "Unauthorized Car",
            "vehicle_plate": "BAD-123",
        },
    )
    with app.app_context():
        passenger = db.session.get(User, passenger_id)
        assert passenger.role == "passenger"
        assert passenger.vehicle_make_model == "Unauthorized Car"
        assert passenger.driver_verified is False


def test_driver_cannot_manage_another_drivers_ride(client, app):
    with app.app_context():
        owner = create_user("ride-owner@example.com", "Ride Owner", role="driver")
        other_driver = create_user("other-driver@example.com", "Other Driver", role="driver")
        ride = create_ride(owner)
        ride_id = ride.id

    login_as(client, "other-driver@example.com")
    assert client.post(f"/rides/{ride_id}/start").status_code == 403
    assert client.post(f"/rides/{ride_id}/complete").status_code == 403


def test_driver_can_edit_own_unbooked_scheduled_ride(client, app):
    with app.app_context():
        driver = create_user("edit-driver@example.com", "Edit Driver", role="driver")
        ride = create_ride(driver, total_seats=3)
        ride_id = ride.id

    login_as(client, "edit-driver@example.com")
    response = client.post(
        f"/rides/{ride_id}/edit",
        data={
            "travel_date": (date.today() + timedelta(days=4)).isoformat(),
            "departure_time": "10:30",
            "total_seats": "5",
            "price_per_seat": "22.50",
            "notes": "Updated meetup point",
        },
        follow_redirects=True,
    )
    assert response.status_code == 200
    with app.app_context():
        ride = db.session.get(Ride, ride_id)
        assert ride.total_seats == 5
        assert ride.available_seats == 5
        assert str(ride.price_per_seat) == "22.50"
        assert ride.notes == "Updated meetup point"


def test_scheduled_ride_cannot_be_edited_after_booking(client, app):
    with app.app_context():
        driver = create_user("locked-edit-driver@example.com", "Driver", role="driver")
        create_user("locked-edit-passenger@example.com", "Passenger", role="passenger")
        ride = create_ride(driver, total_seats=2)
        ride_id = ride.id

    login_as(client, "locked-edit-passenger@example.com")
    client.post(f"/rides/{ride_id}/book", data={"seats_booked": 1, "payment_method": "cash"})
    login_as(client, "locked-edit-driver@example.com")
    response = client.post(
        f"/rides/{ride_id}/edit",
        data={
            "travel_date": (date.today() + timedelta(days=5)).isoformat(),
            "departure_time": "11:30",
            "total_seats": "5",
            "price_per_seat": "22.50",
            "notes": "Changed after booking",
        },
    )
    assert response.status_code == 302
    with app.app_context():
        ride = db.session.get(Ride, ride_id)
        assert ride.total_seats == 2
        assert ride.available_seats == 1
        assert str(ride.price_per_seat) == "15.00"


def test_registration_rejects_weak_passwords_and_legacy_both_role(client):
    response = client.post(
        "/register",
        data={
            "full_name": "New User",
            "email": "new@example.com",
            "password": "password123",
            "confirm_password": "password123",
            "phone_number": "555-0101",
            "role": "both",
        },
    )
    assert response.status_code == 400
    assert b"Invalid role selected" not in response.data
    assert b"at least 12 characters" in response.data


def test_password_reset_token_is_single_use_and_updates_hash(client, app):
    with app.app_context():
        user = create_user("reset@example.com", "Reset User")
        token = "test-reset-token"
        db.session.add(
            PasswordResetToken(
                user_id=user.id,
                token_digest=PasswordResetToken.digest(token),
            )
        )
        db.session.commit()

    reset_url = f"/reset-password/{token}"
    assert client.get(reset_url).status_code == 200
    response = client.post(
        reset_url,
        data={
            "password": "NewSecurePassword123!",
            "confirm_password": "NewSecurePassword123!",
        },
    )
    assert response.status_code == 302
    with app.app_context():
        user = User.query.filter_by(email="reset@example.com").one()
        assert user.check_password("NewSecurePassword123!")

    assert client.get(reset_url).status_code == 400


def test_logout_invalidates_protected_page_and_api_access(client, app):
    with app.app_context():
        create_user("logout@example.com", "Logout User", role="passenger")
    login_as(client, "logout@example.com")
    assert client.get("/dashboard").status_code == 200
    assert client.post("/logout").status_code == 302
    assert client.get("/dashboard").status_code == 302
    assert client.get("/api/environmental-stats").status_code == 401
