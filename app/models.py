from datetime import datetime, timezone
from decimal import Decimal
import hashlib
from flask_login import UserMixin
from sqlalchemy import CheckConstraint, Index, UniqueConstraint, text
from sqlalchemy.ext.hybrid import hybrid_property
from werkzeug.security import check_password_hash, generate_password_hash

from app.extensions import db, login_manager


def utcnow():
    """Return timezone-aware UTC datetime for consistent timestamps."""
    return datetime.now(timezone.utc)


class User(UserMixin, db.Model):
    """Registered platform user (administrator, driver, or passenger)."""

    __tablename__ = "users"

    id = db.Column(db.Integer, primary_key=True)
    full_name = db.Column(db.String(120), nullable=False)
    email = db.Column(db.String(120), unique=True, nullable=False, index=True)
    password_hash = db.Column(db.String(255), nullable=False)
    phone_number = db.Column(db.String(20), nullable=True)
    role = db.Column(db.String(20), nullable=False, default="both")
    is_admin_account = db.Column(
        db.Boolean, nullable=False, default=False, server_default=text("0")
    )
    is_blocked = db.Column(
        db.Boolean, nullable=False, default=False, server_default=text("0")
    )
    vehicle_make_model = db.Column(db.String(100), nullable=True)
    vehicle_plate = db.Column(db.String(30), nullable=True)
    driver_verified = db.Column(
        db.Boolean, nullable=False, default=False, server_default=text("0")
    )
    driver_verification_requested = db.Column(
        db.Boolean, nullable=False, default=False, server_default=text("0")
    )
    driver_verification_status = db.Column(
        db.String(20), nullable=False, default="unverified", server_default="unverified"
    )
    driver_rejection_reason = db.Column(db.String(255), nullable=True)
    driver_verified_at = db.Column(db.DateTime(timezone=True), nullable=True)
    is_active_account = db.Column(db.Boolean, nullable=False, default=True)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)

    __table_args__ = (
        CheckConstraint(
            "role IN ('driver', 'passenger', 'both', 'admin')",
            name="ck_users_role",
        ),
        CheckConstraint(
            "driver_verification_status IN ('unverified', 'pending', 'approved', 'rejected')",
            name="ck_users_driver_verification_status",
        ),
    )

    rides_driven = db.relationship(
        "Ride", back_populates="driver", lazy="dynamic", foreign_keys="Ride.driver_id"
    )
    bookings = db.relationship(
        "Booking",
        back_populates="passenger",
        lazy="dynamic",
        foreign_keys="Booking.passenger_id",
    )
    notifications = db.relationship(
        "Notification", back_populates="user", lazy="dynamic", cascade="all, delete-orphan"
    )
    environmental_stats = db.relationship(
        "EnvironmentalStat",
        back_populates="user",
        lazy="dynamic",
        cascade="all, delete-orphan",
    )
    passenger_payments = db.relationship(
        "Payment",
        back_populates="passenger",
        lazy="dynamic",
        foreign_keys="Payment.passenger_id",
    )
    driver_payments = db.relationship(
        "Payment",
        back_populates="driver",
        lazy="dynamic",
        foreign_keys="Payment.driver_id",
    )

    @property
    def is_active(self):
        return self.is_active_account and not self.is_blocked

    @hybrid_property
    def is_admin(self) -> bool:
        return self.role == "admin" or self.is_admin_account

    @is_admin.expression
    def is_admin(cls):
        return (cls.role == "admin") | cls.is_admin_account.is_(True)

    def set_password(self, password: str) -> None:
        self.password_hash = generate_password_hash(password)

    def check_password(self, password: str) -> bool:
        return check_password_hash(self.password_hash, password)

    def can_drive(self) -> bool:
        return not self.is_admin and self.role in ("driver", "both")

    def can_book(self) -> bool:
        return not self.is_admin and self.role in ("passenger", "driver", "both")

    @property
    def verification_state(self) -> str:
        """Return consistent verification state derived from the latest DB fields."""
        if self.driver_verified:
            return "approved"
        if self.driver_verification_requested or self.driver_verification_status == "pending":
            return "pending"
        if self.driver_verification_status == "rejected":
            return "rejected"
        return "unverified"

    @property
    def role_label(self) -> str:
        """Display the account's actual role without combining capabilities."""
        if self.is_admin:
            return "Administrator"
        if self.role == "driver":
            return "Driver"
        if self.role == "passenger":
            return "Passenger"
        # "both" is retained only for backwards compatibility with older accounts.
        return "Driver" if self.can_drive() else "Passenger"


