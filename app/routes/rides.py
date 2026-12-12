from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
import json
import urllib.error
import urllib.parse
import urllib.request

from sqlalchemy import update

from flask import Blueprint, abort, current_app, flash, jsonify, redirect, render_template, request, url_for
from flask_login import current_user, login_required

from app.extensions import db
from app.models import AdminRideRemoval, Booking, Cancellation, Notification, Ride
from app.services.environmental_service import (
    get_user_environmental_summary,
    record_environmental_impact_for_ride,
)
from app.services.maps_service import haversine_km, validate_coordinates
from app.services.route_matching_service import (
    BENGALURU_AREA_COORDINATES,
    _normalized_location_name,
    find_matching_rides,
    find_upcoming_dates_for_route,
)
from app.services.tracking_service import stop_ride_tracking
from app.services.booking_service import BookingError, create_booking
from app.security import driver_required, passenger_required, ride_owner_required

rides_bp = Blueprint("rides", __name__)


@rides_bp.route("/api/maps/search")
@login_required
def map_location_search():
    query = (request.args.get("q") or "").strip()
    if len(query) < 3:
        return jsonify([])

    normalized_query = _normalized_location_name(query)
    local_matches = []
    if normalized_query:
        for area_name, (lat, lng) in BENGALURU_AREA_COORDINATES.items():
            if normalized_query in area_name or area_name in normalized_query:
                display = area_name.upper() if area_name in ("kssem college", "mg road", "btm layout", "hsr layout", "jp nagar", "kr puram") else area_name.title()
                if area_name == "kssem college":
                    display = "KSSEM College, Bengaluru"
                elif area_name == "mg road":
                    display = "MG Road, Bengaluru"
                elif area_name == "btm layout":
                    display = "BTM Layout, Bengaluru"
                elif area_name == "hsr layout":
                    display = "HSR Layout, Bengaluru"
                elif area_name == "jp nagar":
                    display = "JP Nagar, Bengaluru"
                elif area_name == "kr puram":
                    display = "KR Puram, Bengaluru"
                else:
                    display = f"{area_name.title()}, Bengaluru"
                local_matches.append({
                    "display_name": display,
                    "lat": str(lat),
                    "lon": str(lng),
                    "osm_type": "local",
                    "osm_id": area_name.replace(" ", "_"),
                })

    params = urllib.parse.urlencode({
        "q": query,
        "format": "json",
        "addressdetails": "1",
        "countrycodes": "in",
        "viewbox": "77.35,13.20,77.85,12.75",
        "bounded": "0",
        "limit": "6",
    })
    request_obj = urllib.request.Request(
        f"https://nominatim.openstreetmap.org/search?{params}",
        headers={
            "Accept": "application/json",
            "User-Agent": "RideLink-Platform/1.0",
        },
    )
    try:
        with urllib.request.urlopen(request_obj, timeout=10) as response:
            results = json.loads(response.read().decode("utf-8"))
        if local_matches:
            seen_names = {r.get("display_name") for r in local_matches}
            for item in results:
                if item.get("display_name") not in seen_names:
                    local_matches.append(item)
            return jsonify(local_matches[:6])
        return jsonify(results)
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError):
        if local_matches:
            return jsonify(local_matches[:6])
        return jsonify({"error": "Location search is temporarily unavailable."}), 503


@rides_bp.route("/api/maps/reverse")
@login_required
def map_location_reverse():
    latitude = request.args.get("lat", type=float)
    longitude = request.args.get("lng", type=float)
    if not validate_coordinates(latitude, longitude):
        return jsonify({"error": "Invalid location coordinates."}), 400

    params = urllib.parse.urlencode({
        "lat": latitude,
        "lon": longitude,
        "format": "jsonv2",
    })
    request_obj = urllib.request.Request(
        f"https://nominatim.openstreetmap.org/reverse?{params}",
        headers={
            "Accept": "application/json",
            "User-Agent": "RideLink-Platform/1.0",
        },
    )
    try:
        with urllib.request.urlopen(request_obj, timeout=10) as response:
            result = json.loads(response.read().decode("utf-8"))
        return jsonify({"display_name": result.get("display_name", "")})
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError):
        return jsonify({"error": "Location name lookup is temporarily unavailable."}), 503


