from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
import re
import secrets
import smtplib
from urllib.parse import urljoin, urlparse

from flask import Blueprint, current_app, flash, redirect, render_template, request, session, url_for
from flask_login import current_user, login_required, login_user, logout_user
from sqlalchemy.exc import IntegrityError

from app.extensions import db
from app.models import LoginAttempt, PasswordResetToken, User

auth_bp = Blueprint("auth", __name__)


def _is_safe_redirect_url(target: str | None) -> bool:
    if not target or not target.startswith("/") or target.startswith("//") or "\\" in target:
        return False
    parsed = urlparse(target)
    return not parsed.netloc and not parsed.scheme


def _password_error(password: str) -> str | None:
    if len(password) < 12:
        return "Password must be at least 12 characters."
    if len(password) > 128:
        return "Password cannot exceed 128 characters."
    if not re.search(r"[a-z]", password) or not re.search(r"[A-Z]", password):
        return "Password must include both lowercase and uppercase letters."
    if not re.search(r"\d", password) or not re.search(r"[^A-Za-z0-9]", password):
        return "Password must include a number and a symbol."
    return None


def _send_password_reset_email(user: User, token: str) -> None:
    host = current_app.config.get("SMTP_HOST")
    sender = current_app.config.get("MAIL_DEFAULT_SENDER")
    public_base_url = current_app.config.get("PUBLIC_BASE_URL", "").rstrip("/")
    public_url = urlparse(public_base_url)
    if not host or not sender or public_url.scheme != "https" or not public_url.netloc:
        current_app.logger.error(
            "Password reset email unavailable: configure SMTP_HOST, "
            "MAIL_DEFAULT_SENDER, and an HTTPS PUBLIC_BASE_URL."
        )
        return

    reset_path = url_for("auth.reset_password", token=token)
    reset_url = urljoin(f"{public_base_url}/", reset_path.lstrip("/"))
    message = EmailMessage()
    message["Subject"] = "Reset your RideLink password"
    message["From"] = sender
    message["To"] = user.email
    message.set_content(
        "A password reset was requested for your RideLink account. "
        f"Use this link within one hour: {reset_url}\n\n"
        "If you did not request this, you can ignore this email."
    )

    try:
        with smtplib.SMTP(host, current_app.config["SMTP_PORT"], timeout=10) as smtp:
            if current_app.config["SMTP_USE_TLS"]:
                smtp.starttls()
            username = current_app.config.get("SMTP_USERNAME")
            if username:
                smtp.login(username, current_app.config.get("SMTP_PASSWORD", ""))
            smtp.send_message(message)
    except (OSError, smtplib.SMTPException):
        current_app.logger.exception("Unable to deliver password reset email.")


@auth_bp.route("/register", methods=["GET", "POST"])
def register():
    if current_user.is_authenticated:
        if current_user.is_admin:
            return redirect(url_for("admin.dashboard"))
        return redirect(url_for("rides.dashboard"))

    if request.method == "POST":
        full_name = (request.form.get("full_name") or "").strip()
        email = (request.form.get("email") or "").strip().lower()
        password = request.form.get("password") or ""
        confirm_password = request.form.get("confirm_password") or ""
        phone_number = (request.form.get("phone_number") or "").strip()

        errors = []
        if len(full_name) < 2:
            errors.append("Full name must be at least 2 characters.")
        if len(email) > 120 or not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
            errors.append("Please enter a valid email address.")
        password_error = _password_error(password)
        if password_error:
            errors.append(password_error)
        if password != confirm_password:
            errors.append("Passwords do not match.")
        if len(full_name) > 120:
            errors.append("Full name cannot exceed 120 characters.")
        if len(phone_number) > 20 or not re.fullmatch(
            r"[+\d][\d\s().-]{6,19}", phone_number
        ):
            errors.append("Enter a valid phone number.")
        if User.query.filter_by(email=email).first() is not None:
            errors.append("An account with this email already exists.")

        if errors:
            for err in errors:
                flash(err, "danger")
            return render_template("auth/register.html"), 400

        user = User(
            full_name=full_name,
            email=email,
            role="passenger",
            phone_number=phone_number,
        )
        user.set_password(password)
        db.session.add(user)
        try:
            db.session.commit()
        except IntegrityError:
            db.session.rollback()
            flash("An account with this email already exists.", "danger")
            return render_template("auth/register.html"), 409

        login_user(user)
        flash("Account created successfully. Welcome to RideLink!", "success")
        return redirect(url_for("rides.dashboard"))

    return render_template("auth/register.html")


