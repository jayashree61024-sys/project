import json
from datetime import date, datetime, time, timedelta, timezone

from app.extensions import db
from app.models import Booking, Ride
from app.services.route_matching_service import find_matching_rides
from tests.conftest import create_ride, create_user, login_as


def _set_route_geometry(ride, longitude_latitude_points):
    ride.encoded_polyline = json.dumps(
        {
            "type": "LineString",
            "coordinates": longitude_latitude_points,
        }
    )
    db.session.commit()


def test_route_matching_requires_overlap_direction_and_detour_limits(app):
    travel_date = date.today() + timedelta(days=1)
    with app.app_context():
        driver = create_user("route-driver@example.com", role="driver")
        route_ride = create_ride(
            driver,
            source_lat=0,
            source_lng=0,
            destination_lat=0,
            destination_lng=10,
            travel_date=travel_date,
            departure_time=time(9),
        )
        _set_route_geometry(route_ride, [[0, 0], [10, 0]])

        no_geometry_ride = create_ride(
            driver,
            source_lat=0,
            source_lng=0,
            destination_lat=0,
            destination_lng=10,
            travel_date=travel_date,
            departure_time=time(10),
        )
        no_geometry_ride.encoded_polyline = None
        db.session.commit()

        matches = find_matching_rides(
            pickup_lat=0.02,
            pickup_lng=2,
            dropoff_lat=0.02,
            dropoff_lng=8,
            travel_date=travel_date,
            seats=1,
        )
        assert [match.ride.id for match in matches] == [route_ride.id]
        assert matches[0].pickup_detour_km < 5
        assert matches[0].dropoff_detour_km < 5
        assert matches[0].segment_distance_km > 0
        assert find_matching_rides(
            passenger_id=driver.id,
            pickup_lat=0.02,
            pickup_lng=2,
            dropoff_lat=0.02,
            dropoff_lng=8,
            travel_date=travel_date,
            seats=1,
        ) == []

        reverse_matches = find_matching_rides(
            pickup_lat=0,
            pickup_lng=8,
            dropoff_lat=0,
            dropoff_lng=2,
            travel_date=travel_date,
            seats=1,
        )
        assert reverse_matches == []

        one_endpoint_only = find_matching_rides(
            pickup_lat=0,
            pickup_lng=2,
            dropoff_lat=0.1,
            dropoff_lng=8,
            travel_date=travel_date,
            seats=1,
        )
        assert one_endpoint_only == []

        beyond_detour_limit = find_matching_rides(
            pickup_lat=0.06,
            pickup_lng=2,
            dropoff_lat=0.06,
            dropoff_lng=8,
            travel_date=travel_date,
            seats=1,
        )
        assert beyond_detour_limit == []


def test_route_matching_applies_departure_seat_date_and_status_filters(app):
    travel_date = date.today() + timedelta(days=1)
    with app.app_context():
        driver = create_user("route-filters-driver@example.com", role="driver")
        ride = create_ride(
            driver,
            source_lat=0,
            source_lng=0,
            destination_lat=0,
            destination_lng=10,
            total_seats=2,
            travel_date=travel_date,
            departure_time=time(9),
        )
        _set_route_geometry(ride, [[0, 0], [10, 0]])

        match_args = {
            "pickup_lat": 0,
            "pickup_lng": 2,
            "dropoff_lat": 0,
            "dropoff_lng": 8,
            "travel_date": travel_date,
            "seats": 1,
        }
        assert len(
            find_matching_rides(
                **match_args,
                preferred_departure_time=time(10),
                departure_tolerance_minutes=60,
            )
        ) == 1
        assert find_matching_rides(
            **match_args,
            preferred_departure_time=time(12),
            departure_tolerance_minutes=60,
        ) == []
        assert find_matching_rides(**{**match_args, "seats": 3}) == []
        assert find_matching_rides(
            **{**match_args, "travel_date": travel_date + timedelta(days=1)}
        ) == []

        ride.started_at = datetime.now(timezone.utc)
        db.session.commit()
        assert find_matching_rides(**match_args) == []

        ride.started_at = None
        ride.status = "active"
        db.session.commit()
        assert find_matching_rides(**match_args) == []


