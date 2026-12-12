import json
import math
import re
import unicodedata
from dataclasses import dataclass
from datetime import date, datetime, time
from difflib import SequenceMatcher

from flask import current_app
from sqlalchemy import and_, or_

from app.models import Ride, User
from app.services.maps_service import haversine_km, validate_coordinates

EARTH_RADIUS_KM = 6371.0
MIN_PASSENGER_SEGMENT_KM = 0.05
LOCATION_ALIASES = {
    "btm": "btm layout",
    "btm 1st stage": "btm layout",
    "btm 2nd stage": "btm layout",
    "electronic city": "electronic city",
    "electronics city": "electronic city",
    "electronic city phase 1": "electronic city",
    "electronic city phase 2": "electronic city",
    "e city": "electronic city",
    "kssem": "kssem college",
    "k s s e m": "kssem college",
    "ks school of engineering and management": "kssem college",
    "k s school of engineering and management": "kssem college",
    "mahatma gandhi road": "mg road",
    "m g road": "mg road",
    "kempegowda bus station": "majestic",
    "kempegowda bus stand": "majestic",
    "majestic bus station": "majestic",
    "banashankari 2nd stage": "banashankari",
    "banashankari 3rd stage": "banashankari",
    "bsk": "banashankari",
    "koramangala 1st block": "koramangala",
    "koramangala 4th block": "koramangala",
    "koramangala 5th block": "koramangala",
    "jayanagar 4th block": "jayanagar",
    "indiranagar 100 feet road": "indiranagar",
    "marathahalli bridge": "marathahalli",
    "whitefield main road": "whitefield",
}

BENGALURU_AREA_COORDINATES = {
    "kssem college": (12.8719, 77.5477),
    "banashankari": (12.9255, 77.5468),
    "electronic city": (12.8452, 77.6602),
    "koramangala": (12.9352, 77.6245),
    "mg road": (12.9756, 77.6066),
    "majestic": (12.9767, 77.5713),
    "jayanagar": (12.9250, 77.5838),
    "whitefield": (12.9698, 77.7500),
    "indiranagar": (12.9784, 77.6408),
    "marathahalli": (12.9591, 77.6974),
    "rajajinagar": (13.0109, 77.5550),
    "btm layout": (12.9166, 77.6101),
    "hebbal": (13.0358, 77.5970),
    "hosa road": (12.8795, 77.6470),
    "hsr layout": (12.9116, 77.6389),
    "silk board": (12.9170, 77.6227),
    "jp nagar": (12.9070, 77.5850),
    "jayanagar 9th block": (12.8910, 77.5830),
    "cubbon park": (12.9763, 77.5929),
    "vidhana soudha": (12.9797, 77.5907),
    "richmond road": (12.9634, 77.6020),
    "kr puram": (13.0070, 77.6950),
    "hennur road": (13.0250, 77.6400),
    "bellandur": (12.9304, 77.6784),
}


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


def _normalized_location_name(name: str | None) -> str:
    if not name:
        return ""
    name = name.split(",", 1)[0]
    normalized = unicodedata.normalize("NFKD", name)
    normalized = normalized.encode("ascii", "ignore").decode("ascii").casefold()
    normalized = re.sub(
        r"\b(?:bangalore|bengaluru|karnataka|india|urban|district)\b",
        " ",
        normalized,
    )
    normalized = re.sub(r"[^a-z0-9]+", " ", normalized)
    normalized = " ".join(normalized.split())
    return LOCATION_ALIASES.get(normalized, normalized)