class LoginAttempt(db.Model):
    """Failed login attempt used to throttle repeated credential guesses."""

    __tablename__ = "login_attempts"

    id = db.Column(db.Integer, primary_key=True)
    email = db.Column(db.String(120), nullable=False, index=True)
    ip_address = db.Column(db.String(64), nullable=False, index=True)
    attempted_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow, index=True)


class PasswordResetToken(db.Model):
    """Single-use password reset token; only its SHA-256 digest is persisted."""

    __tablename__ = "password_reset_tokens"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, index=True)
    token_digest = db.Column(db.String(64), nullable=False, unique=True, index=True)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)
    used_at = db.Column(db.DateTime(timezone=True), nullable=True)

    user = db.relationship("User")

    @staticmethod
    def digest(token: str) -> str:
        return hashlib.sha256(token.encode("utf-8")).hexdigest()


@login_manager.user_loader
def load_user(user_id):
    return db.session.get(User, int(user_id))


class Ride(db.Model):
    """Published carpool ride with OpenStreetMap route coordinates and live tracking state."""

    __tablename__ = "rides"

    id = db.Column(db.Integer, primary_key=True)
    driver_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, index=True)

    source_name = db.Column(db.String(255), nullable=False)
    source_place_id = db.Column(db.String(128), nullable=True)
    source_lat = db.Column(db.Float, nullable=False)
    source_lng = db.Column(db.Float, nullable=False)

    destination_name = db.Column(db.String(255), nullable=False)
    destination_place_id = db.Column(db.String(128), nullable=True)
    destination_lat = db.Column(db.Float, nullable=False)
    destination_lng = db.Column(db.Float, nullable=False)

    travel_date = db.Column(db.Date, nullable=False, index=True)
    departure_time = db.Column(db.Time, nullable=False)

    total_seats = db.Column(db.Integer, nullable=False)
    available_seats = db.Column(db.Integer, nullable=False)
    price_per_seat = db.Column(db.Numeric(10, 2), nullable=False, default=Decimal("0.00"))

    distance_km = db.Column(db.Float, nullable=False)
    duration_minutes = db.Column(db.Integer, nullable=False)
    encoded_polyline = db.Column(db.Text, nullable=True)
    notes = db.Column(db.String(500), nullable=True)

    status = db.Column(db.String(20), nullable=False, default="scheduled", index=True)
    is_tracking_enabled = db.Column(db.Boolean, nullable=False, default=False)
    tracking_consent_at = db.Column(db.DateTime(timezone=True), nullable=True)
    started_at = db.Column(db.DateTime(timezone=True), nullable=True)
    completed_at = db.Column(db.DateTime(timezone=True), nullable=True)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)

    __table_args__ = (
        CheckConstraint("total_seats >= 1", name="ck_rides_total_seats"),
        CheckConstraint(
            "available_seats >= 0 AND available_seats <= total_seats",
            name="ck_rides_available_seats",
        ),
        CheckConstraint("price_per_seat >= 0", name="ck_rides_price_non_negative"),
        CheckConstraint("distance_km > 0", name="ck_rides_distance_positive"),
        CheckConstraint("duration_minutes > 0", name="ck_rides_duration_positive"),
        CheckConstraint(
            "source_lat >= -90 AND source_lat <= 90 AND destination_lat >= -90 AND destination_lat <= 90",
            name="ck_rides_lat_bounds",
        ),
        CheckConstraint(
            "source_lng >= -180 AND source_lng <= 180 AND destination_lng >= -180 AND destination_lng <= 180",
            name="ck_rides_lng_bounds",
        ),
        CheckConstraint(
            "status IN ('scheduled', 'active', 'completed', 'cancelled')",
            name="ck_rides_status",
        ),
    )

    driver = db.relationship("User", back_populates="rides_driven", foreign_keys=[driver_id])
    bookings = db.relationship("Booking", back_populates="ride", lazy="dynamic")
    locations = db.relationship(
        "RideLocation",
        back_populates="ride",
        lazy="dynamic",
        order_by="RideLocation.recorded_at.desc()",
    )