@rides_bp.route("/api/maps/route")
@login_required
def map_route_information():
    source_lat = request.args.get("source_lat", type=float)
    source_lng = request.args.get("source_lng", type=float)
    dest_lat = request.args.get("dest_lat", type=float)
    dest_lng = request.args.get("dest_lng", type=float)

    if not all(
        validate_coordinates(lat, lng)
        for lat, lng in (
            (source_lat, source_lng),
            (dest_lat, dest_lng),
        )
    ):
        return jsonify({"error": "Invalid route coordinates."}), 400

    url = (
        "https://router.project-osrm.org/route/v1/driving/"
        f"{source_lng},{source_lat};{dest_lng},{dest_lat}"
        "?overview=full&geometries=geojson"
    )
    request_obj = urllib.request.Request(
        url,
        headers={"Accept": "application/json", "User-Agent": "RideLink-Platform/1.0"},
    )
    try:
        with urllib.request.urlopen(request_obj, timeout=15) as response:
            data = json.loads(response.read().decode("utf-8"))
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError):
        return jsonify({"error": "Route calculation is temporarily unavailable."}), 503

    if data.get("code") != "Ok" or not data.get("routes"):
        return jsonify({"error": "Could not calculate a road route."}), 404

    route = data["routes"][0]
    return jsonify({
        "distance_km": round(route["distance"] / 1000.0, 2),
        "duration_minutes": max(1, round(route["duration"] / 60.0)),
        "geometry": route["geometry"],
    })


@rides_bp.route("/")
def index():
    return render_template("index.html")


@rides_bp.route("/dashboard")
@login_required
def dashboard():
    db.session.refresh(current_user)
    if current_user.is_admin:
        return redirect(url_for("admin.dashboard"))
    if current_user.can_drive():
        rides = (
            Ride.query.filter_by(driver_id=current_user.id)
            .order_by(Ride.travel_date.asc(), Ride.departure_time.asc())
            .all()
        )
        active_rides = [ride for ride in rides if ride.status == "active"]
        passenger_count = sum(
            booking.seats_booked
            for ride in rides
            for booking in ride.bookings.filter(
                Booking.status.in_(("confirmed", "completed"))
            ).all()
        )
        paid_total = sum(
            (
                payment.amount
                for payment in current_user.driver_payments.filter_by(
                    payment_status="paid"
                ).all()
            ),
            Decimal("0.00"),
        )
        return render_template(
            "driver_dashboard.html",
            rides=rides,
            active_rides=active_rides,
            passenger_count=passenger_count,
            available_seats=sum(
                ride.available_seats for ride in rides if ride.status == "scheduled"
            ),
            completed_count=sum(ride.status == "completed" for ride in rides),
            paid_total=paid_total,
            environmental_summary=get_user_environmental_summary(current_user.id),
        )

    bookings = (
        Booking.query.filter_by(passenger_id=current_user.id)
        .order_by(Booking.created_at.desc())
        .all()
    )
    cancellable_booking_ids = {
        booking.id
        for booking in bookings
        if booking.status == "confirmed"
        and booking.ride.status == "scheduled"
        and datetime.combine(
            booking.ride.travel_date, booking.ride.departure_time
        ) > datetime.now()
    }
    upcoming_bookings = [
        booking for booking in bookings
        if booking.status == "confirmed" and booking.ride.status == "scheduled"
    ]
    active_bookings = [
        booking for booking in bookings
        if booking.status == "confirmed" and booking.ride.status == "active"
    ]
    recent_bookings = [
        booking for booking in bookings
        if booking.status in ("completed", "cancelled")
    ][:5]
    return render_template(
        "passenger_dashboard.html",
        upcoming_bookings=upcoming_bookings[:5],
        upcoming_booking_count=len(upcoming_bookings),
        cancellable_booking_ids=cancellable_booking_ids,
        active_bookings=active_bookings,
        recent_bookings=recent_bookings,
        environmental_summary=get_user_environmental_summary(current_user.id),
    )


