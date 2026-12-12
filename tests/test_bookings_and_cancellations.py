from app.extensions import db
import hashlib
import hmac

from app.models import Booking, Cancellation, Notification, Payment, Ride
from tests.conftest import create_ride, create_user, login_as


def test_booking_rechecks_passenger_route_direction(client, app):
    with app.app_context():
        driver = create_user("route-booking-driver@example.com", "Driver")
        create_user("route-booking-passenger@example.com", "Passenger")
        ride = create_ride(driver, total_seats=2)
        ride_id = ride.id
        route_points = (
            (ride.source_lat, ride.source_lng),
            (ride.destination_lat, ride.destination_lng),
        )

    login_as(client, "route-booking-passenger@example.com")
    invalid = client.post(
        f"/rides/{ride_id}/book",
        data={
            "seats_booked": 1,
            "payment_method": "cash",
            "pickup_lat": route_points[1][0],
            "pickup_lng": route_points[1][1],
            "dropoff_lat": route_points[0][0],
            "dropoff_lng": route_points[0][1],
        },
        follow_redirects=True,
    )
    assert b"saved route cannot accommodate" in invalid.data
    with app.app_context():
        assert db.session.get(Ride, ride_id).available_seats == 2
        assert Booking.query.filter_by(ride_id=ride_id).count() == 0

    valid = client.post(
        f"/rides/{ride_id}/book",
        data={
            "seats_booked": 1,
            "payment_method": "cash",
            "pickup_lat": route_points[0][0],
            "pickup_lng": route_points[0][1],
            "dropoff_lat": route_points[1][0],
            "dropoff_lng": route_points[1][1],
        },
        follow_redirects=True,
    )
    assert b"Booking confirmed" in valid.data


def test_booking_only_allows_full_ride_without_saved_geometry(client, app):
    with app.app_context():
        driver = create_user("missing-geometry-driver@example.com", "Driver")
        create_user("missing-geometry-passenger@example.com", "Passenger")
        ride = create_ride(driver, total_seats=2)
        ride.encoded_polyline = None
        ride_id = ride.id
        pickup = (ride.source_lat, ride.source_lng)
        dropoff = (ride.destination_lat, ride.destination_lng)
        subroute_dropoff = (
            (ride.source_lat + ride.destination_lat) / 2,
            (ride.source_lng + ride.destination_lng) / 2,
        )
        db.session.commit()

    login_as(client, "missing-geometry-passenger@example.com")
    subroute_response = client.post(
        f"/rides/{ride_id}/book",
        data={
            "seats_booked": 1,
            "payment_method": "cash",
            "pickup_lat": pickup[0],
            "pickup_lng": pickup[1],
            "dropoff_lat": subroute_dropoff[0],
            "dropoff_lng": subroute_dropoff[1],
        },
        follow_redirects=True,
    )
    assert b"saved route cannot accommodate" in subroute_response.data
    with app.app_context():
        assert db.session.get(Ride, ride_id).available_seats == 2
        assert Booking.query.filter_by(ride_id=ride_id).count() == 0

    full_ride_response = client.post(
        f"/rides/{ride_id}/book",
        data={
            "seats_booked": 1,
            "payment_method": "cash",
            "pickup_lat": pickup[0],
            "pickup_lng": pickup[1],
            "dropoff_lat": dropoff[0],
            "dropoff_lng": dropoff[1],
        },
        follow_redirects=True,
    )
    assert b"Booking confirmed" in full_ride_response.data