class Booking(db.Model):
    """Passenger booking for a ride, anchoring private messaging and cancellation history."""

    __tablename__ = "bookings"

    id = db.Column(db.Integer, primary_key=True)
    ride_id = db.Column(db.Integer, db.ForeignKey("rides.id"), nullable=False, index=True)
    passenger_id = db.Column(
        db.Integer, db.ForeignKey("users.id"), nullable=False, index=True
    )
    seats_booked = db.Column(db.Integer, nullable=False, default=1)
    total_price = db.Column(db.Numeric(10, 2), nullable=False)
    payment_method = db.Column(
        db.String(20), nullable=False, default="cash", server_default="cash"
    )
    status = db.Column(db.String(20), nullable=False, default="confirmed", index=True)
    rebooked_from_cancellation_id = db.Column(
        db.Integer,
        db.ForeignKey("cancellations.id", use_alter=True, name="fk_booking_rebooked_cancellation"),
        nullable=True,
    )
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at = db.Column(
        db.DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow
    )

    __table_args__ = (
        CheckConstraint("seats_booked >= 1", name="ck_bookings_seats_positive"),
        CheckConstraint("total_price >= 0", name="ck_bookings_price_non_negative"),
        CheckConstraint(
            "payment_method IN ('cash', 'upi')", name="ck_bookings_payment_method"
        ),
        CheckConstraint(
            "status IN ('confirmed', 'cancelled', 'completed')",
            name="ck_bookings_status",
        ),
        Index(
            "uq_active_booking_per_passenger_ride",
            "ride_id",
            "passenger_id",
            unique=True,
            sqlite_where=text("status = 'confirmed'"),
        ),
    )

    ride = db.relationship("Ride", back_populates="bookings")
    passenger = db.relationship("User", back_populates="bookings", foreign_keys=[passenger_id])
    messages = db.relationship(
        "Message",
        back_populates="booking",
        lazy="dynamic",
        order_by="Message.created_at.asc()",
    )
    payment = db.relationship(
        "Payment",
        back_populates="booking",
        uselist=False,
        cascade="all, delete-orphan",
    )


class Payment(db.Model):
    """Cash or UPI payment record associated with exactly one booking."""

    __tablename__ = "payments"

    id = db.Column(db.Integer, primary_key=True)
    booking_id = db.Column(
        db.Integer, db.ForeignKey("bookings.id"), nullable=False, unique=True, index=True
    )
    passenger_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, index=True)
    driver_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, index=True)
    amount = db.Column(db.Numeric(10, 2), nullable=False)
    payment_method = db.Column(db.String(20), nullable=False)
    payment_status = db.Column(db.String(20), nullable=False, default="pending", index=True)
    transaction_id = db.Column(db.String(255), nullable=True, unique=True)
    gateway_order_id = db.Column(db.String(255), nullable=True, unique=True)
    payment_date = db.Column(db.DateTime(timezone=True), nullable=True)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)

    __table_args__ = (
        CheckConstraint("amount >= 0", name="ck_payments_amount_non_negative"),
        CheckConstraint(
            "payment_method IN ('cash', 'upi')",
            name="ck_payments_method",
        ),
        CheckConstraint(
            "payment_status IN ('pending', 'paid', 'failed', 'cancelled', 'refunded')",
            name="ck_payments_status",
        ),
    )

    booking = db.relationship("Booking", back_populates="payment")
    passenger = db.relationship(
        "User", back_populates="passenger_payments", foreign_keys=[passenger_id]
    )
    driver = db.relationship(
        "User", back_populates="driver_payments", foreign_keys=[driver_id]
    )


class Message(db.Model):
    """Private booking-based conversation message between driver and passenger."""

    __tablename__ = "messages"

    id = db.Column(db.Integer, primary_key=True)
    booking_id = db.Column(db.Integer, db.ForeignKey("bookings.id"), nullable=False, index=True)
    ride_id = db.Column(db.Integer, db.ForeignKey("rides.id"), nullable=False, index=True)
    sender_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, index=True)
    recipient_id = db.Column(
        db.Integer, db.ForeignKey("users.id"), nullable=False, index=True
    )
    content = db.Column(db.Text, nullable=False)
    is_read = db.Column(db.Boolean, nullable=False, default=False, index=True)
    read_at = db.Column(db.DateTime(timezone=True), nullable=True)

    is_reported = db.Column(db.Boolean, nullable=False, default=False)
    report_reason = db.Column(db.String(255), nullable=True)
    reported_by_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=True)
    reported_at = db.Column(db.DateTime(timezone=True), nullable=True)

    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow, index=True)

    __table_args__ = (
        CheckConstraint("length(trim(content)) >= 1", name="ck_messages_non_empty"),
    )

    booking = db.relationship("Booking", back_populates="messages")
    sender = db.relationship("User", foreign_keys=[sender_id])
    recipient = db.relationship("User", foreign_keys=[recipient_id])
    reported_by = db.relationship("User", foreign_keys=[reported_by_id])
    admin_review = db.relationship(
        "AdminReview", back_populates="message", uselist=False
    )


