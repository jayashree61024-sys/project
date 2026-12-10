import csv
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal
from io import StringIO
import re

from flask import Blueprint, abort, flash, make_response, redirect, render_template, request, url_for
from flask_login import current_user
from sqlalchemy import func, or_
from sqlalchemy.exc import IntegrityError

from app.extensions import db
from app.models import (
    AdminAction,
    AdminRideRemoval,
    AdminReview,
    Booking,
    Cancellation,
    EnvironmentalStat,
    Message,
    Notification,
    Payment,
    Ride,
    SupportComplaint,
    User,
)
from app.security import admin_required
from app.services.cancellation_service import find_alternative_rides
from app.services.tracking_service import stop_ride_tracking


admin_bp = Blueprint("admin", __name__, url_prefix="/admin")
PAGE_SIZE = 25


def _record_action(action: str, entity_type: str, entity_id: int, details: str) -> None:
    db.session.add(
        AdminAction(
            admin_id=current_user.id,
            action=action,
            entity_type=entity_type,
            entity_id=entity_id,
            details=details[:1000],
        )
    )


def _paginate(query, page_param: str = "page"):
    return query.paginate(
        page=max(1, request.args.get(page_param, 1, type=int)),
        per_page=PAGE_SIZE,
        error_out=False,
    )


