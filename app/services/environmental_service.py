from datetime import datetime, timezone
from flask import current_app
from sqlalchemy import func

from app.extensions import db
from app.models import Booking, EnvironmentalStat, Ride


def _get_env_assumptions() -> tuple[float, float]:
    efficiency = float(current_app.config.get("AVG_FUEL_EFFICIENCY_KM_PER_L", 15.0))
    emission_factor = float(
        current_app.config.get("FUEL_EMISSION_FACTOR_KG_PER_L", 2.31)
    )
    if efficiency <= 0:
        efficiency = 15.0
    if emission_factor <= 0:
        emission_factor = 2.31
    return efficiency, emission_factor


def record_environmental_impact_for_ride(ride: Ride) -> list[EnvironmentalStat]:
    """Generate idempotent EnvironmentalStat rows when a ride transitions to 'completed'.

    Methodology safeguards:
    - Only completed rides are processed.
    - Driver's own vehicle is NEVER counted as an avoided vehicle.
    - Unique constraint (user_id, ride_id) prevents double-counting.
    - Uses the stored OpenStreetMap/OSRM route distance_km for the ride.
    """
    if ride.status != "completed":
        return []

    completed_bookings = Booking.query.filter_by(
        ride_id=ride.id, status="completed"
    ).all()
    if not completed_bookings:
        return []

    efficiency, emission_factor = _get_env_assumptions()
    completed_at = ride.completed_at or datetime.now(timezone.utc)
    distance_km = float(ride.distance_km)

    created_stats: list[EnvironmentalStat] = []

    # Each confirmed/completed passenger represents 1 solo vehicle trip avoided by carpooling.
    for booking in completed_bookings:
        existing = EnvironmentalStat.query.filter_by(
            user_id=booking.passenger_id, ride_id=ride.id
        ).first()
        if existing is not None:
            continue

        avoided_km = distance_km
        fuel_saved = round(avoided_km / efficiency, 3)
        co2_reduced = round(fuel_saved * emission_factor, 3)

        stat = EnvironmentalStat(
            user_id=booking.passenger_id,
            ride_id=ride.id,
            participation_role="passenger",
            shared_distance_km=distance_km,
            avoided_vehicle_km=avoided_km,
            fuel_efficiency_km_per_l=efficiency,
            emission_factor_kg_per_l=emission_factor,
            estimated_fuel_saved_l=fuel_saved,
            estimated_co2_reduced_kg=co2_reduced,
            ride_completed_at=completed_at,
        )
        db.session.add(stat)
        created_stats.append(stat)

    # Driver stat records the avoided vehicle-km from the shared passengers carried,
    # explicitly excluding the driver's own vehicle from avoided vehicle kilometres.
    existing_driver_stat = EnvironmentalStat.query.filter_by(
        user_id=ride.driver_id, ride_id=ride.id
    ).first()
    if existing_driver_stat is None:
        passenger_count = len(completed_bookings)
        avoided_km_facilitated = distance_km * passenger_count
        fuel_saved_driver = round(avoided_km_facilitated / efficiency, 3)
        co2_reduced_driver = round(fuel_saved_driver * emission_factor, 3)

        driver_stat = EnvironmentalStat(
            user_id=ride.driver_id,
            ride_id=ride.id,
            participation_role="driver",
            shared_distance_km=distance_km,
            avoided_vehicle_km=avoided_km_facilitated,
            fuel_efficiency_km_per_l=efficiency,
            emission_factor_kg_per_l=emission_factor,
            estimated_fuel_saved_l=fuel_saved_driver,
            estimated_co2_reduced_kg=co2_reduced_driver,
            ride_completed_at=completed_at,
        )
        db.session.add(driver_stat)
        created_stats.append(driver_stat)

    return created_stats