class Notification(db.Model):
    """In-app notifications for bookings, cancellations, alternatives, and messages."""

    __tablename__ = "notifications"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, index=True)
    notification_type = db.Column(db.String(40), nullable=False)
    title = db.Column(db.String(150), nullable=False)
    message = db.Column(db.Text, nullable=False)
    related_ride_id = db.Column(db.Integer, db.ForeignKey("rides.id"), nullable=True)
    related_booking_id = db.Column(db.Integer, db.ForeignKey("bookings.id"), nullable=True)
    action_url = db.Column(db.String(255), nullable=True)
    is_read = db.Column(db.Boolean, nullable=False, default=False, index=True)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow, index=True)

    user = db.relationship("User", back_populates="notifications")


class RideLocation(db.Model):
    """Authorized driver GPS coordinates stored during active rides."""

    __tablename__ = "ride_locations"

    id = db.Column(db.Integer, primary_key=True)
    ride_id = db.Column(db.Integer, db.ForeignKey("rides.id"), nullable=False, index=True)
    driver_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    latitude = db.Column(db.Float, nullable=False)
    longitude = db.Column(db.Float, nullable=False)
    accuracy_meters = db.Column(db.Float, nullable=True)
    heading = db.Column(db.Float, nullable=True)
    speed_mps = db.Column(db.Float, nullable=True)
    recorded_at = db.Column(
        db.DateTime(timezone=True), nullable=False, default=utcnow, index=True
    )

    __table_args__ = (
        CheckConstraint("latitude >= -90 AND latitude <= 90", name="ck_ride_loc_lat"),
        CheckConstraint("longitude >= -180 AND longitude <= 180", name="ck_ride_loc_lng"),
    )

    ride = db.relationship("Ride", back_populates="locations")


class EnvironmentalStat(db.Model):
    """Auditable per-user, per-completed-ride environmental impact estimate."""

    __tablename__ = "environmental_stats"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, index=True)
    ride_id = db.Column(db.Integer, db.ForeignKey("rides.id"), nullable=False, index=True)
    participation_role = db.Column(db.String(20), nullable=False)
    shared_distance_km = db.Column(db.Float, nullable=False)
    avoided_vehicle_km = db.Column(db.Float, nullable=False)
    fuel_efficiency_km_per_l = db.Column(db.Float, nullable=False)
    emission_factor_kg_per_l = db.Column(db.Float, nullable=False)
    estimated_fuel_saved_l = db.Column(db.Float, nullable=False)
    estimated_co2_reduced_kg = db.Column(db.Float, nullable=False)
    ride_completed_at = db.Column(db.DateTime(timezone=True), nullable=False, index=True)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)

    __table_args__ = (
        UniqueConstraint("user_id", "ride_id", name="uq_env_stat_user_ride"),
        CheckConstraint(
            "participation_role IN ('driver', 'passenger')", name="ck_env_role"
        ),
    )

    user = db.relationship("User", back_populates="environmental_stats")
    ride = db.relationship("Ride")


class Cancellation(db.Model):
    """Records cancelled bookings and tracks alternative ride allocation status."""

    __tablename__ = "cancellations"

    id = db.Column(db.Integer, primary_key=True)
    booking_id = db.Column(db.Integer, db.ForeignKey("bookings.id"), nullable=False, index=True)
    ride_id = db.Column(db.Integer, db.ForeignKey("rides.id"), nullable=False, index=True)
    passenger_id = db.Column(
        db.Integer, db.ForeignKey("users.id"), nullable=False, index=True
    )
    cancelled_by_user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    cancelled_by_role = db.Column(db.String(20), nullable=False)
    seats_released = db.Column(db.Integer, nullable=False)
    reason = db.Column(db.String(255), nullable=True)
    alternative_status = db.Column(
        db.String(30), nullable=False, default="pending_selection"
    )
    replacement_booking_id = db.Column(
        db.Integer, db.ForeignKey("bookings.id"), nullable=True
    )
    cancelled_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)

    __table_args__ = (
        CheckConstraint(
            "cancelled_by_role IN ('passenger', 'driver')",
            name="ck_cancellation_actor_role",
        ),
        CheckConstraint(
            "alternative_status IN ('pending_selection', 'confirmed', 'none_available', 'declined')",
            name="ck_cancellation_alt_status",
        ),
    )

    booking = db.relationship("Booking", foreign_keys=[booking_id])
    ride = db.relationship("Ride", foreign_keys=[ride_id])
    passenger = db.relationship("User", foreign_keys=[passenger_id])
    replacement_booking = db.relationship("Booking", foreign_keys=[replacement_booking_id])