@rides_bp.route("/driver/travel-as-passenger")
@driver_required
def driver_travel_as_passenger():
    """Search and book rides for a driver without changing the account role."""
    source_q = (request.args.get("source") or "").strip()
    dest_q = (request.args.get("destination") or "").strip()
    date_str = (request.args.get("travel_date") or "").strip()
    seats_str = (request.args.get("seats") or "1").strip()
    source_lat = request.args.get("source_lat", type=float)
    source_lng = request.args.get("source_lng", type=float)
    dest_lat = request.args.get("dest_lat", type=float)
    dest_lng = request.args.get("dest_lng", type=float)

    try:
        seats = int(seats_str)
    except ValueError:
        seats = 0

    search_attempted = "source" in request.args or "destination" in request.args
    search_error = None
    matches = []
    if search_attempted:
        if not source_q or not dest_q:
            search_error = "Enter both a pickup location and a destination."
        elif seats < 1 or seats > 8:
            search_error = "Choose between 1 and 8 seats."
        else:
            try:
                travel_date = (
                    datetime.strptime(date_str, "%Y-%m-%d").date()
                    if date_str
                    else date.today() + timedelta(days=1)
                )
            except ValueError:
                travel_date = None
                search_error = "Choose a valid travel date."
            if travel_date and travel_date < date.today():
                search_error = "Travel date cannot be in the past."
            if not search_error:
                coordinates_selected = all(
                    validate_coordinates(lat, lng)
                    for lat, lng in (
                        (source_lat, source_lng),
                        (dest_lat, dest_lng),
                    )
                )
                current_app.logger.info(
                    "Travel-as-passenger search passenger_id=%s source=%r destination=%r date=%s seats=%s latlng=(%r,%r)-(%r,%r)",
                    current_user.id,
                    source_q,
                    dest_q,
                    travel_date,
                    seats,
                    source_lat,
                    source_lng,
                    dest_lat,
                    dest_lng,
                )
                matches = find_matching_rides(
                    passenger_id=current_user.id,
                    pickup_lat=source_lat if coordinates_selected else None,
                    pickup_lng=source_lng if coordinates_selected else None,
                    dropoff_lat=dest_lat if coordinates_selected else None,
                    dropoff_lng=dest_lng if coordinates_selected else None,
                    pickup_name=source_q,
                    dropoff_name=dest_q,
                    travel_date=travel_date,
                    seats=seats,
                )

    return render_template(
        "driver_travel_as_passenger.html",
        matches=matches,
        search_attempted=search_attempted,
        search_error=search_error,
        today=date.today().isoformat(),
        booked_ride_ids={
            booking.ride_id
            for booking in Booking.query.filter(
                Booking.passenger_id == current_user.id,
                Booking.status == "confirmed",
            ).all()
        },
        filters={
            "source": source_q,
            "destination": dest_q,
            "travel_date": date_str or (date.today() + timedelta(days=1)).isoformat(),
            "seats": seats if seats > 0 else 1,
            "source_lat": source_lat if source_lat is not None else "",
            "source_lng": source_lng if source_lng is not None else "",
            "dest_lat": dest_lat if dest_lat is not None else "",
            "dest_lng": dest_lng if dest_lng is not None else "",
        },
    )


@rides_bp.route(
    "/driver/travel-as-passenger/<int:ride_id>/book",
    methods=["POST"],
)
@driver_required
def driver_book_as_passenger(ride_id: int):
    seats = request.form.get("seats_booked", type=int) or 1
    payment_method = (request.form.get("payment_method") or "").strip().lower()
    if payment_method not in ("cash", "upi"):
        flash("Choose cash or UPI before confirming your booking.", "danger")
        return redirect(url_for("rides.driver_travel_as_passenger"))
    try:
        booking = create_booking(
            ride_id=ride_id,
            passenger=current_user,
            seats_requested=seats,
            payment_method=payment_method,
            pickup_latitude=request.form.get("pickup_lat", type=float),
            pickup_longitude=request.form.get("pickup_lng", type=float),
            dropoff_latitude=request.form.get("dropoff_lat", type=float),
            dropoff_longitude=request.form.get("dropoff_lng", type=float),
        )
        flash(
            f"Passenger booking confirmed for {booking.seats_booked} seat(s)!",
            "success",
        )
        if payment_method == "upi":
            return redirect(url_for("payments.payment_page", booking_id=booking.id))
        return redirect(url_for("rides.driver_passenger_bookings"))
    except BookingError as exc:
        flash(str(exc), "danger")
        return redirect(url_for("rides.driver_travel_as_passenger"))