def _same_location(search_name: str | None, ride_name: str) -> bool:
    search = _normalized_location_name(search_name)
    ride = _normalized_location_name(ride_name)
    if not search or not ride:
        return False
    if search == ride:
        return True
    shorter = search if len(search) <= len(ride) else ride
    longer = ride if shorter == search else search
    if len(shorter) >= 4 and (
        longer == shorter
        or longer.startswith(shorter)
        or longer.endswith(shorter)
        or longer.startswith(shorter + " ")
        or longer.endswith(" " + shorter)
    ):
        return True
    return len(shorter) >= 5 and SequenceMatcher(
        None, search, ride
    ).ratio() >= 0.88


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
    travel_date: date,
    seats: int,
    preferred_departure_time: time | None = None,
    departure_tolerance_minutes: int = 120,
    max_pickup_detour_km: float = 5.0,
    max_dropoff_detour_km: float = 5.0,
    pickup_name: str | None = None,
    dropoff_name: str | None = None,
    pickup_lat: float | None = None,
    pickup_lng: float | None = None,
    dropoff_lat: float | None = None,
    dropoff_lng: float | None = None,
) -> list[RideRouteMatch]:
    """Find future scheduled rides by road geometry or normalized endpoint names."""
    now = datetime.now()
    exact_name_candidate_count = Ride.query.filter(
        Ride.status == "scheduled",
        Ride.started_at.is_(None),
        Ride.travel_date == travel_date,
        Ride.available_seats >= seats,
        or_(
            Ride.travel_date > now.date(),
            and_(
                Ride.travel_date == now.date(),
                Ride.departure_time > now.time(),
            ),
        ),
    ).count()
    query = Ride.query.filter(
        Ride.status == "scheduled",
        Ride.started_at.is_(None),
        Ride.travel_date == travel_date,
        Ride.available_seats >= seats,
        Ride.driver.has(
            and_(
                User.driver_verified.is_(True),
                User.is_active_account.is_(True),
                User.is_blocked.is_(False),
            )
        ),
        or_(
            Ride.travel_date > now.date(),
            and_(
                Ride.travel_date == now.date(),
                Ride.departure_time > now.time(),
            ),
        ),
    )
    if passenger_id is not None:
        query = query.filter(Ride.driver_id != passenger_id)
    candidates = query.order_by(Ride.departure_time.asc(), Ride.id.asc()).all()
    current_app.logger.info(
        "Ride search filters eligible_before_names=%s candidates_after_owner_driver_filter=%s passenger_id=%s date=%s seats=%s",
        exact_name_candidate_count,
        len(candidates),
        passenger_id,
        travel_date,
        seats,
    )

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

        coordinates_available = all(
            validate_coordinates(latitude, longitude)
            for latitude, longitude in (
                (pickup_lat, pickup_lng),
                (dropoff_lat, dropoff_lng),
            )
        )
        if not coordinates_available:
            known_pickup = BENGALURU_AREA_COORDINATES.get(
                _normalized_location_name(pickup_name)
            )
            known_dropoff = BENGALURU_AREA_COORDINATES.get(
                _normalized_location_name(dropoff_name)
            )
            if known_pickup and known_dropoff:
                pickup_lat, pickup_lng = known_pickup
                dropoff_lat, dropoff_lng = known_dropoff
                coordinates_available = True

        route_match = None
        exact_name_match = (
            _same_location(pickup_name, ride.source_name)
            and _same_location(dropoff_name, ride.destination_name)
        )
        if exact_name_match:
            pickup_detour = 0.0
            dropoff_detour = 0.0
            route_fraction = 1.0
        elif coordinates_available:
            route_match = match_ride_segment(
                ride,
                pickup_lat,
                pickup_lng,
                dropoff_lat,
                dropoff_lng,
                max_pickup_detour_km,
                max_dropoff_detour_km,
            )
        if exact_name_match:
            pass
        elif route_match is not None:
            pickup_detour, dropoff_detour, segment_route_length = route_match
            route = _route_coordinates(ride)
            full_route_length = sum(
                haversine_km(*start, *end) for start, end in zip(route, route[1:])
            )
            if full_route_length <= 0:
                full_route_length = ride.distance_km
            route_fraction = min(1.0, segment_route_length / full_route_length)
        elif coordinates_available and not ride.encoded_polyline:
            pickup_detour = haversine_km(
                pickup_lat, pickup_lng, ride.source_lat, ride.source_lng
            )
            dropoff_detour = haversine_km(
                dropoff_lat, dropoff_lng, ride.destination_lat, ride.destination_lng
            )
            if (
                pickup_detour > max_pickup_detour_km
                or dropoff_detour > max_dropoff_detour_km
            ):
                continue
            route_fraction = 1.0
        else:
            known_pickup = BENGALURU_AREA_COORDINATES.get(
                _normalized_location_name(pickup_name)
            )
            known_dropoff = BENGALURU_AREA_COORDINATES.get(
                _normalized_location_name(dropoff_name)
            )
            if not coordinates_available and known_pickup and known_dropoff:
                fallback_match = match_ride_segment(
                    ride,
                    known_pickup[0],
                    known_pickup[1],
                    known_dropoff[0],
                    known_dropoff[1],
                    max_pickup_detour_km,
                    max_dropoff_detour_km,
                )
                if fallback_match is None:
                    continue
                pickup_detour, dropoff_detour, segment_route_length = fallback_match
                route = _route_coordinates(ride)
                full_route_length = sum(
                    haversine_km(*start, *end) for start, end in zip(route, route[1:])
                ) or ride.distance_km
                route_fraction = min(1.0, segment_route_length / full_route_length)
            else:
                continue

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


def find_upcoming_dates_for_route(
    *,
    passenger_id: int | None = None,
    excluded_date: date,
    seats: int,
    pickup_name: str | None = None,
    dropoff_name: str | None = None,
    pickup_lat: float | None = None,
    pickup_lng: float | None = None,
    dropoff_lat: float | None = None,
    dropoff_lng: float | None = None,
    max_pickup_detour_km: float = 5.0,
    max_dropoff_detour_km: float = 5.0,
) -> list[date]:
    """Return sorted upcoming travel dates that have matching rides for this route."""
    now = datetime.now()
    query = Ride.query.filter(
        Ride.status == "scheduled",
        Ride.started_at.is_(None),
        Ride.travel_date != excluded_date,
        Ride.available_seats >= seats,
        Ride.driver.has(
            and_(
                User.driver_verified.is_(True),
                User.is_active_account.is_(True),
                User.is_blocked.is_(False),
            )
        ),
        or_(
            Ride.travel_date > now.date(),
            and_(
                Ride.travel_date == now.date(),
                Ride.departure_time > now.time(),
            ),
        ),
    )
    if passenger_id is not None:
        query = query.filter(Ride.driver_id != passenger_id)
    distinct_dates = sorted({ride.travel_date for ride in query.all()})
    matching_dates = []
    for candidate_date in distinct_dates:
        if find_matching_rides(
            passenger_id=passenger_id,
            travel_date=candidate_date,
            seats=seats,
            pickup_name=pickup_name,
            dropoff_name=dropoff_name,
            pickup_lat=pickup_lat,
            pickup_lng=pickup_lng,
            dropoff_lat=dropoff_lat,
            dropoff_lng=dropoff_lng,
            max_pickup_detour_km=max_pickup_detour_km,
            max_dropoff_detour_km=max_dropoff_detour_km,
        ):
            matching_dates.append(candidate_date)
    return matching_dates
