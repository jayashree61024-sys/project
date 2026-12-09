import base64
import hashlib
import hmac
import json
import urllib.request
from datetime import datetime, timezone
from decimal import Decimal

from flask import current_app

from app.extensions import db
from app.models import Payment


class PaymentError(ValueError):
    pass


def authorize_payment_user(payment: Payment, user_id: int) -> bool:
    return user_id in (payment.passenger_id, payment.driver_id)


def confirm_cash_payment(payment: Payment, driver_id: int) -> Payment:
    if payment.driver_id != driver_id:
        raise PaymentError("Only the ride driver can confirm cash receipt.")
    if payment.payment_method != "cash":
        raise PaymentError("This booking does not use cash payment.")
    if payment.payment_status == "paid":
        return payment
    if payment.payment_status in ("failed", "cancelled", "refunded"):
        raise PaymentError("This payment cannot be confirmed.")

    payment.payment_status = "paid"
    payment.payment_date = datetime.now(timezone.utc)
    db.session.commit()
    return payment


def create_upi_order(payment: Payment) -> dict:
    if payment.payment_method != "upi":
        raise PaymentError("This booking does not use UPI payment.")
    if payment.payment_status == "paid":
        raise PaymentError("This payment has already been paid.")
    if payment.booking.status != "confirmed":
        raise PaymentError("This booking is no longer active for payment.")

    key_id = current_app.config.get("RAZORPAY_KEY_ID", "")
    key_secret = current_app.config.get("RAZORPAY_KEY_SECRET", "")
    if not key_id or not key_secret:
        raise PaymentError(
            "UPI gateway is not configured. Set RAZORPAY_KEY_ID and RAZORPAY_KEY_SECRET."
        )

    amount_paise = int(Decimal(str(payment.amount)) * 100)
    payload = json.dumps(
        {
            "amount": amount_paise,
            "currency": current_app.config.get("RAZORPAY_CURRENCY", "INR"),
            "receipt": f"booking_{payment.booking_id}",
            "payment_capture": 1,
        }
    ).encode("utf-8")

    auth = base64.b64encode(f"{key_id}:{key_secret}".encode("utf-8"))
    request = urllib.request.Request(
        "https://api.razorpay.com/v1/orders",
        data=payload,
        headers={
            "Authorization": f"Basic {auth.decode('ascii')}",
            "Content-Type": "application/json",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=15) as response:
            order = json.loads(response.read().decode("utf-8"))
    except Exception as exc:
        raise PaymentError("Unable to create a UPI payment order.") from exc

    if not order.get("id"):
        raise PaymentError("The payment gateway did not return an order ID.")

    existing = Payment.query.filter_by(gateway_order_id=order["id"]).first()
    if existing is not None and existing.id != payment.id:
        raise PaymentError("This gateway order is already linked to another payment.")

    payment.gateway_order_id = order["id"]
    db.session.commit()
    return {
        "order_id": order["id"],
        "amount": amount_paise,
        "currency": order.get("currency", "INR"),
        "key_id": key_id,
        "booking_id": payment.booking_id,
    }


def verify_upi_payment(
    payment: Payment,
    passenger_id: int,
    order_id: str,
    razorpay_payment_id: str,
    razorpay_signature: str,
) -> Payment:
    if payment.passenger_id != passenger_id:
        raise PaymentError("Only the passenger who booked the ride can verify payment.")
    if payment.payment_method != "upi":
        raise PaymentError("This booking does not use UPI payment.")
    if payment.payment_status == "paid":
        if payment.transaction_id == razorpay_payment_id:
            return payment
        raise PaymentError("This booking has already been paid.")
    if payment.booking.status != "confirmed":
        raise PaymentError("This booking is no longer active for payment.")

    if not order_id or not razorpay_payment_id or not razorpay_signature:
        raise PaymentError("Incomplete UPI payment verification data.")
    if payment.gateway_order_id and order_id != payment.gateway_order_id:
        raise PaymentError("Payment order does not match this booking.")

    key_secret = current_app.config.get("RAZORPAY_KEY_SECRET", "")
    if not key_secret:
        raise PaymentError("UPI payment verification is not configured.")

    signed_data = f"{order_id}|{razorpay_payment_id}".encode("utf-8")
    expected = hmac.new(
        key_secret.encode("utf-8"), signed_data, hashlib.sha256
    ).hexdigest()
    if not hmac.compare_digest(expected, razorpay_signature):
        raise PaymentError("UPI payment signature verification failed.")

    existing = Payment.query.filter_by(transaction_id=razorpay_payment_id).first()
    if existing is not None and existing.id != payment.id:
        raise PaymentError("This transaction has already been used.")

    payment.gateway_order_id = order_id
    payment.transaction_id = razorpay_payment_id
    payment.payment_status = "paid"
    payment.payment_date = datetime.now(timezone.utc)
    db.session.commit()
    return payment


def set_upi_failed_or_cancelled(
    payment: Payment, passenger_id: int, status: str
) -> Payment:
    if payment.passenger_id != passenger_id:
        raise PaymentError("Only the booking passenger can update this payment.")
    if payment.payment_status == "paid":
        raise PaymentError("A successful payment cannot be changed to failed or cancelled.")
    if status not in ("failed", "cancelled"):
        raise PaymentError("Invalid UPI payment status.")
    payment.payment_status = status
    db.session.commit()
    return payment