@rides_bp.route("/driver/passenger-bookings")
@driver_required
def driver_passenger_bookings():
    bookings = (
        Booking.query.filter_by(passenger_id=current_user.id)
        .order_by(Booking.created_at.desc())
        .all()
    )
    cancellable_booking_ids = {
        booking.id
        for booking in bookings
        if booking.status == "confirmed"
        and booking.ride.status == "scheduled"
        and datetime.combine(
            booking.ride.travel_date,
            booking.ride.departure_time,
        )
        > datetime.now()
    }
    return render_template(
        "driver_passenger_bookings.html",
        passenger_bookings=bookings,
        cancellable_booking_ids=cancellable_booking_ids,
    )


@rides_bp.route("/rides/search")
@passenger_required
def search():
    source_q = (request.args.get("source") or "").strip()
    dest_q = (request.args.get("destination") or "").strip()
    date_str = (
        request.args.get("travel_date") or ""
    ).strip() or (date.today() + timedelta(days=1)).isoformat()
    preferred_time_str = (request.args.get("preferred_departure_time") or "").strip()
    seats_str = (request.args.get("seats") or "1").strip()

    source_lat = request.args.get("source_lat", type=float)
    source_lng = request.args.get("source_lng", type=float)
    dest_lat = request.args.get("dest_lat", type=float)
    dest_lng = request.args.get("dest_lng", type=float)

    try:
        min_seats = int(seats_str)
    except ValueError:
        min_seats = 0

    search_attempted = any(
        key in request.args
        for key in (
            "source",
            "destination",
            "source_lat",
            "source_lng",
            "dest_lat",
            "dest_lng",
            "travel_date",
            "preferred_departure_time",
            "seats",
        )
    )
    search_error = None
    matches = []
    other_date_matches = []
    if search_attempted:
        if not source_q or not dest_q:
            search_error = "Enter both a pickup location and a destination."
        elif not date_str:
            search_error = "Choose a travel date to search for suitable rides."
        elif min_seats < 1 or min_seats > 8:
            search_error = "Choose between 1 and 8 seats."
        else:
            try:
                travel_date = datetime.strptime(date_str, "%Y-%m-%d").date()
            except ValueError:
                search_error = "Choose a valid travel date."
            if not search_error and travel_date < date.today():
                search_error = "Travel date cannot be in the past."

            preferred_time = None
            if preferred_time_str:
                try:
                    preferred_time = datetime.strptime(
                        preferred_time_str, "%H:%M"
                    ).time()
                except ValueError:
                    search_error = "Choose a valid preferred departure time."

            if not search_error:
                coordinates_selected = all(
                    validate_coordinates(latitude, longitude)
                    for latitude, longitude in (
                        (source_lat, source_lng),
                        (dest_lat, dest_lng),
                    )
                )
                matches = find_matching_rides(
                    passenger_id=current_user.id,
                    pickup_lat=source_lat if coordinates_selected else None,
                    pickup_lng=source_lng if coordinates_selected else None,
                    dropoff_lat=dest_lat if coordinates_selected else None,
                    dropoff_lng=dest_lng if coordinates_selected else None,
                    pickup_name=source_q,
                    dropoff_name=dest_q,
                    travel_date=travel_date,
                    seats=min_seats,
                    preferred_departure_time=preferred_time,
                    departure_tolerance_minutes=current_app.config[
                        "RIDE_MATCH_DEPARTURE_TOLERANCE_MINUTES"
                    ],
                    max_pickup_detour_km=current_app.config[
                        "RIDE_MATCH_MAX_PICKUP_DETOUR_KM"
                    ],
                    max_dropoff_detour_km=current_app.config[
                        "RIDE_MATCH_MAX_DROPOFF_DETOUR_KM"
                    ],
                )
                if not matches:
                    other_date_matches = find_upcoming_dates_for_route(
                        passenger_id=current_user.id,
                        excluded_date=travel_date,
                        seats=min_seats,
                        pickup_name=source_q,
                        dropoff_name=dest_q,
                        pickup_lat=source_lat if coordinates_selected else None,
                        pickup_lng=source_lng if coordinates_selected else None,
                        dropoff_lat=dest_lat if coordinates_selected else None,
                        dropoff_lng=dest_lng if coordinates_selected else None,
                        max_pickup_detour_km=current_app.config[
                            "RIDE_MATCH_MAX_PICKUP_DETOUR_KM"
                        ],
                        max_dropoff_detour_km=current_app.config[
                            "RIDE_MATCH_MAX_DROPOFF_DETOUR_KM"
                        ],
                    )

    booked_ride_ids = set()
    if current_user.is_authenticated and current_user.can_book():
        booked_ride_ids = {
            booking.ride_id
            for booking in Booking.query.filter(
                Booking.passenger_id == current_user.id,
                Booking.status == "confirmed",
            ).all()
        }

    return render_template(
        "search_rides.html",
        matches=matches,
        other_date_matches=other_date_matches,
        search_attempted=search_attempted,
        search_error=search_error,
        today=date.today().isoformat(),
        booked_ride_ids=booked_ride_ids,
        filters={
            "source": source_q,
            "destination": dest_q,
            "travel_date": date_str,
            "preferred_departure_time": preferred_time_str,
            "seats": min_seats,
            "source_lat": source_lat if source_lat is not None else "",
            "source_lng": source_lng if source_lng is not None else "",
            "dest_lat": dest_lat if dest_lat is not None else "",
            "dest_lng": dest_lng if dest_lng is not None else "",
        },
    )