def test_booking_prevents_overbooking_duplicate_and_self_booking(client, app):
    with app.app_context():
        driver = create_user("driver@example.com", "Driver One")
        pax1 = create_user("pax1@example.com", "Pax One")
        pax2 = create_user("pax2@example.com", "Pax Two")
        ride = create_ride(driver, total_seats=2)
        ride_id = ride.id

    # Driver in Passenger Mode still cannot book their own ride
    login_as(client, "driver@example.com")
    res = client.post(f"/rides/{ride_id}/book", data={"seats_booked": 1, "payment_method": "cash"}, follow_redirects=True)
    assert b"Drivers cannot book seats on their own ride" in res.data

    # Passenger 1 books 2 seats
    login_as(client, "pax1@example.com")
    res = client.post(f"/rides/{ride_id}/book", data={"seats_booked": 2, "payment_method": "cash"}, follow_redirects=True)
    assert b"Booking confirmed" in res.data

    # Duplicate booking by Passenger 1 rejected
    res = client.post(f"/rides/{ride_id}/book", data={"seats_booked": 1, "payment_method": "cash"}, follow_redirects=True)
    assert b"already have a confirmed booking" in res.data

    # Passenger 2 cannot overbook remaining 0 seats
    login_as(client, "pax2@example.com")
    res = client.post(f"/rides/{ride_id}/book", data={"seats_booked": 1, "payment_method": "cash"}, follow_redirects=True)
    assert b"Not enough available seats" in res.data

    with app.app_context():
        ride = db.session.get(Ride, ride_id)
        assert ride.available_seats == 0
        assert Booking.query.filter_by(ride_id=ride_id, status="confirmed").count() == 1


def test_cancelled_booking_can_be_rebooked_but_duplicate_passenger_booking_is_blocked(client, app):
    with app.app_context():
        driver = create_user("rebook-driver@example.com", "Rebook Driver", role="driver")
        ananya = create_user(
            "demo.passenger1@ridelink.test",
            "Ananya Rao",
            role="passenger",
        )
        rohan = create_user(
            "demo.passenger2@ridelink.test",
            "Rohan Kumar",
            role="passenger",
        )
        ride = create_ride(
            driver,
            source_name="Electronic City",
            destination_name="Koramangala",
            total_seats=2,
        )
        ride_id = ride.id
        ride_date = ride.travel_date.isoformat()
        ananya_id = ananya.id
        rohan_id = rohan.id

    login_as(client, "demo.passenger1@ridelink.test")
    first = client.post(
        f"/rides/{ride_id}/book",
        data={"seats_booked": 1, "payment_method": "cash"},
        follow_redirects=True,
    )
    assert b"Booking confirmed" in first.data

    details = client.get(f"/rides/{ride_id}")
    assert b"Already Booked" in details.data
    assert b"Confirm Booking" not in details.data
    search_results = client.get(
        "/rides/search",
        query_string={
            "source": "Electronic City",
            "destination": "Koramangala",
            "travel_date": ride_date,
            "seats": 1,
        },
    )
    assert b"Already Booked" in search_results.data

    duplicate = client.post(
        f"/rides/{ride_id}/book",
        data={"seats_booked": 1, "payment_method": "cash"},
        follow_redirects=True,
    )
    assert b"already have a confirmed booking" in duplicate.data

    with app.app_context():
        booking = Booking.query.filter_by(
            ride_id=ride_id,
            passenger_id=ananya_id,
            status="confirmed",
        ).one()
        booking_id = booking.id

    cancelled = client.post(
        f"/bookings/{booking_id}/cancel",
        data={"reason": "Plans changed"},
        follow_redirects=True,
    )
    assert cancelled.status_code == 200

    details = client.get(f"/rides/{ride_id}")
    assert b"Already Booked" not in details.data
    assert b"Confirm Booking" in details.data

    rebooked = client.post(
        f"/rides/{ride_id}/book",
        data={"seats_booked": 1, "payment_method": "cash"},
        follow_redirects=True,
    )
    assert b"Booking confirmed" in rebooked.data

    login_as(client, "demo.passenger2@ridelink.test")
    rohan_booking = client.post(
        f"/rides/{ride_id}/book",
        data={"seats_booked": 1, "payment_method": "cash"},
        follow_redirects=True,
    )
    assert b"Booking confirmed" in rohan_booking.data
    rohan_details = client.get(f"/rides/{ride_id}")
    assert b"Already Booked" in rohan_details.data

    with app.app_context():
        ride = db.session.get(Ride, ride_id)
        assert ride.available_seats == 0
        assert Booking.query.filter_by(
            ride_id=ride_id,
            passenger_id=ananya_id,
            status="confirmed",
        ).count() == 1
        assert Booking.query.filter_by(
            ride_id=ride_id,
            passenger_id=rohan_id,
            status="confirmed",
        ).count() == 1


