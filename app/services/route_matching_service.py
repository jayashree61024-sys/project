import json
import math
from dataclasses import dataclass
from datetime import date, time

from app.models import Ride
from app.services.maps_service import haversine_km, validate_coordinates

EARTH_RADIUS_KM = 6371.0
MIN_PASSENGER_SEGMENT_KM = 0.05


@dataclass(frozen=True)
class RouteProjection:
    detour_km: float
    along_route_km: float


@dataclass(frozen=True)
class RideRouteMatch:
    ride: Ride
    pickup_detour_km: float
    dropoff_detour_km: float
    segment_distance_km: float
    segment_duration_minutes: int
    departure_delta_minutes: int | None


def _route_coordinates(ride: Ride) -> list[tuple[float, float]]:
    if not ride.encoded_polyline:
        return []
    try:
        geometry = json.loads(ride.encoded_polyline)
    except (TypeError, json.JSONDecodeError):
        return []
    if isinstance(geometry, dict) and geometry.get("type") == "Feature":
        geometry = geometry.get("geometry")
    if not isinstance(geometry, dict) or geometry.get("type") != "LineString":
        return []

    coordinates = geometry.get("coordinates")
    if not isinstance(coordinates, list) or len(coordinates) < 2:
        return []

    points = []
    for coordinate in coordinates:
        if not isinstance(coordinate, (list, tuple)) or len(coordinate) < 2:
            return []
        try:
            longitude, latitude = float(coordinate[0]), float(coordinate[1])
        except (TypeError, ValueError):
            return []
        if not validate_coordinates(latitude, longitude):
            return []
        points.append((latitude, longitude))
    return points


def _point_projections(
    route: list[tuple[float, float]],
    latitude: float,
    longitude: float,
    max_detour_km: float,
) -> list[RouteProjection]:
    projections = []
    route_progress_km = 0.0
    longitude_scale = EARTH_RADIUS_KM * max(
        abs(math.cos(math.radians(latitude))), 1e-6
    )
    latitude_scale = EARTH_RADIUS_KM * math.pi / 180.0

    for start, end in zip(route, route[1:]):
        segment_length_km = haversine_km(*start, *end)
        if segment_length_km <= 0:
            continue

        start_lon_delta = (start[1] - longitude + 180.0) % 360.0 - 180.0
        end_lon_delta = (end[1] - longitude + 180.0) % 360.0 - 180.0
        start_x = math.radians(start_lon_delta) * longitude_scale
        start_y = (start[0] - latitude) * latitude_scale
        end_x = math.radians(end_lon_delta) * longitude_scale
        end_y = (end[0] - latitude) * latitude_scale

        delta_x = end_x - start_x
        delta_y = end_y - start_y
        segment_squared = delta_x * delta_x + delta_y * delta_y
        fraction = 0.0
        if segment_squared:
            fraction = max(
                0.0,
                min(
                    1.0,
                    -(start_x * delta_x + start_y * delta_y) / segment_squared,
                ),
            )
        closest_x = start_x + fraction * delta_x
        closest_y = start_y + fraction * delta_y
        detour_km = math.hypot(closest_x, closest_y)
        if detour_km <= max_detour_km:
            projections.append(
                RouteProjection(
                    detour_km=detour_km,
                    along_route_km=route_progress_km + fraction * segment_length_km,
                )
            )
        route_progress_km += segment_length_km

    return projections


def _best_ordered_projections(
    pickup_projections: list[RouteProjection],
    dropoff_projections: list[RouteProjection],
) -> tuple[RouteProjection, RouteProjection] | None:
    pickup_projections.sort(key=lambda projection: projection.along_route_km)
    dropoff_projections.sort(key=lambda projection: projection.along_route_km)

    pickup_index = 0
    best_pickup = None
    best_pair = None
    best_total_detour = float("inf")

    for dropoff in dropoff_projections:
        while (
            pickup_index < len(pickup_projections)
            and pickup_projections[pickup_index].along_route_km
            < dropoff.along_route_km - MIN_PASSENGER_SEGMENT_KM
        ):
            candidate = pickup_projections[pickup_index]
            if best_pickup is None or candidate.detour_km < best_pickup.detour_km:
                best_pickup = candidate
            pickup_index += 1

        if best_pickup is None:
            continue
        total_detour = best_pickup.detour_km + dropoff.detour_km
        if total_detour < best_total_detour:
            best_total_detour = total_detour
            best_pair = (best_pickup, dropoff)

    return best_pair