@rides_bp.route("/rides/create", methods=["GET", "POST"])
@driver_required
def create_ride():
    if not current_user.driver_verified:
        flash(
            "Complete your vehicle details and receive driver verification before offering a ride.",
            "warning",
        )
        return redirect(url_for("auth.profile", _anchor="vehicle-details"))

    if request.method == "POST":
        source_name = (request.form.get("source_name") or "").strip()
        source_place_id = (request.form.get("source_place_id") or "").strip() or None
        source_lat = request.form.get("source_lat", type=float)
        source_lng = request.form.get("source_lng", type=float)

        destination_name = (request.form.get("destination_name") or "").strip()
        destination_place_id = (request.form.get("destination_place_id") or "").strip() or None
        destination_lat = request.form.get("destination_lat", type=float)
        destination_lng = request.form.get("destination_lng", type=float)

        travel_date_str = (request.form.get("travel_date") or "").strip()
        departure_time_str = (request.form.get("departure_time") or "").strip()
        total_seats = request.form.get("total_seats", type=int)
        price_str = (request.form.get("price_per_seat") or "0").strip()
        distance_km = request.form.get("distance_km", type=float)
        duration_minutes = request.form.get("duration_minutes", type=int)
        encoded_polyline = (request.form.get("encoded_polyline") or "").strip() or None
        notes = (request.form.get("notes") or "").strip()[:500] or None

        errors = []
        if not source_name or not validate_coordinates(source_lat, source_lng):
            errors.append("Please select a valid pickup location with coordinates.")
        if not destination_name or not validate_coordinates(destination_lat, destination_lng):
            errors.append("Please select a valid drop-off location with coordinates.")

        travel_date = None
        try:
            travel_date = datetime.strptime(travel_date_str, "%Y-%m-%d").date()
            if travel_date < date.today():
                errors.append("Travel date cannot be in the past.")
        except ValueError:
            errors.append("Valid travel date is required.")

        departure_time = None
        try:
            departure_time = datetime.strptime(departure_time_str, "%H:%M").time()
        except ValueError:
            errors.append("Valid departure time (HH:MM) is required.")

        if total_seats is None or total_seats < 1 or total_seats > 8:
            errors.append("Total seats must be between 1 and 8.")

        price_per_seat = None
        try:
            price_per_seat = Decimal(price_str).quantize(Decimal("0.01"))
            if price_per_seat < 0:
                errors.append("Price per seat cannot be negative.")
        except (InvalidOperation, ValueError):
            errors.append("Valid price per seat is required.")

        if distance_km is None or distance_km <= 0:
            # Fallback to straight-line distance only if Maps distance wasn't provided
            if validate_coordinates(source_lat, source_lng) and validate_coordinates(
                destination_lat, destination_lng
            ):
                approx_dist = round(
                    haversine_km(source_lat, source_lng, destination_lat, destination_lng),
                    2,
                )
                if approx_dist > 0:
                    distance_km = approx_dist
                else:
                    errors.append("Pickup and drop-off locations cannot be identical.")
            else:
                errors.append("Route distance must be greater than 0 km.")

        if duration_minutes is None or duration_minutes <= 0:
            if distance_km and distance_km > 0:
                duration_minutes = max(5, int(round((distance_km / 50.0) * 60)))
            else:
                errors.append("Estimated duration must be greater than 0 minutes.")

        if errors:
            for err in errors:
                flash(err, "danger")
            return render_template("rides/create_ride.html"), 400

        ride = Ride(
            driver_id=current_user.id,
            source_name=source_name,
            source_place_id=source_place_id,
            source_lat=float(source_lat),
            source_lng=float(source_lng),
            destination_name=destination_name,
            destination_place_id=destination_place_id,
            destination_lat=float(destination_lat),
            destination_lng=float(destination_lng),
            travel_date=travel_date,
            departure_time=departure_time,
            total_seats=total_seats,
            available_seats=total_seats,
            price_per_seat=price_per_seat,
            distance_km=round(float(distance_km), 2),
            duration_minutes=int(duration_minutes),
            encoded_polyline=encoded_polyline,
            notes=notes,
            status="scheduled",
        )
        db.session.add(ride)
        db.session.commit()

        flash("Ride published successfully!", "success")
        return redirect(url_for("rides.ride_detail", ride_id=ride.id))

    return render_template("rides/create_ride.html", today=date.today().isoformat())