def test_past_scheduled_ride_cannot_be_booked(client, app):
    from datetime import date, timedelta

    with app.app_context():
        driver = create_user("past-ride-driver@example.com", "Driver", role="driver")
        create_user("past-ride-passenger@example.com", "Passenger", role="passenger")
        ride = create_ride(driver, total_seats=2)
        ride.travel_date = date.today() - timedelta(days=1)
        ride_id = ride.id
        db.session.commit()

    login_as(client, "past-ride-passenger@example.com")
    details = client.get(f"/rides/{ride_id}")
    assert b"already departed and is no longer available" in details.data
    assert b"Book This Ride" not in details.data

    response = client.post(
        f"/rides/{ride_id}/book",
        data={"seats_booked": 1, "payment_method": "cash"},
        follow_redirects=True,
    )
    assert b"already departed and is no longer available for booking" in response.data
    with app.app_context():
        assert Booking.query.filter_by(ride_id=ride_id).count() == 0
        assert Payment.query.count() == 0
        assert db.session.get(Ride, ride_id).available_seats == 2


def test_booking_saves_selected_payment_method_and_rejects_invalid_method(client, app):
    with app.app_context():
        driver = create_user("payment-driver@example.com", "Driver")
        create_user("payment-pax@example.com", "Passenger")
        ride = create_ride(driver, total_seats=2)
        ride_id = ride.id

    login_as(client, "payment-pax@example.com")
    invalid = client.post(
        f"/rides/{ride_id}/book",
        data={"seats_booked": 1, "payment_method": "card"},
        follow_redirects=True,
    )
    assert b"Choose cash or UPI" in invalid.data

    missing = client.post(
        f"/rides/{ride_id}/book",
        data={"seats_booked": 1},
        follow_redirects=True,
    )
    assert b"Choose cash or UPI" in missing.data

    with app.app_context():
        assert Booking.query.filter_by(ride_id=ride_id).count() == 0
        assert db.session.get(Ride, ride_id).available_seats == 2

    booked = client.post(
        f"/rides/{ride_id}/book",
        data={"seats_booked": 1, "payment_method": "upi"},
        follow_redirects=True,
    )
    assert b"UPI" in booked.data
    bookings_page = client.get("/my-rides")
    payment_history = client.get("/payment-history", follow_redirects=True)
    assert b"UPI payment" in bookings_page.data
    assert b"UPI" in payment_history.data

    with app.app_context():
        booking = Booking.query.filter_by(ride_id=ride_id).one()
        assert booking.payment_method == "upi"
        assert booking.payment.payment_status == "pending"


def test_passenger_cancellation_releases_seats_and_logs_history(client, app):
    with app.app_context():
        driver = create_user("driver@example.com", "Driver One")
        pax = create_user("pax@example.com", "Pax One")
        ride = create_ride(driver, total_seats=3)
        ride_id = ride.id

    login_as(client, "pax@example.com")
    client.post(f"/rides/{ride_id}/book", data={"seats_booked": 2, "payment_method": "cash"}, follow_redirects=True)

    with app.app_context():
        booking = Booking.query.filter_by(ride_id=ride_id).first()
        booking_id = booking.id
        assert db.session.get(Ride, ride_id).available_seats == 1

    res = client.post(
        f"/bookings/{booking_id}/cancel",
        data={"reason": "Plans changed"},
        follow_redirects=True,
    )
    assert res.status_code == 200

    with app.app_context():
        ride = db.session.get(Ride, ride_id)
        booking = db.session.get(Booking, booking_id)
        cancellation = Cancellation.query.filter_by(booking_id=booking_id).first()
        assert ride.available_seats == 3
        assert booking.status == "cancelled"
        assert booking.payment.payment_status == "cancelled"
        assert cancellation is not None
        assert cancellation.seats_released == 2
        assert cancellation.cancelled_by_role == "passenger"
        assert Notification.query.filter_by(user_id=ride.driver_id).count() >= 2