def _dashboard_context():
    today = date.today()
    start_day = today - timedelta(days=6)
    start_datetime = datetime.combine(start_day, time.min)

    users = User.query.filter(User.is_admin.is_(False))
    ride_counts = dict(
        db.session.query(func.date(Ride.created_at), func.count(Ride.id))
        .filter(Ride.created_at >= start_datetime)
        .group_by(func.date(Ride.created_at))
        .all()
    )
    booking_counts = dict(
        db.session.query(func.date(Booking.created_at), func.count(Booking.id))
        .filter(Booking.created_at >= start_datetime)
        .group_by(func.date(Booking.created_at))
        .all()
    )
    passenger_registration_rows = (
        db.session.query(func.date(User.created_at), func.count(User.id))
        .filter(
            User.is_admin.is_(False),
            User.created_at >= start_datetime,
        )
        .group_by(func.date(User.created_at))
        .all()
    )
    passenger_counts = dict(passenger_registration_rows)
    driver_counts = dict(
        db.session.query(
            func.date(User.driver_verified_at), func.count(User.id)
        )
        .filter(
            User.is_admin.is_(False),
            User.driver_verified_at.isnot(None),
            User.driver_verified_at >= start_datetime,
        )
        .group_by(func.date(User.driver_verified_at))
        .all()
    )

    cancellation_counts = dict(
        db.session.query(func.date(Cancellation.cancelled_at), func.count(Cancellation.id))
        .filter(Cancellation.cancelled_at >= start_datetime)
        .group_by(func.date(Cancellation.cancelled_at))
        .all()
    )
    admin_removal_counts = dict(
        db.session.query(
            func.date(AdminRideRemoval.created_at),
            func.count(AdminRideRemoval.id),
        )
        .filter(AdminRideRemoval.created_at >= start_datetime)
        .group_by(func.date(AdminRideRemoval.created_at))
        .all()
    )
    for day_value, count in admin_removal_counts.items():
        cancellation_counts[day_value] = cancellation_counts.get(day_value, 0) + count
    payment_sums = dict(
        db.session.query(Payment.payment_status, func.coalesce(func.sum(Payment.amount), 0))
        .group_by(Payment.payment_status)
        .all()
    )
    first_month_day = today.replace(day=1)
    week_start = today - timedelta(days=6)
    day_start = datetime.combine(today, time.min)
    week_start_datetime = datetime.combine(week_start, time.min)
    month_start_datetime = datetime.combine(first_month_day, time.min)
    booking_period_counts = {
        "today": Booking.query.filter(Booking.created_at >= day_start).count(),
        "week": Booking.query.filter(
            Booking.created_at >= week_start_datetime
        ).count(),
        "month": Booking.query.filter(
            Booking.created_at >= month_start_datetime
        ).count(),
    }
    cancellation_period_counts = {
        "today": Cancellation.query.filter(
            Cancellation.cancelled_at >= day_start
        ).count(),
        "week": Cancellation.query.filter(
            Cancellation.cancelled_at >= week_start_datetime
        ).count(),
        "month": Cancellation.query.filter(
            Cancellation.cancelled_at >= month_start_datetime
        ).count(),
    }
    for period, period_start in (
        ("today", day_start),
        ("week", week_start_datetime),
        ("month", month_start_datetime),
    ):
        cancellation_period_counts[period] += AdminRideRemoval.query.filter(
            AdminRideRemoval.created_at >= period_start
        ).count()
    labels = [(start_day + timedelta(days=offset)).isoformat() for offset in range(7)]

    return {
        "counts": {
            "total_users": users.count(),
            "passengers": users.count(),
            "drivers": users.filter(User.driver_verified.is_(True)).count(),
            "total_rides": Ride.query.count(),
            "active_rides": Ride.query.filter_by(status="active").count(),
            "completed_rides": Ride.query.filter_by(status="completed").count(),
            "bookings": Booking.query.count(),
            "cancelled_rides": Ride.query.filter_by(status="cancelled").count(),
            "payments": Payment.query.count(),
        },
        "periods": {
            "today_rides": Ride.query.filter(Ride.created_at >= day_start).count(),
            "week_rides": Ride.query.filter(
                Ride.created_at >= week_start_datetime
            ).count(),
            "month_rides": Ride.query.filter(
                Ride.created_at >= month_start_datetime
            ).count(),
            "today_signups": users.filter(User.created_at >= day_start).count(),
            "week_signups": users.filter(
                User.created_at >= week_start_datetime
            ).count(),
            "month_signups": users.filter(
                User.created_at >= month_start_datetime
            ).count(),
            "today_bookings": booking_period_counts["today"],
            "week_bookings": booking_period_counts["week"],
            "month_bookings": booking_period_counts["month"],
            "today_cancellations": cancellation_period_counts["today"],
            "week_cancellations": cancellation_period_counts["week"],
            "month_cancellations": cancellation_period_counts["month"],
        },
        "chart_data": {
            "labels": labels,
            "rides": [int(ride_counts.get(label, 0)) for label in labels],
            "bookings": [int(booking_counts.get(label, 0)) for label in labels],
            "passengers": [int(passenger_counts.get(label, 0)) for label in labels],
            "drivers": [int(driver_counts.get(label, 0)) for label in labels],
            "cancellations": [
                int(cancellation_counts.get(label, 0)) for label in labels
            ],
            "payments": {
                "labels": [status.title() for status in ("pending", "paid", "failed", "cancelled", "refunded")],
                "values": [
                    float(payment_sums.get(status, Decimal("0.00")))
                    for status in ("pending", "paid", "failed", "cancelled", "refunded")
                ],
            },
        },
        "environmental": {
            "fuel_saved": db.session.query(
                func.coalesce(func.sum(EnvironmentalStat.estimated_fuel_saved_l), 0)
            ).filter(EnvironmentalStat.participation_role == "passenger").scalar(),
            "co2_reduced": db.session.query(
                func.coalesce(func.sum(EnvironmentalStat.estimated_co2_reduced_kg), 0)
            ).filter(EnvironmentalStat.participation_role == "passenger").scalar(),
        },
    }


@admin_bp.route("/")
@admin_required
def dashboard():
    return render_template("admin/dashboard.html", **_dashboard_context(), reports=False)


@admin_bp.route("/reports")
@admin_required
def reports():
    return render_template("admin/dashboard.html", **_dashboard_context(), reports=True)


@admin_bp.route("/users")
@admin_required
def users():
    search = (request.args.get("q") or "").strip()[:120]
    role_filter = (request.args.get("role") or "").strip()
    query = User.query
    if role_filter == "admin":
        query = query.filter(User.is_admin.is_(True))
    elif role_filter == "driver":
        query = query.filter(
            User.is_admin.is_(False),
            or_(
                User.driver_verified.is_(True),
                User.driver_verification_requested.is_(True),
                User.role == "driver",
            ),
        )
    elif role_filter == "passenger":
        query = query.filter(User.is_admin.is_(False))
    elif role_filter not in ("", "all"):
        role_filter = "all"
    if search:
        like_query = f"%{search}%"
        query = query.filter(
            or_(User.full_name.ilike(like_query), User.email.ilike(like_query))
        )
    page = _paginate(query.order_by(User.created_at.desc()))
    return render_template(
        "admin/users.html",
        page=page,
        search=search,
        role_filter=role_filter or "all",
    )