def get_user_environmental_summary(user_id: int, year: int | None = None) -> dict:
    """Aggregate personalized environmental impact metrics and chart series for a user."""
    efficiency, emission_factor = _get_env_assumptions()
    stats = (
        EnvironmentalStat.query.filter_by(user_id=user_id)
        .order_by(EnvironmentalStat.ride_completed_at.asc())
        .all()
    )

    if year is None:
        year = datetime.now(timezone.utc).year

    total_rides = len(stats)
    total_shared_distance_km = round(sum(s.shared_distance_km for s in stats), 2)
    total_avoided_km = round(sum(s.avoided_vehicle_km for s in stats), 2)
    total_fuel_saved_l = round(sum(s.estimated_fuel_saved_l for s in stats), 2)
    total_co2_reduced_kg = round(sum(s.estimated_co2_reduced_kg for s in stats), 2)

    monthly_labels = [
        "Jan", "Feb", "Mar", "Apr", "May", "Jun",
        "Jul", "Aug", "Sep", "Oct", "Nov", "Dec",
    ]
    monthly_co2 = [0.0] * 12
    monthly_fuel = [0.0] * 12
    monthly_distance = [0.0] * 12

    yearly_map: dict[int, dict] = {}
    role_split = {"passenger": 0.0, "driver": 0.0}
    available_years = set()

    for stat in stats:
        dt = stat.ride_completed_at
        available_years.add(dt.year)
        if dt.year == year:
            idx = dt.month - 1
            monthly_co2[idx] = round(monthly_co2[idx] + stat.estimated_co2_reduced_kg, 2)
            monthly_fuel[idx] = round(monthly_fuel[idx] + stat.estimated_fuel_saved_l, 2)
            monthly_distance[idx] = round(monthly_distance[idx] + stat.shared_distance_km, 2)

        yr_entry = yearly_map.setdefault(
            dt.year, {"rides": 0, "distance_km": 0.0, "fuel_l": 0.0, "co2_kg": 0.0}
        )
        yr_entry["rides"] += 1
        yr_entry["distance_km"] = round(yr_entry["distance_km"] + stat.shared_distance_km, 2)
        yr_entry["fuel_l"] = round(yr_entry["fuel_l"] + stat.estimated_fuel_saved_l, 2)
        yr_entry["co2_kg"] = round(yr_entry["co2_kg"] + stat.estimated_co2_reduced_kg, 2)

        role_split[stat.participation_role] = round(
            role_split.get(stat.participation_role, 0.0) + stat.estimated_co2_reduced_kg, 2
        )

    sorted_years = sorted(yearly_map.keys()) if yearly_map else [year]
    if year not in available_years:
        available_years.add(year)

    cumulative_labels = []
    cumulative_co2 = []
    running_total = 0.0
    for stat in stats:
        running_total = round(running_total + stat.estimated_co2_reduced_kg, 2)
        cumulative_labels.append(stat.ride_completed_at.strftime("%Y-%m-%d"))
        cumulative_co2.append(running_total)

    return {
        "selected_year": year,
        "available_years": sorted(available_years, reverse=True),
        "totals": {
            "completed_rides": total_rides,
            "shared_distance_km": total_shared_distance_km,
            "avoided_vehicle_km": total_avoided_km,
            "estimated_fuel_saved_l": total_fuel_saved_l,
            "estimated_co2_reduced_kg": total_co2_reduced_kg,
        },
        "assumptions": {
            "avg_fuel_efficiency_km_per_l": efficiency,
            "fuel_emission_factor_kg_per_l": emission_factor,
        },
        "monthly": {
            "labels": monthly_labels,
            "co2_kg": monthly_co2,
            "fuel_l": monthly_fuel,
            "distance_km": monthly_distance,
        },
        "yearly": {
            "labels": [str(y) for y in sorted_years],
            "co2_kg": [yearly_map.get(y, {}).get("co2_kg", 0.0) for y in sorted_years],
            "fuel_l": [yearly_map.get(y, {}).get("fuel_l", 0.0) for y in sorted_years],
            "rides": [yearly_map.get(y, {}).get("rides", 0) for y in sorted_years],
        },
        "overall": {
            "cumulative_labels": cumulative_labels,
            "cumulative_co2_kg": cumulative_co2,
            "role_split": role_split,
        },
        "recent_stats": list(reversed(stats))[:20],
    }
