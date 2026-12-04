from flask import Blueprint, abort, jsonify, render_template, request
from flask_login import current_user, login_required

from app.models import Message
from app.services.messaging_service import (
    MessagingError,
    get_user_threads,
    mark_thread_read,
    report_message,
    send_private_message,
    serialize_message,
    verify_booking_participant,
)

messages_bp = Blueprint("messages", __name__)


@messages_bp.route("/messages")
@login_required
def inbox():
    threads = get_user_threads(current_user.id)
    return render_template("messages.html", threads=threads)


@messages_bp.route("/chat/<int:booking_id>")
@login_required
def chat(booking_id: int):
    try:
        booking, counterpart = verify_booking_participant(booking_id, current_user.id)
    except MessagingError:
        abort(403)

    mark_thread_read(booking.id, current_user.id)
    messages = (
        Message.query.filter_by(booking_id=booking.id)
        .order_by(Message.created_at.asc())
        .all()
    )
    counterpart_role = (
        "Driver" if booking.passenger_id == current_user.id else "Passenger"
    )

    return render_template(
        "chat.html",
        booking=booking,
        ride=booking.ride,
        counterpart_name=counterpart.full_name,
        counterpart_role=counterpart_role,
        messages=messages,
    )


@messages_bp.route("/api/chat/<int:booking_id>/messages", methods=["GET"])
@login_required
def get_messages_api(booking_id: int):
    try:
        booking, _ = verify_booking_participant(booking_id, current_user.id)
    except MessagingError as exc:
        return jsonify({"error": str(exc)}), 403

    after_id = request.args.get("after_id", type=int) or 0
    mark_thread_read(booking.id, current_user.id)

    msgs = (
        Message.query.filter(Message.booking_id == booking.id, Message.id > after_id)
        .order_by(Message.created_at.asc())
        .all()
    )
    return jsonify(
        {"messages": [serialize_message(m, booking) for m in msgs]}
    )


@messages_bp.route("/api/chat/<int:booking_id>/messages", methods=["POST"])
@login_required
def send_message_api(booking_id: int):
    payload = request.get_json(silent=True) or request.form
    content = payload.get("content", "")

    try:
        booking, _ = verify_booking_participant(booking_id, current_user.id)
        msg = send_private_message(booking.id, current_user, content)
        return jsonify({"message": serialize_message(msg, booking)}), 201
    except MessagingError as exc:
        status_code = 403 if "authorized" in str(exc).lower() else 400
        return jsonify({"error": str(exc)}), status_code


@messages_bp.route("/api/messages/<int:message_id>/report", methods=["POST"])
@login_required
def report_message_api(message_id: int):
    payload = request.get_json(silent=True) or request.form
    reason = payload.get("reason", "")

    try:
        msg = report_message(message_id, current_user.id, reason)
        return jsonify(
            {
                "status": "reported",
                "message_id": msg.id,
                "report_reason": msg.report_reason,
            }
        )
    except MessagingError as exc:
        status_code = 403 if "authorized" in str(exc).lower() else 400
        return jsonify({"error": str(exc)}), status_code