@admin_bp.route("/users/<int:user_id>")
@admin_required
def user_detail(user_id: int):
    user = db.session.get(User, user_id)
    if user is None:
        abort(404)
    actions = (
        AdminAction.query.filter_by(entity_type="user", entity_id=user.id)
        .order_by(AdminAction.created_at.desc())
        .limit(10)
        .all()
    )
    return render_template("admin/user_detail.html", user=user, actions=actions)


@admin_bp.route("/users/<int:user_id>/account", methods=["POST"])
@admin_required
def update_user_account(user_id: int):
    user = db.session.get(User, user_id)
    if user is None:
        abort(404)
    if user.is_admin or user.id == current_user.id:
        abort(403)

    operation = (request.form.get("operation") or "").strip()
    if operation == "activate":
        user.is_active_account = True
        details = "Activated user account."
    elif operation == "deactivate":
        user.is_active_account = False
        details = "Deactivated user account."
    elif operation == "block":
        user.is_blocked = True
        details = "Blocked user account."
    elif operation == "unblock":
        user.is_blocked = False
        details = "Unblocked user account."
    else:
        abort(400)

    _record_action(operation, "user", user.id, details)
    db.session.commit()
    flash(details, "success")
    return redirect(url_for("admin.user_detail", user_id=user.id))


@admin_bp.route("/users/<int:user_id>/driver-verification", methods=["POST"])
@admin_required
def update_driver_verification(user_id: int):
    user = db.session.get(User, user_id)
    if user is None:
        abort(404)
    if user.is_admin:
        abort(403)

    operation = (request.form.get("operation") or "").strip()
    reason = (request.form.get("reason") or "").strip()[:255]
    if operation == "verify":
        if user.verification_state != "pending":
            flash("This user has not requested driver verification.", "warning")
            return redirect(url_for("admin.user_detail", user_id=user.id))
        if not user.vehicle_make_model or not user.vehicle_plate:
            flash("Vehicle make, model, and registration plate are required for verification.", "warning")
            return redirect(url_for("admin.user_detail", user_id=user.id))
        user.driver_verified = True
        user.driver_verification_requested = False
        user.driver_verification_status = "approved"
        user.driver_rejection_reason = None
        user.driver_verified_at = datetime.now(timezone.utc)
        details = "Verified driver profile after reviewing vehicle details."
        db.session.add(
            Notification(
                user_id=user.id,
                notification_type="driver_verification",
                title="Driver Verification Approved",
                message="Your vehicle details have been approved. You can now publish rides on RideLink.",
                action_url="/dashboard",
            )
        )
    elif operation == "reject":
        user.driver_verified = False
        user.driver_verification_requested = False
        user.driver_verification_status = "rejected"
        user.driver_rejection_reason = (
            reason
            or "Your driver verification request was rejected. Please review and update your vehicle details before resubmitting."
        )
        user.driver_verified_at = None
        details = f"Rejected or revoked driver verification. Reason: {user.driver_rejection_reason}"
        db.session.add(
            Notification(
                user_id=user.id,
                notification_type="driver_verification",
                title="Driver Verification Update",
                message=user.driver_rejection_reason,
                action_url="/profile#vehicle-details",
            )
        )
    else:
        abort(400)

    _record_action(
        f"driver_verification_{operation}", "user", user.id, details
    )
    db.session.commit()
    flash(details, "success")
    return redirect(url_for("admin.user_detail", user_id=user.id))


@admin_bp.route("/drivers")
@admin_required
def drivers():
    return redirect(url_for("admin.users", role="driver"))


@admin_bp.route("/passengers")
@admin_required
def passengers():
    return redirect(url_for("admin.users", role="passenger"))


