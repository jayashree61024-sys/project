from datetime import datetime, timezone

from app.extensions import db
from app.models import Booking, Notification, Ride, RideLocation
from app.services.maps_service import validate_coordinates


class TrackingError(ValueError):
    """Domain error for unauthorized or invalid live tracking operations."""


def can_view_ride_tracking(ride: Ride, user_id: int) -> bool:
    """Only the ride's driver or a passenger with a confirmed/completed booking may view tracking."""
    if ride.driver_id == user_id:
        return True
    confirmed = Booking.query.filter(
        Booking.ride_id == ride.id,
        Booking.passenger_id == user_id,
        Booking.status.in_(("confirmed", "completed")),
    ).first()
    return confirmed is not None


def set_driver_tracking_consent(ride_id: int, driver_id: int, enable: bool) -> Ride:
    """Enable or disable live location sharing with explicit driver consent."""
    ride = db.session.get(Ride, ride_id)
    if ride is None:
        raise TrackingError("Ride not found.")
    if ride.driver_id != driver_id:
        raise TrackingError("Only the ride driver can control live location sharing.")
    if enable and ride.status != "active":
        raise TrackingError("Live tracking can only be enabled while the ride is active.")

    _set_tracking_state(ride, bool(enable))
    db.session.commit()
    return ride


def stop_ride_tracking(ride: Ride) -> None:
    """Disable sharing, discard the last coordinate, and notify confirmed passengers."""
    _set_tracking_state(ride, False)


def _set_tracking_state(ride: Ride, enable: bool) -> None:
    was_enabled = ride.is_tracking_enabled
    ride.is_tracking_enabled = enable

    if enable:
        ride.tracking_consent_at = datetime.now(timezone.utc)
    else:
        RideLocation.query.filter_by(ride_id=ride.id).delete(synchronize_session=False)

    if was_enabled == enable:
        return

    for booking in Booking.query.filter_by(ride_id=ride.id, status="confirmed").all():
        db.session.add(
            Notification(
                user_id=booking.passenger_id,
                notification_type="tracking_started" if enable else "tracking_stopped",
                title="Driver Started Live Tracking" if enable else "Driver Stopped Live Tracking",
                message=(
                    f"The driver started sharing live location for "
                    f"{ride.source_name} -> {ride.destination_name}."
                    if enable
                    else f"The driver stopped sharing live location for "
                    f"{ride.source_name} -> {ride.destination_name}."
                ),
                related_ride_id=ride.id,
                related_booking_id=booking.id,
                action_url=f"/tracking/{ride.id}",
            )
        )


def record_driver_location(
    ride_id: int,
    driver_id: int,
    latitude: float,
    longitude: float,
    accuracy_meters: float | None = None,
    heading: float | None = None,
    speed_mps: float | None = None,
) -> RideLocation:
    """Validate and store a live GPS coordinate update from the active ride's driver."""
    ride = db.session.get(Ride, ride_id)
    if ride is None:
        raise TrackingError("Ride not found.")
    if ride.driver_id != driver_id:
        raise TrackingError("Only the ride driver can push location updates.")
    if ride.status != "active":
        raise TrackingError("Location updates are only accepted for active rides.")
    if not ride.is_tracking_enabled:
        raise TrackingError("Live location sharing is disabled or lacks explicit consent.")
    if not validate_coordinates(latitude, longitude):
        raise TrackingError("Invalid GPS coordinates provided.")

    loc = RideLocation(
        ride_id=ride.id,
        driver_id=driver_id,
        latitude=float(latitude),
        longitude=float(longitude),
        accuracy_meters=float(accuracy_meters) if accuracy_meters is not None else None,
        heading=float(heading) if heading is not None else None,
        speed_mps=float(speed_mps) if speed_mps is not None else None,
    )
    # Keep only the latest GPS coordinate; live history is unnecessary.
    for previous in RideLocation.query.filter_by(ride_id=ride.id).all():
        db.session.delete(previous)
    db.session.add(loc)
    db.session.commit()
    return loc


def get_latest_driver_location(ride_id: int, user_id: int) -> dict:
    """Fetch the latest live coordinate for an authorized ride participant."""
    ride = db.session.get(Ride, ride_id)
    if ride is None:
        raise TrackingError("Ride not found.")
    if not can_view_ride_tracking(ride, user_id):
        raise TrackingError("You are not authorized to view live tracking for this ride.")

    latest = (
        RideLocation.query.filter_by(ride_id=ride.id)
        .order_by(RideLocation.recorded_at.desc())
        .first()
    )

    return {
        "ride_id": ride.id,
        "ride_status": ride.status,
        "is_tracking_enabled": ride.is_tracking_enabled,
        "tracking_has_been_enabled": ride.tracking_consent_at is not None,
        "location": (
            {
                "latitude": latest.latitude,
                "longitude": latest.longitude,
                "accuracy_meters": latest.accuracy_meters,
                "heading": latest.heading,
                "speed_mps": latest.speed_mps,
                "recorded_at": latest.recorded_at.isoformat(),
                "display_time": latest.recorded_at.strftime("%H:%M:%S UTC"),
            }
            if latest and ride.is_tracking_enabled and ride.status == "active"
            else None
        ),
    }