def test_devika_ride_is_searchable_by_arjun_driver_travel_as_passenger(client, app):
    travel_date = date.today() + timedelta(days=1)
    with app.app_context():
        devika = create_user(
            "demo.driver1@ridelink.test",
            "Devika Rao",
            role="driver",
        )
        arjun = create_user(
            "demo.driver2@ridelink.test",
            "Arjun Menon",
            role="driver",
        )
        ride = create_ride(
            devika,
            source_name="Whitefield, Bengaluru",
            source_lat=12.9698,
            source_lng=77.7500,
            destination_name="Marathahalli, Bengaluru",
            destination_lat=12.9591,
            destination_lng=77.6974,
            travel_date=travel_date,
            departure_time=time(8, 30),
            total_seats=3,
        )
        ride_id = ride.id
        arjun_id = arjun.id

    login_as(client, "demo.driver2@ridelink.test")
    response = client.get(
        "/driver/travel-as-passenger",
        query_string={
            "source": "whitefield",
            "destination": "maratha",
            "travel_date": travel_date.isoformat(),
            "seats": 1,
        },
    )
    assert response.status_code == 200
    assert b"Devika Rao" in response.data
    assert b"Whitefield, Bengaluru" in response.data
    assert b"Marathahalli, Bengaluru" in response.data
    assert b"3 seats available" in response.data
    assert b"Book Now" in response.data

    book_response = client.post(
        f"/driver/travel-as-passenger/{ride_id}/book",
        data={
            "seats_booked": "1",
            "payment_method": "cash",
            "pickup_lat": "12.9698",
            "pickup_lng": "77.7500",
            "dropoff_lat": "12.9591",
            "dropoff_lng": "77.6974",
        },
        follow_redirects=True,
    )
    assert book_response.status_code == 200
    assert b"Passenger booking confirmed" in book_response.data

    with app.app_context():
        ride = db.session.get(type(ride), ride_id)
        assert ride.available_seats == 2
        assert Booking.query.filter_by(
            ride_id=ride_id,
            passenger_id=arjun_id,
            status="confirmed",
        ).count() == 1

    other_rides = find_matching_rides(
        passenger_id=arjun_id,
        pickup_name="Whitefield",
        dropoff_name="Marathahalli",
        travel_date=travel_date,
        seats=1,
    )
    assert [match.ride.id for match in other_rides] == [ride_id]


def test_route_matching_ranks_lower_detours_before_departure_time(app):
    travel_date = date.today() + timedelta(days=1)
    with app.app_context():
        driver = create_user("route-ranking-driver@example.com", role="driver")
        closer_ride = create_ride(
            driver,
            source_lat=0.02,
            source_lng=0,
            destination_lat=0.02,
            destination_lng=10,
            travel_date=travel_date,
            departure_time=time(10),
        )
        _set_route_geometry(closer_ride, [[0, 0.02], [10, 0.02]])
        farther_ride = create_ride(
            driver,
            source_lat=0.04,
            source_lng=0,
            destination_lat=0.04,
            destination_lng=10,
            travel_date=travel_date,
            departure_time=time(8),
        )
        _set_route_geometry(farther_ride, [[0, 0.04], [10, 0.04]])

        matches = find_matching_rides(
            pickup_lat=0,
            pickup_lng=2,
            dropoff_lat=0,
            dropoff_lng=8,
            travel_date=travel_date,
            seats=1,
        )

        assert [match.ride.id for match in matches] == [
            closer_ride.id,
            farther_ride.id,
        ]


def test_known_location_names_match_exact_and_nearby_text_routes(app):
    travel_date = date.today() + timedelta(days=1)
    with app.app_context():
        driver = create_user("known-route-driver@example.com", role="driver")
        ride = create_ride(
            driver,
            source_name="Electronic City",
            source_lat=12.8452,
            source_lng=77.6602,
            destination_name="Koramangala",
            destination_lat=12.9352,
            destination_lng=77.6245,
            travel_date=travel_date,
            departure_time=time(8),
        )
        _set_route_geometry(
            ride,
            [
                [77.6602, 12.8452],
                [77.6389, 12.9116],
                [77.6227, 12.9170],
                [77.6245, 12.9352],
            ],
        )

        exact = find_matching_rides(
            pickup_name="Electronic City",
            dropoff_name="Koramangala",
            travel_date=travel_date,
            seats=1,
        )
        assert exact
        assert exact[0].ride.id == ride.id

        nearby = find_matching_rides(
            pickup_name="HSR Layout",
            dropoff_name="Koramangala",
            travel_date=travel_date,
            seats=1,
        )
        assert nearby
        assert nearby[0].ride.id == ride.id