def test_ajax_cancellation_returns_status_and_alternative_link(client, app):
    with app.app_context():
        driver = create_user("ajax-cancel-driver@example.com", "Driver", role="driver")
        create_user("ajax-cancel-passenger@example.com", "Passenger", role="passenger")
        ride = create_ride(driver, total_seats=2)
        ride_id = ride.id

    login_as(client, "ajax-cancel-passenger@example.com")
    client.post(f"/rides/{ride_id}/book", data={"seats_booked": 1, "payment_method": "cash"})
    with app.app_context():
        booking_id = Booking.query.filter_by(ride_id=ride_id).one().id

    response = client.post(
        f"/bookings/{booking_id}/cancel",
        data={"reason": "Plans changed"},
        headers={"Accept": "application/json"},
    )
    assert response.status_code == 200
    result = response.get_json()
    assert result["status"] == "cancelled"
    assert "seat is available again" in result["message"]
    assert result["alternative_url"].startswith("/alternatives/")
    with app.app_context():
        assert db.session.get(Booking, booking_id).status == "cancelled"


def test_passenger_dashboard_and_booking_history_show_cancellation_details(client, app):
    with app.app_context():
        driver = create_user("visible-cancel-driver@example.com", "Visible Driver", role="driver")
        create_user("visible-cancel-passenger@example.com", "Passenger", role="passenger")
        ride = create_ride(driver, total_seats=2)
        ride_id = ride.id

    login_as(client, "visible-cancel-passenger@example.com")
    client.post(f"/rides/{ride_id}/book", data={"seats_booked": 1, "payment_method": "cash"})

    dashboard = client.get("/dashboard")
    assert b"Cancel Booking" in dashboard.data
    assert b"Visible Driver" in dashboard.data
    assert b"Payment:" in dashboard.data

    history = client.get("/my-rides")
    assert b"Cancel Booking" in history.data
    assert b"Pickup:" in history.data
    assert b"Destination:" in history.data
    assert b"Payment status:" in history.data
    assert b"bookingCancellationModal" in history.data


def test_passenger_cancellation_cannot_be_repeated(client, app):
    with app.app_context():
        driver = create_user("duplicate-cancel-driver@example.com", "Driver", role="driver")
        create_user("duplicate-cancel-passenger@example.com", "Passenger", role="passenger")
        ride = create_ride(driver, total_seats=3)
        ride_id = ride.id

    login_as(client, "duplicate-cancel-passenger@example.com")
    client.post(f"/rides/{ride_id}/book", data={"seats_booked": 2, "payment_method": "cash"})
    with app.app_context():
        booking_id = Booking.query.filter_by(ride_id=ride_id).one().id

    first = client.post(f"/bookings/{booking_id}/cancel")
    assert first.status_code == 302
    second = client.post(f"/bookings/{booking_id}/cancel", follow_redirects=True)
    assert b"Only confirmed bookings can be cancelled" in second.data

    with app.app_context():
        assert db.session.get(Ride, ride_id).available_seats == 3
        assert Cancellation.query.filter_by(booking_id=booking_id).count() == 1


def test_completed_or_past_ride_bookings_cannot_be_cancelled(client, app):
    with app.app_context():
        driver = create_user("completed-cancel-driver@example.com", "Driver", role="driver")
        create_user("completed-cancel-passenger@example.com", "Passenger", role="passenger")
        ride = create_ride(driver, total_seats=2)
        ride_id = ride.id

    login_as(client, "completed-cancel-passenger@example.com")
    client.post(f"/rides/{ride_id}/book", data={"seats_booked": 1, "payment_method": "cash"})
    with app.app_context():
        booking = Booking.query.filter_by(ride_id=ride_id).one()
        booking_id = booking.id
        booking.ride.status = "completed"
        booking.ride.status = "completed"
        db.session.commit()

    response = client.post(f"/bookings/{booking_id}/cancel", follow_redirects=True)
    assert b"scheduled rides" in response.data
    with app.app_context():
        assert Cancellation.query.filter_by(booking_id=booking_id).count() == 0