@admin_bp.route("/rides")
@admin_required
def rides():
    search = (request.args.get("q") or "").strip()[:120]
    status_filter = (request.args.get("status") or "").strip()
    query = Ride.query
    if status_filter in ("scheduled", "active", "completed", "cancelled"):
        query = query.filter(Ride.status == status_filter)
    else:
        status_filter = "all"
    if search:
        like_query = f"%{search}%"
        query = query.join(User, Ride.driver_id == User.id).filter(
            or_(
                Ride.source_name.ilike(like_query),
                Ride.destination_name.ilike(like_query),
                User.full_name.ilike(like_query),
            )
        )
    page = _paginate(query.order_by(Ride.created_at.desc()))
    return render_template(
        "admin/rides.html", page=page, search=search, status_filter=status_filter
    )


@admin_bp.route("/rides/<int:ride_id>/remove", methods=["POST"])
@admin_required
def remove_ride(ride_id: int):
    ride = db.session.get(Ride, ride_id)
    if ride is None:
        abort(404)
    if ride.status not in ("scheduled", "active"):
        flash("Only scheduled or active ride listings can be removed.", "warning")
        return redirect(url_for("admin.rides"))

    stop_ride_tracking(ride)
    ride.status = "cancelled"
    affected_bookings = Booking.query.filter_by(
        ride_id=ride.id, status="confirmed"
    ).all()
    for booking in affected_bookings:
        booking.status = "cancelled"
        if booking.payment and booking.payment.payment_status == "pending":
            booking.payment.payment_status = "cancelled"
        alternatives = find_alternative_rides(
            ride, booking.seats_booked, booking.passenger_id
        )
        removal = AdminRideRemoval(
            booking_id=booking.id,
            admin_id=current_user.id,
            reason="Removed by platform administrators",
            alternative_status="pending_selection" if alternatives else "none_available",
        )
        db.session.add(removal)
        db.session.flush()
        db.session.add(
            Notification(
                user_id=booking.passenger_id,
                notification_type="ride_cancelled",
                title="Ride Removed by RideLink",
                message=(
                    f"The ride {ride.source_name} -> {ride.destination_name} on "
                    f"{ride.travel_date} was removed by platform administrators. "
                    + (
                        f"We found {len(alternatives)} alternative ride(s) for you to review."
                        if alternatives
                        else "No matching alternatives were available, so please search for another ride."
                    )
                ),
                related_ride_id=ride.id,
                related_booking_id=booking.id,
                action_url=f"/admin-alternatives/{removal.id}",
            )
        )
    _record_action(
        "remove_ride",
        "ride",
        ride.id,
        f"Removed ride listing; cancelled {len(affected_bookings)} confirmed booking(s).",
    )
    db.session.commit()
    flash(
        f"Ride listing removed. {len(affected_bookings)} passenger(s) were notified.",
        "success",
    )
    return redirect(url_for("admin.rides"))


@admin_bp.route("/bookings")
@admin_required
def bookings():
    status_filter = (request.args.get("status") or "").strip()
    ride_filter = request.args.get("ride_id", type=int)
    query = Booking.query
    if ride_filter:
        query = query.filter(Booking.ride_id == ride_filter)
    if status_filter in ("confirmed", "completed", "cancelled"):
        query = query.filter(Booking.status == status_filter)
    else:
        status_filter = "all"
    page = _paginate(query.order_by(Booking.created_at.desc()))
    cancellations = (
        Cancellation.query.order_by(Cancellation.cancelled_at.desc())
        .limit(20)
        .all()
    )
    return render_template(
        "admin/bookings.html",
        page=page,
        status_filter=status_filter,
        ride_filter=ride_filter,
        cancellations=cancellations,
    )


@admin_bp.route("/payments")
@admin_required
def payments():
    status_filter = (request.args.get("status") or "").strip()
    query = Payment.query
    if status_filter in ("pending", "paid", "failed", "cancelled", "refunded"):
        query = query.filter(Payment.payment_status == status_filter)
    else:
        status_filter = "all"
    page = _paginate(query.order_by(Payment.created_at.desc()))
    return render_template("admin/payments.html", page=page, status_filter=status_filter)