@rides_bp.route("/rides/<int:ride_id>/edit", methods=["GET", "POST"])
@driver_required
@ride_owner_required
def edit_ride(ride_id: int):
    ride = db.session.get(Ride, ride_id)
    if ride.status != "scheduled":
        abort(404)

    active_bookings = Booking.query.filter_by(
        ride_id=ride.id, status="confirmed"
    ).count()
    if active_bookings:
        flash("Rides with confirmed bookings cannot be edited.", "warning")
        return redirect(url_for("rides.ride_detail", ride_id=ride.id))

    if request.method == "POST":
        errors = []
        try:
            travel_date = datetime.strptime(
                (request.form.get("travel_date") or "").strip(), "%Y-%m-%d"
            ).date()
            if travel_date < date.today():
                errors.append("Travel date cannot be in the past.")
        except ValueError:
            travel_date = None
            errors.append("Valid travel date is required.")

        try:
            departure_time = datetime.strptime(
                (request.form.get("departure_time") or "").strip(), "%H:%M"
            ).time()
        except ValueError:
            departure_time = None
            errors.append("Valid departure time (HH:MM) is required.")

        total_seats = request.form.get("total_seats", type=int)
        if total_seats is None or total_seats < 1 or total_seats > 8:
            errors.append("Total seats must be between 1 and 8.")

        try:
            price_per_seat = Decimal(
                (request.form.get("price_per_seat") or "").strip()
            ).quantize(Decimal("0.01"))
            if price_per_seat < 0:
                errors.append("Price per seat cannot be negative.")
        except (InvalidOperation, ValueError):
            price_per_seat = None
            errors.append("Valid price per seat is required.")

        notes = (request.form.get("notes") or "").strip()
        if len(notes) > 500:
            errors.append("Ride notes cannot exceed 500 characters.")

        if errors:
            for error in errors:
                flash(error, "danger")
            return render_template(
                "rides/edit_ride.html", ride=ride, today=date.today().isoformat()
            ), 400

        has_confirmed_bookings = db.session.query(Booking.id).filter(
            Booking.ride_id == ride.id, Booking.status == "confirmed"
        ).exists()
        result = db.session.execute(
            update(Ride)
            .where(
                Ride.id == ride.id,
                Ride.status == "scheduled",
                ~has_confirmed_bookings,
            )
            .values(
                travel_date=travel_date,
                departure_time=departure_time,
                total_seats=total_seats,
                available_seats=total_seats,
                price_per_seat=price_per_seat,
                notes=notes or None,
            )
            .execution_options(synchronize_session=False)
        )
        if result.rowcount != 1:
            db.session.rollback()
            flash(
                "This ride can no longer be edited because it has bookings or has started.",
                "warning",
            )
            return redirect(url_for("rides.ride_detail", ride_id=ride.id))
        db.session.commit()
        flash("Ride details updated.", "success")
        return redirect(url_for("rides.ride_detail", ride_id=ride.id))

    return render_template(
        "rides/edit_ride.html", ride=ride, today=date.today().isoformat()
    )


