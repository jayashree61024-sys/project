import json
from datetime import date, datetime, time, timedelta, timezone

from app.extensions import db
from app.models import Ride
from app.services.route_matching_service import find_matching_rides
from tests.conftest import create_ride, create_user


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
