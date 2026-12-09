from datetime import time
from app.extensions import db
from app.models import Booking, Cancellation, Ride
from tests.conftest import create_ride, create_user, login_as


def test_alternative_rides_ranked_and_require_passenger_confirmation(client, app):
    with app.app_context():
        d1 = create_user("d1@example.com", "Driver 1")
        d2 = create_user("d2@example.com", "Driver 2")
        d3 = create_user("d3@example.com", "Driver 3")
        pax = create_user("pax@example.com", "Passenger")

        orig_ride = create_ride(d1, total_seats=3, departure_time=time(9, 0), price_per_seat="15.00")
        # Good match nearby
        alt_good = create_ride(
            d2,
            source_name="Bengaluru Indiranagar",
            source_lat=12.9784,
            source_lng=77.6408,
            destination_name="Mysuru City",
            destination_lat=12.2958,
            destination_lng=76.6394,
            departure_time=time(9, 30),
            total_seats=3,
            price_per_seat="14.00",
        )
        # Too far away (different city)
        _alt_far = create_ride(
            d3,
            source_name="Mumbai",
            source_lat=19.0760,
            source_lng=72.8777,
            destination_name="Pune",
            destination_lat=18.5204,
            destination_lng=73.8567,
            total_seats=3,
        )
        orig_id = orig_ride.id
        alt_good_id = alt_good.id
        pax_id = pax.id

    login_as(client, "pax@example.com")
    client.post(f"/rides/{orig_id}/book", data={"seats_booked": 2, "payment_method": "cash"}, follow_redirects=True)
    with app.app_context():
        booking_id = Booking.query.filter_by(ride_id=orig_id, passenger_id=pax_id).first().id

    res = client.post(f"/bookings/{booking_id}/cancel", follow_redirects=True)
    assert res.status_code == 200
    assert b"Bengaluru Indiranagar" in res.data
    assert b"Mumbai" not in res.data

    # Crucial check: cancelling must NOT automatically book the alternative ride
    with app.app_context():
        assert Booking.query.filter_by(ride_id=alt_good_id, passenger_id=pax_id, status="confirmed").first() is None
        cancellation = Cancellation.query.filter_by(booking_id=booking_id).first()
        cancellation_id = cancellation.id
        assert cancellation.alternative_status == "pending_selection"

    missing_method = client.post(
        f"/alternatives/{cancellation_id}/confirm",
        data={"target_ride_id": alt_good_id},
        follow_redirects=True,
    )
    assert b"Choose cash or UPI" in missing_method.data
    with app.app_context():
        assert Booking.query.filter_by(
            ride_id=alt_good_id, passenger_id=pax_id, status="confirmed"
        ).first() is None

    # Now passenger explicitly confirms the alternative ride
    confirm_res = client.post(
        f"/alternatives/{cancellation_id}/confirm",
        data={"target_ride_id": alt_good_id, "payment_method": "cash"},
        follow_redirects=True,
    )
    assert confirm_res.status_code == 200
    assert b"Alternative ride confirmed and booked" in confirm_res.data

    with app.app_context():
        new_booking = Booking.query.filter_by(
            ride_id=alt_good_id, passenger_id=pax_id, status="confirmed"
        ).first()
        assert new_booking is not None
        assert new_booking.seats_booked == 2
        assert new_booking.rebooked_from_cancellation_id == cancellation_id
        assert db.session.get(Ride, alt_good_id).available_seats == 1
        assert db.session.get(Cancellation, cancellation_id).alternative_status == "confirmed"
