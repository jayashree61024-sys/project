from datetime import datetime, timezone
from sqlalchemy import and_, or_

from app.extensions import db
from app.models import Booking, Message, Notification, Ride, User


class MessagingError(ValueError):
    """Domain error for unauthorized or invalid messaging actions."""


def verify_booking_participant(booking_id: int, user_id: int) -> tuple[Booking, User]:
    """Ensure the user is either the booking's passenger or the ride's driver.

    Returns (booking, counterpart_user). Raises MessagingError if unauthorized.
    """
    booking = db.session.get(Booking, booking_id)
    if booking is None:
        raise MessagingError("Conversation not found.")

    ride = booking.ride
    if user_id == booking.passenger_id:
        return booking, ride.driver
    if user_id == ride.driver_id:
        return booking, booking.passenger

    raise MessagingError("You are not authorized to access this conversation.")


def get_user_threads(user_id: int) -> list[dict]:
    """Return all booking-based conversation threads for a user without exposing phone numbers."""
    bookings = (
        Booking.query.join(Ride, Booking.ride_id == Ride.id)
        .filter(or_(Booking.passenger_id == user_id, Ride.driver_id == user_id))
        .order_by(Booking.updated_at.desc())
        .all()
    )

    threads: list[dict] = []
    for booking in bookings:
        ride = booking.ride
        is_passenger = booking.passenger_id == user_id
        counterpart = ride.driver if is_passenger else booking.passenger
        counterpart_role = "Driver" if is_passenger else "Passenger"

        last_message = (
            Message.query.filter_by(booking_id=booking.id)
            .order_by(Message.created_at.desc())
            .first()
        )
        unread_count = Message.query.filter_by(
            booking_id=booking.id, recipient_id=user_id, is_read=False
        ).count()

        threads.append(
            {
                "booking": booking,
                "ride": ride,
                "counterpart_name": counterpart.full_name,
                "counterpart_role": counterpart_role,
                "last_message": last_message,
                "unread_count": unread_count,
            }
        )

    # Sort threads with unread messages or latest activity first
    threads.sort(
        key=lambda t: (
            t["last_message"].created_at
            if t["last_message"] is not None
            else t["booking"].created_at
        ),
        reverse=True,
    )
    return threads


def send_private_message(booking_id: int, sender: User, content: str) -> Message:
    """Persist a private message within a booking conversation and notify the recipient."""
    booking, counterpart = verify_booking_participant(booking_id, sender.id)

    clean_content = (content or "").strip()
    if not clean_content:
        raise MessagingError("Message cannot be empty.")
    if len(clean_content) > 2000:
        raise MessagingError("Message cannot exceed 2000 characters.")

    msg = Message(
        booking_id=booking.id,
        ride_id=booking.ride_id,
        sender_id=sender.id,
        recipient_id=counterpart.id,
        content=clean_content,
        is_read=False,
    )
    db.session.add(msg)
    db.session.flush()

    sender_role = "Passenger" if sender.id == booking.passenger_id else "Driver"
    db.session.add(
        Notification(
            user_id=counterpart.id,
            notification_type="new_message",
            title=f"New Message from {sender.full_name}",
            message=f"{sender_role} ({sender.full_name}): {clean_content[:100]}",
            related_ride_id=booking.ride_id,
            related_booking_id=booking.id,
            action_url=f"/chat/{booking.id}",
        )
    )
    db.session.commit()
    return msg


def mark_thread_read(booking_id: int, user_id: int) -> int:
    """Mark all unread messages addressed to user_id in this thread as read."""
    now = datetime.now(timezone.utc)
    updated = Message.query.filter(
        and_(
            Message.booking_id == booking_id,
            Message.recipient_id == user_id,
            Message.is_read.is_(False),
        )
    ).update({"is_read": True, "read_at": now}, synchronize_session=False)

    Notification.query.filter(
        and_(
            Notification.user_id == user_id,
            Notification.related_booking_id == booking_id,
            Notification.notification_type == "new_message",
            Notification.is_read.is_(False),
        )
    ).update({"is_read": True}, synchronize_session=False)

    db.session.commit()
    return updated


def report_message(message_id: int, reporter_id: int, reason: str) -> Message:
    """Allow an authorized participant to report an inappropriate received message."""
    msg = db.session.get(Message, message_id)
    if msg is None:
        raise MessagingError("Message not found.")

    verify_booking_participant(msg.booking_id, reporter_id)
    if msg.sender_id == reporter_id:
        raise MessagingError("You cannot report your own message.")

    clean_reason = (reason or "").strip()
    if not clean_reason:
        raise MessagingError("Please provide a reason for reporting this message.")

    msg.is_reported = True
    msg.report_reason = clean_reason[:255]
    msg.reported_by_id = reporter_id
    msg.reported_at = datetime.now(timezone.utc)
    db.session.commit()
    return msg


def serialize_message(msg: Message, booking: Booking) -> dict:
    """Serialize a message for JSON responses without exposing personal phone/email."""
    sender_role = "Passenger" if msg.sender_id == booking.passenger_id else "Driver"
    return {
        "id": msg.id,
        "booking_id": msg.booking_id,
        "sender_id": msg.sender_id,
        "sender_name": msg.sender.full_name,
        "sender_role": sender_role,
        "content": msg.content,
        "is_read": msg.is_read,
        "is_reported": msg.is_reported,
        "created_at": msg.created_at.isoformat(),
        "display_time": msg.created_at.strftime("%b %d, %Y %H:%M UTC"),
    }