@auth_bp.route("/login", methods=["GET", "POST"])
def login():
    if current_user.is_authenticated:
        if current_user.is_admin:
            return redirect(url_for("admin.dashboard"))
        return redirect(url_for("rides.dashboard"))

    if request.method == "POST":
        email = (request.form.get("email") or "").strip().lower()[:120]
        password = request.form.get("password") or ""
        remember = request.form.get("remember") == "on"
        ip_address = (request.remote_addr or "unknown")[:64]
        cutoff = datetime.now(timezone.utc) - timedelta(
            minutes=current_app.config["LOGIN_RATE_WINDOW_MINUTES"]
        )
        LoginAttempt.query.filter(LoginAttempt.attempted_at < cutoff).delete(
            synchronize_session=False
        )
        recent_attempts = LoginAttempt.query.filter(
            LoginAttempt.email == email,
            LoginAttempt.ip_address == ip_address,
            LoginAttempt.attempted_at >= cutoff,
        ).count()
        if recent_attempts >= current_app.config["LOGIN_RATE_LIMIT"]:
            db.session.commit()
            return (
                render_template(
                    "auth/login.html",
                    login_error_modal={
                        "title": "Sign-in temporarily unavailable",
                        "message": "Too many sign-in attempts. Please wait before trying again.",
                    },
                ),
                429,
            )

        user = User.query.filter_by(email=email).first()
        if user is None or not user.is_active or not user.check_password(password):
            db.session.add(LoginAttempt(email=email[:120], ip_address=ip_address))
            db.session.commit()
            return (
                render_template(
                    "auth/login.html",
                    login_error_modal={
                        "title": "Sign-in failed",
                        "message": (
                            "The email or password is incorrect. If this is an Admin "
                            "account, verify its role with the administrator."
                        ),
                    },
                ),
                401,
            )

        if (user.role == "admin") != user.is_admin_account:
            db.session.commit()
            return (
                render_template(
                    "auth/login.html",
                    login_error_modal={
                        "title": "Account role problem",
                        "message": (
                            "This account's Admin role is not configured correctly. "
                            "Contact the site administrator; you have not been signed in."
                        ),
                    },
                ),
                403,
            )

        if user.role not in ("admin", "driver", "passenger", "both"):
            db.session.commit()
            return (
                render_template(
                    "auth/login.html",
                    login_error_modal={
                        "title": "Account role problem",
                        "message": (
                            "This account has an unsupported role. Contact the site "
                            "administrator; you have not been signed in."
                        ),
                    },
                ),
                403,
            )

        LoginAttempt.query.filter_by(email=email, ip_address=ip_address).delete(
            synchronize_session=False
        )
        db.session.commit()
        login_user(user, remember=remember)
        if user.role == "admin":
            return redirect(url_for("admin.dashboard"))
        flash(f"Welcome back, {user.full_name}!", "success")

        next_url = request.args.get("next")
        if _is_safe_redirect_url(next_url):
            return redirect(next_url)
        return redirect(url_for("rides.dashboard"))

    return render_template("auth/login.html")


@auth_bp.route("/admin-login", methods=["GET", "POST"])
@auth_bp.route("/admin/login", methods=["GET", "POST"])
def admin_login():
    if current_user.is_authenticated:
        if current_user.is_admin:
            return redirect(url_for("admin.dashboard"))
        logout_user()

    if request.method == "POST":
        email = (request.form.get("email") or "").strip().lower()[:120]
        password = request.form.get("password") or ""
        user = User.query.filter_by(email=email).first()

        if user is not None and user.is_active and user.check_password(password):
            if not user.is_admin or user.role != "admin":
                return (
                    render_template(
                        "auth/login.html",
                        admin_login=True,
                        login_error_modal={
                            "title": "Access Denied",
                            "message": (
                                "Access Denied! You are not authorized to "
                                "access the Admin Dashboard."
                            ),
                        },
                    ),
                    403,
                )

            login_user(
                user,
                remember=request.form.get("remember") == "on",
            )
            flash("Welcome to the Admin Dashboard.", "success")
            return redirect(url_for("admin.dashboard"))

        return (
            render_template(
                "auth/login.html",
                admin_login=True,
                login_error_modal={
                    "title": "Sign-in failed",
                    "message": "The email or password is incorrect.",
                },
            ),
            401,
        )

    return render_template("auth/login.html", admin_login=True)


@auth_bp.route("/forgot-password", methods=["GET", "POST"])
def forgot_password():
    if request.method == "POST":
        email = (request.form.get("email") or "").strip().lower()[:120]
        user = User.query.filter_by(
            email=email, is_active_account=True, is_blocked=False
        ).first()
        if user is not None:
            PasswordResetToken.query.filter_by(user_id=user.id, used_at=None).delete(
                synchronize_session=False
            )
            token = secrets.token_urlsafe(32)
            db.session.add(
                PasswordResetToken(
                    user_id=user.id,
                    token_digest=PasswordResetToken.digest(token),
                )
            )
            db.session.commit()
            _send_password_reset_email(user, token)
        flash("If an active account matches that email, password reset instructions will be sent.", "info")
        return redirect(url_for("auth.forgot_password"))
    return render_template("auth/forgot_password.html")