class AdminRideRemoval(db.Model):
    """Records passenger alternatives for bookings cancelled by an administrator."""

    __tablename__ = "admin_ride_removals"

    id = db.Column(db.Integer, primary_key=True)
    booking_id = db.Column(
        db.Integer, db.ForeignKey("bookings.id"), nullable=False, unique=True, index=True
    )
    admin_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    reason = db.Column(db.String(255), nullable=False)
    alternative_status = db.Column(
        db.String(30), nullable=False, default="pending_selection"
    )
    replacement_booking_id = db.Column(
        db.Integer, db.ForeignKey("bookings.id"), nullable=True
    )
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)

    __table_args__ = (
        CheckConstraint(
            "alternative_status IN ('pending_selection', 'confirmed', 'none_available', 'declined')",
            name="ck_admin_ride_removals_alt_status",
        ),
    )

    booking = db.relationship("Booking", foreign_keys=[booking_id])
    administrator = db.relationship("User")
    replacement_booking_record = db.relationship(
        "Booking", foreign_keys=[replacement_booking_id]
    )

    @property
    def ride(self):
        return self.booking.ride

    @property
    def passenger_id(self):
        return self.booking.passenger_id

    @property
    def seats_released(self):
        return self.booking.seats_booked

    @property
    def cancelled_by_role(self):
        return "RideLink administrator"

    @property
    def replacement_booking(self):
        return self.replacement_booking_record


class AdminReview(db.Model):
    """Administrative review state for a reported in-app message."""

    __tablename__ = "admin_reviews"

    id = db.Column(db.Integer, primary_key=True)
    message_id = db.Column(
        db.Integer, db.ForeignKey("messages.id"), nullable=False, unique=True
    )
    admin_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    status = db.Column(db.String(20), nullable=False, default="open")
    action_taken = db.Column(db.String(500), nullable=True)
    reviewed_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)

    __table_args__ = (
        CheckConstraint(
            "status IN ('open', 'in_review', 'resolved')",
            name="ck_admin_reviews_status",
        ),
    )

    message = db.relationship("Message", back_populates="admin_review")
    administrator = db.relationship("User")


class SupportComplaint(db.Model):
    """Ride or participant issue submitted by an authorized booking participant."""

    __tablename__ = "support_complaints"

    id = db.Column(db.Integer, primary_key=True)
    reporter_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, index=True)
    reported_user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=True, index=True)
    booking_id = db.Column(db.Integer, db.ForeignKey("bookings.id"), nullable=False, index=True)
    ride_id = db.Column(db.Integer, db.ForeignKey("rides.id"), nullable=False, index=True)
    category = db.Column(db.String(30), nullable=False)
    description = db.Column(db.Text, nullable=False)
    status = db.Column(db.String(20), nullable=False, default="open", index=True)
    action_taken = db.Column(db.String(500), nullable=True)
    admin_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=True)
    reviewed_at = db.Column(db.DateTime(timezone=True), nullable=True)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow, index=True)

    __table_args__ = (
        CheckConstraint(
            "category IN ('user_conduct', 'ride_safety', 'payment_issue', 'other')",
            name="ck_support_complaints_category",
        ),
        CheckConstraint(
            "status IN ('open', 'in_review', 'resolved')",
            name="ck_support_complaints_status",
        ),
        CheckConstraint("length(trim(description)) >= 1", name="ck_support_complaints_description"),
    )

    reporter = db.relationship("User", foreign_keys=[reporter_id])
    reported_user = db.relationship("User", foreign_keys=[reported_user_id])
    administrator = db.relationship("User", foreign_keys=[admin_id])
    booking = db.relationship("Booking")
    ride = db.relationship("Ride")


class AdminAction(db.Model):
    """Audit record for a state-changing administrative action."""

    __tablename__ = "admin_actions"

    id = db.Column(db.Integer, primary_key=True)
    admin_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, index=True)
    action = db.Column(db.String(80), nullable=False)
    entity_type = db.Column(db.String(40), nullable=False)
    entity_id = db.Column(db.Integer, nullable=False)
    details = db.Column(db.Text, nullable=True)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow, index=True)

    administrator = db.relationship("User")