def test_past_scheduled_ride_booking_is_not_cancellable(client, app):
    from datetime import date, timedelta

    with app.app_context():
        driver = create_user("past-cancel-driver@example.com", "Driver", role="driver")
        passenger = create_user("past-cancel-passenger@example.com", "Passenger", role="passenger")
        ride = create_ride(driver, total_seats=2)
        ride_id = ride.id

    login_as(client, "past-cancel-passenger@example.com")
    client.post(f"/rides/{ride_id}/book", data={"seats_booked": 1, "payment_method": "cash"})
    with app.app_context():
        booking = Booking.query.filter_by(ride_id=ride_id).one()
        booking_id = booking.id
        booking.ride.travel_date = date.today() - timedelta(days=1)
        db.session.commit()

    response = client.post(f"/bookings/{booking_id}/cancel", follow_redirects=True)
    assert b"no longer eligible for cancellation" in response.data
    with app.app_context():
        assert db.session.get(Booking, booking_id).status == "confirmed"


def test_passenger_cannot_cancel_another_passengers_booking(client, app):
    with app.app_context():
        driver = create_user("private-booking-driver@example.com", "Driver", role="driver")
        passenger = create_user("private-booking-passenger@example.com", "Passenger", role="passenger")
        other = create_user("private-booking-other@example.com", "Other Passenger", role="passenger")
        passenger_id = passenger.id
        ride = create_ride(driver, total_seats=2)
        ride_id = ride.id

    login_as(client, "private-booking-passenger@example.com")
    client.post(f"/rides/{ride_id}/book", data={"seats_booked": 1, "payment_method": "cash"})
    with app.app_context():
        booking = Booking.query.filter_by(passenger_id=passenger_id, ride_id=ride_id).one()
        booking_id = booking.id

    login_as(client, "private-booking-other@example.com")
    response = client.post(f"/bookings/{booking_id}/cancel", follow_redirects=True)
    assert b"not authorized" in response.data
    with app.app_context():
        assert db.session.get(Booking, booking_id).status == "confirmed"


def test_driver_cancellation_notifies_passengers(client, app):
    with app.app_context():
        driver = create_user("driver@example.com", "Driver")
        pax = create_user("pax@example.com", "Passenger")
        ride = create_ride(driver, total_seats=3)
        ride_id = ride.id
        pax_id = pax.id

    login_as(client, "pax@example.com")
    client.post(f"/rides/{ride_id}/book", data={"seats_booked": 1, "payment_method": "cash"}, follow_redirects=True)

    login_as(client, "driver@example.com")
    res = client.post(f"/rides/{ride_id}/cancel", data={"reason": "Car trouble"}, follow_redirects=True)
    assert res.status_code == 200

    with app.app_context():
        ride = db.session.get(Ride, ride_id)
        assert ride.status == "cancelled"
        booking = Booking.query.filter_by(ride_id=ride_id).one()
        assert booking.payment.payment_status == "cancelled"
        notif = Notification.query.filter_by(
            user_id=pax_id, notification_type="ride_cancelled"
        ).first()
        assert notif is not None
        assert "/alternatives/" in notif.action_url


def test_cash_payment_is_pending_until_driver_confirms(client, app):
    with app.app_context():
        driver = create_user("cash-driver@example.com", "Cash Driver")
        create_user("cash-pax@example.com", "Cash Passenger")
        ride = create_ride(driver, total_seats=2)
        ride_id = ride.id

    login_as(client, "cash-pax@example.com")
    client.post(
        f"/rides/{ride_id}/book",
        data={"seats_booked": 1, "payment_method": "cash"},
        follow_redirects=True,
    )

    with app.app_context():
        payment = Payment.query.one()
        booking_id = payment.booking_id
        assert payment.payment_method == "cash"
        assert payment.payment_status == "pending"

    login_as(client, "cash-pax@example.com")
    unauthorized = client.post(
        f"/payments/{booking_id}/cash-confirm", follow_redirects=True
    )
    assert b"Only the ride driver" in unauthorized.data

    login_as(client, "cash-driver@example.com")
    confirmed = client.post(
        f"/payments/{booking_id}/cash-confirm", follow_redirects=True
    )
    assert b"confirmed as received" in confirmed.data

    with app.app_context():
        payment = Payment.query.one()
        assert payment.payment_status == "paid"
        assert payment.payment_date is not None