@admin_bp.route("/payments/export.csv")
@admin_required
def export_payments():
    output = StringIO()
    writer = csv.writer(output)
    writer.writerow(
        ("Payment ID", "Booking ID", "Passenger", "Method", "Amount", "Status", "Date")
    )
    for payment in Payment.query.order_by(Payment.created_at.desc()).yield_per(500):
        writer.writerow(
            (
                payment.id,
                payment.booking_id,
                payment.passenger.full_name,
                payment.payment_method.upper(),
                payment.amount,
                payment.payment_status,
                payment.payment_date or payment.created_at,
            )
        )
    response = make_response(output.getvalue())
    response.headers["Content-Type"] = "text/csv; charset=utf-8"
    response.headers["Content-Disposition"] = 'attachment; filename="ridelink-payments.csv"'
    _record_action("export_payments", "payment_report", 0, "Generated payment CSV report.")
    db.session.commit()
    return response


@admin_bp.route("/complaints")
@admin_required
def complaints():
    page = _paginate(
        Message.query.filter_by(is_reported=True).order_by(Message.created_at.desc()),
        "message_page",
    )
    complaint_page = _paginate(
        SupportComplaint.query.order_by(SupportComplaint.created_at.desc()),
        "complaint_page",
    )
    return render_template(
        "admin/complaints.html", page=page, complaint_page=complaint_page
    )


@admin_bp.route("/complaints/<int:message_id>/review", methods=["POST"])
@admin_required
def review_complaint(message_id: int):
    message = db.session.get(Message, message_id)
    if message is None or not message.is_reported:
        abort(404)
    status = (request.form.get("status") or "").strip()
    action_taken = (request.form.get("action_taken") or "").strip()
    if status not in ("open", "in_review", "resolved") or len(action_taken) > 500:
        abort(400)

    review = message.admin_review
    if review is None:
        review = AdminReview(message_id=message.id, admin_id=current_user.id)
        db.session.add(review)
    review.admin_id = current_user.id
    review.status = status
    review.action_taken = action_taken or None
    review.reviewed_at = datetime.now(timezone.utc)
    _record_action(
        "review_report",
        "message_report",
        message.id,
        f"Set report status to {status}; action: {action_taken or 'No action note entered.'}",
    )
    db.session.commit()
    flash("Report review updated.", "success")
    return redirect(url_for("admin.complaints"))


@admin_bp.route("/complaints/support/<int:complaint_id>/review", methods=["POST"])
@admin_required
def review_support_complaint(complaint_id: int):
    complaint = db.session.get(SupportComplaint, complaint_id)
    if complaint is None:
        abort(404)
    status = (request.form.get("status") or "").strip()
    action_taken = (request.form.get("action_taken") or "").strip()
    if status not in ("open", "in_review", "resolved") or len(action_taken) > 500:
        abort(400)

    complaint.status = status
    complaint.action_taken = action_taken or None
    complaint.admin_id = current_user.id
    complaint.reviewed_at = datetime.now(timezone.utc)
    _record_action(
        "review_support_complaint",
        "support_complaint",
        complaint.id,
        f"Set report status to {status}; action: {action_taken or 'No action note entered.'}",
    )
    db.session.commit()
    flash("Support report review updated.", "success")
    return redirect(url_for("admin.complaints"))


@admin_bp.route("/settings", methods=["GET", "POST"])
@admin_required
def settings():
    if request.method == "POST":
        full_name = (request.form.get("full_name") or "").strip()
        email = (request.form.get("email") or "").strip().lower()
        if not 2 <= len(full_name) <= 120:
            flash("Name must be between 2 and 120 characters.", "danger")
            return redirect(url_for("admin.settings"))
        if len(email) > 120 or not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
            flash("Enter a valid email address.", "danger")
            return redirect(url_for("admin.settings"))

        current_user.full_name = full_name
        current_user.email = email
        _record_action("update_settings", "admin", current_user.id, "Updated administrator name or email.")
        try:
            db.session.commit()
        except IntegrityError:
            db.session.rollback()
            flash("That email address is already in use.", "danger")
            return redirect(url_for("admin.settings"))
        flash("Administrator profile updated.", "success")
        return redirect(url_for("admin.settings"))

    actions = AdminAction.query.order_by(AdminAction.created_at.desc()).limit(25).all()
    return render_template("admin/settings.html", actions=actions)
