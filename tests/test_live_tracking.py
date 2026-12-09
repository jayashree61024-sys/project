from app.extensions import db
from app.models import Notification, Ride, RideLocation
from tests.conftest import create_ride, create_user, login_as


def test_live_tracking_consent_authorization_and_completion_stop(client, app):
    with app.app_context():
        driver = create_user("driver@example.com", "Driver")
        pax = create_user("pax@example.com", "Booked Passenger")
        outsider = create_user("outsider@example.com", "Outsider")
        ride = create_ride(driver, total_seats=2)
        ride_id = ride.id

    login_as(client, "pax@example.com")
    client.post(f"/rides/{ride_id}/book", data={"seats_booked": 1, "payment_method": "cash"})

    # Outsider cannot view live tracking page or API
    login_as(client, "outsider@example.com")
    assert client.get(f"/tracking/{ride_id}").status_code == 403
    assert client.get(f"/api/tracking/{ride_id}/location").status_code == 403

    # Driver starts ride
    login_as(client, "driver@example.com", mode="driver")
    client.post(f"/rides/{ride_id}/start")

    # Cannot push location before explicit consent
    no_consent = client.post(
        f"/api/tracking/{ride_id}/location",
        json={"latitude": 12.9716, "longitude": 77.5946},
    )
    assert no_consent.status_code == 400

    # Enable tracking with explicit consent
    consent_res = client.post(
        f"/api/tracking/{ride_id}/consent",
        json={"enable": True},
    )
    assert consent_res.status_code == 200
    assert consent_res.get_json()["is_tracking_enabled"] is True

    # Invalid coordinates rejected
    bad_coords = client.post(
        f"/api/tracking/{ride_id}/location",
        json={"latitude": 120.0, "longitude": 77.59},
    )
    assert bad_coords.status_code == 400

    # Valid coordinates accepted
    good_coords = client.post(
        f"/api/tracking/{ride_id}/location",
        json={"latitude": 12.9716, "longitude": 77.5946, "accuracy": 10.0},
    )
    assert good_coords.status_code == 201

    # Confirmed passenger cannot push coordinates (403) but CAN view tracking
    login_as(client, "pax@example.com")
    assert (
        client.post(
            f"/api/tracking/{ride_id}/location",
            json={"latitude": 12.97, "longitude": 77.59},
        ).status_code
        == 403
    )
    assert client.get(f"/tracking/{ride_id}").status_code == 200
    loc_res = client.get(f"/api/tracking/{ride_id}/location")
    assert loc_res.status_code == 200
    loc_data = loc_res.get_json()
    assert loc_data["is_tracking_enabled"] is True
    assert loc_data["location"]["latitude"] == 12.9716

    # Completing ride automatically stops location sharing
    login_as(client, "driver@example.com", mode="driver")
    client.post(f"/rides/{ride_id}/complete")

    with app.app_context():
        ride = db.session.get(Ride, ride_id)
        assert ride.status == "completed"
        assert ride.is_tracking_enabled is False
        assert RideLocation.query.filter_by(ride_id=ride_id).count() == 0

    # Passenger polling after completion sees sharing disabled and no live coordinates
    login_as(client, "pax@example.com")
    after_res = client.get(f"/api/tracking/{ride_id}/location").get_json()
    assert after_res["ride_status"] == "completed"
    assert after_res["is_tracking_enabled"] is False
    assert after_res["location"] is None


def test_tracking_uses_separate_driver_and_passenger_sessions(app):
    with app.app_context():
        driver = create_user("separate-driver@example.com", "Separate Driver")
        pax = create_user("separate-pax@example.com", "Separate Passenger")
        create_user("separate-outsider@example.com", "Outsider")
        ride = create_ride(driver, total_seats=2)
        ride_id = ride.id
        passenger_id = pax.id

    driver_client = app.test_client()
    passenger_client = app.test_client()
    outsider_client = app.test_client()

    login_as(passenger_client, "separate-pax@example.com")
    passenger_client.post(f"/rides/{ride_id}/book", data={"seats_booked": 1, "payment_method": "cash"})

    login_as(driver_client, "separate-driver@example.com", mode="driver")
    driver_client.post(f"/rides/{ride_id}/start")
    start_response = driver_client.post(
        f"/tracking/start/{ride_id}",
        data={"consent": "yes"},
        follow_redirects=True,
    )
    assert start_response.status_code == 200
    dashboard = driver_client.get("/my-rides")
    assert dashboard.status_code == 200
    assert b"Sharing active" in dashboard.data

    update_response = driver_client.post(
        f"/api/tracking/{ride_id}/location",
        json={"latitude": 12.9716, "longitude": 77.5946},
    )
    assert update_response.status_code == 201

    login_as(passenger_client, "separate-pax@example.com")
    passenger_location = passenger_client.get(f"/api/tracking/{ride_id}/location")
    assert passenger_location.status_code == 200
    assert passenger_location.get_json()["location"]["longitude"] == 77.5946

    login_as(outsider_client, "separate-outsider@example.com")
    assert outsider_client.get(f"/api/tracking/{ride_id}/location").status_code == 403

    login_as(driver_client, "separate-driver@example.com", mode="driver")
    stop_response = driver_client.post(
        f"/tracking/stop/{ride_id}",
        follow_redirects=True,
    )
    assert stop_response.status_code == 200

    passenger_location = passenger_client.get(f"/api/tracking/{ride_id}/location")
    assert passenger_location.status_code == 200
    assert passenger_location.get_json()["location"] is None

    with app.app_context():
        assert RideLocation.query.filter_by(ride_id=ride_id).count() == 0
        assert Notification.query.filter_by(
            user_id=passenger_id,
            notification_type="tracking_started",
            related_ride_id=ride_id,
        ).count() == 1
        assert Notification.query.filter_by(
            user_id=passenger_id,
            notification_type="tracking_stopped",
            related_ride_id=ride_id,
        ).count() == 1


def test_driver_cancellation_clears_live_location_and_notifies_passenger(app):
    with app.app_context():
        driver = create_user("cancel-track-driver@example.com", "Driver")
        pax = create_user("cancel-track-pax@example.com", "Passenger")
        ride = create_ride(driver, total_seats=2)
        ride_id = ride.id
        passenger_id = pax.id

    driver_client = app.test_client()
    passenger_client = app.test_client()
    login_as(passenger_client, "cancel-track-pax@example.com")
    passenger_client.post(f"/rides/{ride_id}/book", data={"seats_booked": 1, "payment_method": "cash"})

    login_as(driver_client, "cancel-track-driver@example.com", mode="driver")
    driver_client.post(f"/rides/{ride_id}/start")
    driver_client.post(f"/api/tracking/{ride_id}/consent", json={"enable": True})
    assert driver_client.post(
        f"/api/tracking/{ride_id}/location",
        json={"latitude": 12.9716, "longitude": 77.5946},
    ).status_code == 201

    driver_client.post(f"/rides/{ride_id}/cancel", data={"reason": "Vehicle issue"})

    with app.app_context():
        ride = db.session.get(Ride, ride_id)
        assert ride.status == "cancelled"
        assert ride.is_tracking_enabled is False
        assert RideLocation.query.filter_by(ride_id=ride_id).count() == 0
        assert Notification.query.filter_by(
            user_id=passenger_id,
            notification_type="tracking_stopped",
            related_ride_id=ride_id,
        ).count() == 1

    login_as(passenger_client, "cancel-track-pax@example.com")
    response = passenger_client.get(f"/api/tracking/{ride_id}/location")
    assert response.status_code == 403