@rides_bp.route("/rides/<int:ride_id>")
@login_required
def ride_detail(ride_id: int):
    ride = db.session.get(Ride, ride_id)
    if ride is None:
        abort(404)

    user_booking = None
    confirmed_bookings = []
    pickup_lat = request.args.get("pickup_lat", type=float)
    pickup_lng = request.args.get("pickup_lng", type=float)
    dropoff_lat = request.args.get("dropoff_lat", type=float)
    dropoff_lng = request.args.get("dropoff_lng", type=float)
    has_selected_segment = all(
        validate_coordinates(latitude, longitude)
        for latitude, longitude in (
            (pickup_lat, pickup_lng),
            (dropoff_lat, dropoff_lng),
        )
    )
    booking_route = {
        "pickup_lat": pickup_lat if has_selected_segment else ride.source_lat,
        "pickup_lng": pickup_lng if has_selected_segment else ride.source_lng,
        "dropoff_lat": dropoff_lat if has_selected_segment else ride.destination_lat,
        "dropoff_lng": dropoff_lng if has_selected_segment else ride.destination_lng,
        "pickup_name": (
            request.args.get("pickup_name", "").strip()
            if has_selected_segment
            else ride.source_name
        ),
        "dropoff_name": (
            request.args.get("dropoff_name", "").strip()
            if has_selected_segment
            else ride.destination_name
        ),
        "requested_travel_date": (
            request.args.get("requested_travel_date", "").strip()
            or ride.travel_date.isoformat()
        ),
    }
    if current_user.is_authenticated:
        user_booking = Booking.query.filter(
            Booking.ride_id == ride.id,
            Booking.passenger_id == current_user.id,
            Booking.status.in_(("confirmed", "completed")),
        ).first()

        if current_user.id == ride.driver_id:
            confirmed_bookings = Booking.query.filter(
                Booking.ride_id == ride.id,
                Booking.status.in_(("confirmed", "completed")),
            ).all()

    return render_template(
        "rides/ride_detail.html",
        ride=ride,
        ride_is_bookable=(
            ride.status == "scheduled"
            and ride.available_seats > 0
            and datetime.combine(ride.travel_date, ride.departure_time) > datetime.now()
        ),
        user_booking=user_booking,
        user_booking_cancellable=(
            user_booking is not None
            and user_booking.status == "confirmed"
            and ride.status == "scheduled"
            and datetime.combine(ride.travel_date, ride.departure_time) > datetime.now()
        ),
        confirmed_bookings=confirmed_bookings,
        booking_route=booking_route,
    )