@auth_bp.route("/reset-password/<token>", methods=["GET", "POST"])
def reset_password(token):
    digest = PasswordResetToken.digest(token)
    reset_record = PasswordResetToken.query.filter_by(
        token_digest=digest, used_at=None
    ).first()
    max_age = current_app.config["PASSWORD_RESET_MAX_AGE_SECONDS"]
    if (
        reset_record is None
        or (datetime.now(timezone.utc) - reset_record.created_at.replace(tzinfo=timezone.utc)).total_seconds() > max_age
        or not reset_record.user.is_active
    ):
        flash("This password reset link is invalid or has expired.", "danger")
        return render_template("auth/reset_password.html", invalid=True), 400

    if request.method == "POST":
        password = request.form.get("password") or ""
        confirm_password = request.form.get("confirm_password") or ""
        password_error = _password_error(password)
        if password_error or password != confirm_password:
            flash(password_error or "Passwords do not match.", "danger")
            return render_template("auth/reset_password.html", invalid=False), 400

        reset_record.user.set_password(password)
        reset_record.used_at = datetime.now(timezone.utc)
        PasswordResetToken.query.filter(
            PasswordResetToken.user_id == reset_record.user_id,
            PasswordResetToken.id != reset_record.id,
            PasswordResetToken.used_at.is_(None),
        ).update({"used_at": datetime.now(timezone.utc)}, synchronize_session=False)
        db.session.commit()
        flash("Your password has been updated. Please sign in.", "success")
        return redirect(url_for("auth.login"))

    return render_template("auth/reset_password.html", invalid=False)


@auth_bp.route("/logout", methods=["POST"])
@login_required
def logout():
    logout_user()
    flash("You have been logged out.", "info")
    return redirect(url_for("auth.login"))


@auth_bp.route("/profile", methods=["GET", "POST"])
@login_required
def profile():
    if request.method == "POST":
        full_name = (request.form.get("full_name") or "").strip()
        phone_number = (request.form.get("phone_number") or "").strip()
        vehicle_make_model = (request.form.get("vehicle_make_model") or "").strip()
        vehicle_plate = (request.form.get("vehicle_plate") or "").strip()
        action = (request.form.get("action") or "save_profile").strip()

        if len(full_name) < 2:
            flash("Full name must be at least 2 characters.", "danger")
            return render_template("auth/profile.html"), 400
        if len(full_name) > 120:
            flash("Full name cannot exceed 120 characters.", "danger")
            return render_template("auth/profile.html"), 400
        if phone_number and (
            len(phone_number) > 20
            or not re.fullmatch(r"[+\d][\d\s().-]{6,19}", phone_number)
        ):
            flash("Enter a valid phone number.", "danger")
            return render_template("auth/profile.html"), 400

        current_user.full_name = full_name
        current_user.phone_number = phone_number or None
        if current_user.can_drive():
            vehicle_changed = (
                current_user.vehicle_make_model != (vehicle_make_model[:100] or None)
                or current_user.vehicle_plate != (vehicle_plate[:30] or None)
            )
            current_user.vehicle_make_model = vehicle_make_model[:100] or None
            current_user.vehicle_plate = vehicle_plate[:30] or None
            if vehicle_changed:
                was_verified = current_user.driver_verified
                current_user.driver_verified = False
                current_user.driver_verified_at = None
                current_user.driver_verification_requested = False
                current_user.driver_verification_status = "unverified"
                current_user.driver_rejection_reason = None
                if was_verified:
                    flash(
                        "Your vehicle details changed. Request driver verification again before offering another ride.",
                        "warning",
                    )

            if action == "request_driver_verification":
                if not current_user.vehicle_make_model or not current_user.vehicle_plate:
                    flash(
                        "Enter both your vehicle make and model and registration plate before requesting verification.",
                        "danger",
                    )
                    return render_template("auth/profile.html"), 400
                if current_user.driver_verified:
                    flash("Your driver profile is already verified.", "info")
                else:
                    current_user.driver_verification_requested = True
                    current_user.driver_verification_status = "pending"
                    current_user.driver_rejection_reason = None
                    db.session.commit()
                    flash(
                        "Driver verification requested. You can offer rides after an administrator approves your vehicle details.",
                        "success",
                    )
                    return redirect(url_for("auth.profile"))
            elif action != "save_profile":
                return render_template("auth/profile.html"), 400

        db.session.commit()
        flash("Profile updated successfully!", "success")
        session["success_popup"] = {
            "title": "Profile Updated",
            "message": "Profile updated successfully!",
        }
        if current_user.is_admin:
            return redirect(url_for("admin.dashboard"))
        return redirect(url_for("rides.dashboard"))

    return render_template("auth/profile.html")