def test_upi_signature_verification_marks_payment_paid(client, app):
    app.config["RAZORPAY_KEY_SECRET"] = "test-secret"
    with app.app_context():
        driver = create_user("upi-driver@example.com", "UPI Driver")
        create_user("upi-pax@example.com", "UPI Passenger")
        ride = create_ride(driver, total_seats=2)
        ride_id = ride.id

    login_as(client, "upi-pax@example.com")
    client.post(
        f"/rides/{ride_id}/book",
        data={"seats_booked": 1, "payment_method": "upi"},
        follow_redirects=True,
    )

    with app.app_context():
        payment = Payment.query.one()
        booking_id = payment.booking_id
        payment.gateway_order_id = "order_test"
        db.session.commit()

    login_as(client, "upi-pax@example.com")
    payment_id = "pay_test"
    signed = "order_test|pay_test"
    signature = hmac.new(
        b"test-secret", signed.encode("utf-8"), hashlib.sha256
    ).hexdigest()
    response = client.post(
        f"/payments/{booking_id}/upi/verify",
        json={
            "razorpay_order_id": "order_test",
            "razorpay_payment_id": payment_id,
            "razorpay_signature": signature,
        },
    )
    assert response.status_code == 200
    assert response.get_json()["status"] == "paid"

    duplicate = client.post(
        f"/payments/{booking_id}/upi/verify",
        json={
            "razorpay_order_id": "order_test",
            "razorpay_payment_id": payment_id,
            "razorpay_signature": signature,
        },
    )
    assert duplicate.status_code == 200

    with app.app_context():
        payment = Payment.query.one()
        assert payment.payment_status == "paid"
        assert payment.transaction_id == payment_id


def test_cancelled_upi_booking_cannot_be_marked_paid(client, app):
    app.config["RAZORPAY_KEY_SECRET"] = "test-secret"
    with app.app_context():
        driver = create_user(
            "cancelled-upi-driver@example.com", "Driver", role="driver"
        )
        create_user(
            "cancelled-upi-passenger@example.com", "Passenger", role="passenger"
        )
        ride = create_ride(driver, total_seats=2)
        ride_id = ride.id

    login_as(client, "cancelled-upi-passenger@example.com")
    client.post(
        f"/rides/{ride_id}/book",
        data={"seats_booked": 1, "payment_method": "upi"},
    )
    with app.app_context():
        booking = Booking.query.filter_by(ride_id=ride_id).one()
        booking_id = booking.id
        booking.payment.gateway_order_id = "order_cancelled"
        db.session.commit()

    cancellation = client.post(f"/bookings/{booking_id}/cancel")
    assert cancellation.status_code == 302

    payment_id = "pay_after_cancellation"
    signed_data = f"order_cancelled|{payment_id}".encode("utf-8")
    signature = hmac.new(
        b"test-secret", signed_data, hashlib.sha256
    ).hexdigest()
    order = client.post(f"/payments/{booking_id}/upi/order")
    assert order.status_code == 400
    assert "no longer active" in order.get_json()["error"]

    verification = client.post(
        f"/payments/{booking_id}/upi/verify",
        json={
            "razorpay_order_id": "order_cancelled",
            "razorpay_payment_id": payment_id,
            "razorpay_signature": signature,
        },
    )
    assert verification.status_code == 400
    assert "no longer active" in verification.get_json()["error"]

    with app.app_context():
        booking = db.session.get(Booking, booking_id)
        assert booking.status == "cancelled"
        assert booking.payment.payment_status == "cancelled"
        assert booking.payment.transaction_id is None