@rides_bp.route("/rides/<int:ride_id>/start", methods=["POST"])
@driver_required
@ride_owner_required
def start_ride(ride_id: int):
    ride = db.session.get(Ride, ride_id)
    if ride is None:
        abort(404)
    if ride.status != "scheduled":
        flash("Only scheduled rides can be started.", "warning")
        return redirect(url_for("rides.ride_detail", ride_id=ride.id))

    ride.status = "active"
    ride.started_at = datetime.now(timezone.utc)

    for booking in Booking.query.filter_by(ride_id=ride.id, status="confirmed").all():
        db.session.add(
            Notification(
                user_id=booking.passenger_id,
                notification_type="ride_started",
                title="Your Ride Has Started",
                message=(
                    f"Driver {current_user.full_name} has started the ride "
                    f"{ride.source_name} -> {ride.destination_name}."
                ),
                related_ride_id=ride.id,
                related_booking_id=booking.id,
                action_url=f"/tracking/{ride.id}",
            )
        )

    db.session.commit()
    flash("Ride is now active. You can enable live driver tracking if desired.", "success")
    return redirect(url_for("tracking.live_tracking_page", ride_id=ride.id))


@rides_bp.route("/rides/<int:ride_id>/complete", methods=["POST"])
@driver_required
@ride_owner_required
def complete_ride(ride_id: int):
    ride = db.session.get(Ride, ride_id)
    if ride is None:
        abort(404)
    if ride.status not in ("scheduled", "active"):
        flash("Only scheduled or active rides can be marked completed.", "warning")
        return redirect(url_for("rides.ride_detail", ride_id=ride.id))

    now = datetime.now(timezone.utc)
    stop_ride_tracking(ride)
    ride.status = "completed"
    ride.completed_at = now

    confirmed_bookings = Booking.query.filter_by(
        ride_id=ride.id, status="confirmed"
    ).all()
    for booking in confirmed_bookings:
        booking.status = "completed"
        db.session.add(
            Notification(
                user_id=booking.passenger_id,
                notification_type="ride_completed",
                title="Ride Completed",
                message=(
                    f"Your ride {ride.source_name} -> {ride.destination_name} is complete. "
                    f"Check your Environmental Impact Dashboard!"
                ),
                related_ride_id=ride.id,
                related_booking_id=booking.id,
                action_url="/environmental-dashboard",
            )
        )

    db.session.flush()
    record_environmental_impact_for_ride(ride)
    db.session.commit()

    flash("Ride completed! Live tracking stopped and environmental stats updated.", "success")
    return redirect(url_for("rides.ride_detail", ride_id=ride.id))


@rides_bp.route("/my-rides")
@login_required
def my_rides():
    if current_user.is_admin:
        return redirect(url_for("admin.dashboard"))

    driven_rides = []
    passenger_bookings = []
    cancellations = []
    admin_removals = []
    if current_user.can_drive():
        driven_rides = (
            Ride.query.filter_by(driver_id=current_user.id)
            .order_by(Ride.travel_date.desc(), Ride.departure_time.desc())
            .all()
        )
    if current_user.can_book():
        passenger_bookings = (
            Booking.query.filter_by(passenger_id=current_user.id)
            .order_by(Booking.created_at.desc())
            .all()
        )
        cancellations = (
            Cancellation.query.filter_by(passenger_id=current_user.id)
            .order_by(Cancellation.cancelled_at.desc())
            .all()
        )
        admin_removals = (
            AdminRideRemoval.query.join(
                Booking, AdminRideRemoval.booking_id == Booking.id
            )
            .filter(Booking.passenger_id == current_user.id)
            .all()
        )
    cancellation_by_booking = {c.booking_id: c for c in cancellations}
    admin_removal_by_booking = {removal.booking_id: removal for removal in admin_removals}
    cancellable_booking_ids = {
        booking.id
        for booking in passenger_bookings
        if booking.status == "confirmed"
        and booking.ride.status == "scheduled"
        and datetime.combine(
            booking.ride.travel_date, booking.ride.departure_time
        ) > datetime.now()
    }

    return render_template(
        "rides/my_rides.html",
        driven_rides=driven_rides,
        passenger_bookings=passenger_bookings,
        cancellable_booking_ids=cancellable_booking_ids,
        cancellation_by_booking=cancellation_by_booking,
        admin_removal_by_booking=admin_removal_by_booking,
        cancellations=cancellations,
    )