def match_ride_segment(
    ride: Ride,
    pickup_lat: float,
    pickup_lng: float,
    dropoff_lat: float,
    dropoff_lng: float,
    max_pickup_detour_km: float = 5.0,
    max_dropoff_detour_km: float = 5.0,
) -> tuple[float, float, float] | None:
    """Return pickup detour, drop-off detour, and route progress for a valid ordered segment."""
    if not all(
        validate_coordinates(latitude, longitude)
        for latitude, longitude in (
            (pickup_lat, pickup_lng),
            (dropoff_lat, dropoff_lng),
        )
    ):
        return None

    route = _route_coordinates(ride)
    if not route:
        return None

    pickup_projections = _point_projections(
        route, pickup_lat, pickup_lng, max_pickup_detour_km
    )
    dropoff_projections = _point_projections(
        route, dropoff_lat, dropoff_lng, max_dropoff_detour_km
    )
    pair = _best_ordered_projections(pickup_projections, dropoff_projections)
    if pair is None:
        return None

    pickup, dropoff = pair
    return (
        pickup.detour_km,
        dropoff.detour_km,
        dropoff.along_route_km - pickup.along_route_km,
    )


def find_matching_rides(
    *,
    passenger_id: int | None = None,
    pickup_lat: float,
    pickup_lng: float,
    dropoff_lat: float,
    dropoff_lng: float,
    travel_date: date,
    seats: int,
    preferred_departure_time: time | None = None,
    departure_tolerance_minutes: int = 120,
    max_pickup_detour_km: float = 5.0,
    max_dropoff_detour_km: float = 5.0,
) -> list[RideRouteMatch]:
    """Find scheduled rides whose saved road geometry includes the passenger segment."""
    query = Ride.query.filter(
        Ride.status == "scheduled",
        Ride.started_at.is_(None),
        Ride.travel_date == travel_date,
        Ride.available_seats >= seats,
        Ride.encoded_polyline.isnot(None),
    )
    if passenger_id is not None:
        query = query.filter(Ride.driver_id != passenger_id)
    candidates = query.order_by(Ride.departure_time.asc(), Ride.id.asc()).all()

    matches = []
    for ride in candidates:
        departure_delta = None
        if preferred_departure_time is not None:
            departure_delta = abs(
                (ride.departure_time.hour * 60 + ride.departure_time.minute)
                - (
                    preferred_departure_time.hour * 60
                    + preferred_departure_time.minute
                )
            )
            if departure_delta > departure_tolerance_minutes:
                continue

        route_match = match_ride_segment(
            ride,
            pickup_lat,
            pickup_lng,
            dropoff_lat,
            dropoff_lng,
            max_pickup_detour_km,
            max_dropoff_detour_km,
        )
        if route_match is None:
            continue

        pickup_detour, dropoff_detour, segment_route_length = route_match
        route = _route_coordinates(ride)
        full_route_length = sum(
            haversine_km(*start, *end) for start, end in zip(route, route[1:])
        )
        if full_route_length <= 0:
            continue
        route_fraction = min(1.0, segment_route_length / full_route_length)
        matches.append(
            RideRouteMatch(
                ride=ride,
                pickup_detour_km=pickup_detour,
                dropoff_detour_km=dropoff_detour,
                segment_distance_km=ride.distance_km * route_fraction,
                segment_duration_minutes=max(
                    1, round(ride.duration_minutes * route_fraction)
                ),
                departure_delta_minutes=departure_delta,
            )
        )

    return sorted(
        matches,
        key=lambda match: (
            match.pickup_detour_km + match.dropoff_detour_km,
            max(match.pickup_detour_km, match.dropoff_detour_km),
            match.departure_delta_minutes
            if match.departure_delta_minutes is not None
            else 0,
            match.ride.departure_time,
            match.ride.id,
        ),
    )
