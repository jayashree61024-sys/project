from datetime import date, timedelta
from app.models import Ride, User
from tests.conftest import create_ride, create_user, login_as


def test_register_and_login_flow(client, app):
    res = client.post(
        "/register",
        data={
            "full_name": "Alice Driver",
            "email": "alice@example.com",
            "password": "password123",
            "confirm_password": "password123",
            "role": "both",
            "phone_number": "555-0101",
            "vehicle_make_model": "Honda Civic",
        },
        follow_redirects=True,
    )
    assert res.status_code == 200
    assert b"Alice Driver" in res.data

    with app.app_context():
        user = User.query.filter_by(email="alice@example.com").first()
        assert user is not None
        assert user.check_password("password123")


def test_create_ride_and_search(client, app):
    with app.app_context():
        driver = create_user("driver@example.com", "Bob Driver")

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
        },
        follow_redirects=True,
    )
    assert res.status_code == 200
    assert b"Central Station" in res.data

    search_res = client.get("/rides/search?source=Central")
    assert search_res.status_code == 200
    assert b"Airport Terminal" in search_res.data


def test_non_driver_cannot_start_ride(client, app):
    with app.app_context():
        driver = create_user("d@example.com", "Driver")
        other = create_user("p@example.com", "Passenger", role="passenger")
        ride = create_ride(driver)
        ride_id = ride.id

    login_as(client, "p@example.com")
    res = client.post(f"/rides/{ride_id}/start")
    assert res.status_code == 403
