from flask import Blueprint, abort, current_app, flash, jsonify, redirect, render_template, request, url_for
from flask_login import current_user, login_required

from app.extensions import db
from app.models import Booking, Payment
from app.services.payment_service import (
    PaymentError,
    authorize_payment_user,
    confirm_cash_payment,
    create_upi_order,
    set_upi_failed_or_cancelled,
    verify_upi_payment,
)
from app.security import driver_required


payments_bp = Blueprint("payments", __name__)


@payments_bp.route("/payments")
@login_required
def payment_history():
    payments = (
        Payment.query.filter(
            (Payment.passenger_id == current_user.id)
            | (Payment.driver_id == current_user.id)
        )
        .order_by(Payment.created_at.desc())
        .all()
    )
    return render_template("payment_history.html", payments=payments)


@payments_bp.route("/payment-history")
@login_required
def payment_history_alias():
    return redirect(url_for("payments.payment_history"))


@payments_bp.route("/payments/<int:booking_id>")
@login_required
def payment_page(booking_id: int):
    booking = db.session.get(Booking, booking_id)
    if booking is None:
        abort(404)
    payment = Payment.query.filter_by(booking_id=booking.id).first()
    if payment is None:
        abort(404)
    if not authorize_payment_user(payment, current_user.id):
        abort(403)
    return render_template(
        "payment.html",
        booking=booking,
        payment=payment,
        razorpay_key_id=current_app.config.get("RAZORPAY_KEY_ID", ""),
    )


@payments_bp.route("/payments/booking/<int:booking_id>")
@login_required
def payment_page_alias(booking_id: int):
    return redirect(url_for("payments.payment_page", booking_id=booking_id))


@payments_bp.route("/payments/<int:booking_id>/cash-confirm", methods=["POST"])
@driver_required
def confirm_cash(booking_id: int):
    payment = Payment.query.filter_by(booking_id=booking_id).first()
    if payment is None:
        abort(404)
    try:
        confirm_cash_payment(payment, current_user.id)
        flash("Cash payment confirmed and recorded as paid.", "success")
    except PaymentError as exc:
        flash(str(exc), "danger")
    return redirect(url_for("payments.payment_page", booking_id=booking_id))


@payments_bp.route("/payments/<int:booking_id>/confirm-cash", methods=["POST"])
@driver_required
def confirm_cash_alias(booking_id: int):
    return confirm_cash(booking_id)


@payments_bp.route("/payments/<int:booking_id>/upi/order", methods=["POST"])
@login_required
def upi_order(booking_id: int):
    payment = Payment.query.filter_by(booking_id=booking_id).first()
    if payment is None:
        return jsonify({"error": "Payment record not found."}), 404
    if payment.passenger_id != current_user.id:
        return jsonify({"error": "Only the booking passenger can initiate UPI payment."}), 403
    try:
        order = create_upi_order(payment)
        return jsonify(order)
    except PaymentError as exc:
        return jsonify({"error": str(exc)}), 400


@payments_bp.route("/payments/<int:booking_id>/upi/create", methods=["POST"])
@login_required
def upi_order_alias(booking_id: int):
    return upi_order(booking_id)


@payments_bp.route("/payments/<int:booking_id>/upi/verify", methods=["POST"])
@login_required
def upi_verify(booking_id: int):
    payment = Payment.query.filter_by(booking_id=booking_id).first()
    if payment is None:
        return jsonify({"error": "Payment record not found."}), 404

    payload = request.get_json(silent=True) or request.form
    try:
        verify_upi_payment(
            payment=payment,
            passenger_id=current_user.id,
            order_id=(payload.get("razorpay_order_id") or payload.get("order_id") or "").strip(),
            razorpay_payment_id=(payload.get("razorpay_payment_id") or payload.get("transaction_id") or "").strip(),
            razorpay_signature=(payload.get("razorpay_signature") or payload.get("signature") or "").strip(),
        )
        return jsonify({"status": "paid", "payment_id": payment.id})
    except PaymentError as exc:
        return jsonify({"error": str(exc)}), 400


@payments_bp.route("/payments/<int:booking_id>/verify", methods=["POST"])
@login_required
def upi_verify_alias(booking_id: int):
    return upi_verify(booking_id)


@payments_bp.route("/payments/<int:booking_id>/upi/cancel", methods=["POST"])
@login_required
def upi_cancel(booking_id: int):
    payment = Payment.query.filter_by(booking_id=booking_id).first()
    if payment is None:
        abort(404)
    payload = request.get_json(silent=True) or request.form
    status = (payload.get("status") or "cancelled").strip().lower()
    try:
        set_upi_failed_or_cancelled(payment, current_user.id, status)
        flash(f"UPI payment marked {status}.", "warning")
    except PaymentError as exc:
        flash(str(exc), "danger")
    return redirect(url_for("payments.payment_page", booking_id=booking_id))


@payments_bp.route("/payments/<int:payment_id>/success")
@login_required
def payment_success(payment_id: int):
    payment = db.session.get(Payment, payment_id)
    if payment is None:
        abort(404)
    if not authorize_payment_user(payment, current_user.id):
        abort(403)
    return render_template("payment_success.html", payment=payment)


@payments_bp.route("/payment-success/<int:payment_id>")
@login_required
def payment_success_alias(payment_id: int):
    return redirect(url_for("payments.payment_success", payment_id=payment_id))
