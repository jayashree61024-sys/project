from urllib.parse import urlparse
from flask import Blueprint, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required, login_user, logout_user

from app.extensions import db
from app.models import User

auth_bp = Blueprint("auth", __name__)


def _is_safe_redirect_url(target: str | None) -> bool:
    if not target:
        return False
    parsed = urlparse(target)
    return not parsed.netloc and not parsed.scheme


@auth_bp.route("/register", methods=["GET", "POST"])
def register():
    if current_user.is_authenticated:
        return redirect(url_for("rides.index"))

    if request.method == "POST":
        full_name = (request.form.get("full_name") or "").strip()
        email = (request.form.get("email") or "").strip().lower()
        password = request.form.get("password") or ""
        confirm_password = request.form.get("confirm_password") or ""
        role = (request.form.get("role") or "both").strip()
        phone_number = (request.form.get("phone_number") or "").strip()
        vehicle_make_model = (request.form.get("vehicle_make_model") or "").strip()
        vehicle_plate = (request.form.get("vehicle_plate") or "").strip()

        errors = []
        if len(full_name) < 2:
            errors.append("Full name must be at least 2 characters.")
        if "@" not in email or "." not in email:
            errors.append("Please enter a valid email address.")
        if len(password) < 6:
            errors.append("Password must be at least 6 characters.")
        if password != confirm_password:
            errors.append("Passwords do not match.")
        if role not in ("driver", "passenger", "both"):
            errors.append("Invalid role selected.")
        if User.query.filter_by(email=email).first() is not None:
            errors.append("An account with this email already exists.")

        if errors:
            for err in errors:
                flash(err, "danger")
            return render_template("auth/register.html"), 400

        user = User(
            full_name=full_name,
            email=email,
            role=role,
            phone_number=phone_number or None,
            vehicle_make_model=vehicle_make_model or None,
            vehicle_plate=vehicle_plate or None,
        )
        user.set_password(password)
        db.session.add(user)
        db.session.commit()

        login_user(user)
        flash("Account created successfully! Welcome to RideLink.", "success")
        return redirect(url_for("rides.index"))

    return render_template("auth/register.html")


@auth_bp.route("/login", methods=["GET", "POST"])
def login():
    if current_user.is_authenticated:
        return redirect(url_for("rides.index"))

    if request.method == "POST":
        email = (request.form.get("email") or "").strip().lower()
        password = request.form.get("password") or ""
        remember = bool(request.form.get("remember"))

        user = User.query.filter_by(email=email).first()
        if user is None or not user.check_password(password):
            flash("Invalid email or password.", "danger")
            return render_template("auth/login.html"), 401

        login_user(user, remember=remember)
        flash(f"Welcome back, {user.full_name}!", "success")

        next_url = request.args.get("next")
        if _is_safe_redirect_url(next_url):
            return redirect(next_url)
        return redirect(url_for("rides.index"))

    return render_template("auth/login.html")


@auth_bp.route("/logout", methods=["POST"])
@login_required
def logout():
    logout_user()
    flash("You have been logged out.", "info")
    return redirect(url_for("rides.index"))


@auth_bp.route("/profile", methods=["GET", "POST"])
@login_required
def profile():
    if request.method == "POST":
        full_name = (request.form.get("full_name") or "").strip()
        role = (request.form.get("role") or current_user.role).strip()
        phone_number = (request.form.get("phone_number") or "").strip()
        vehicle_make_model = (request.form.get("vehicle_make_model") or "").strip()
        vehicle_plate = (request.form.get("vehicle_plate") or "").strip()

        if len(full_name) < 2:
            flash("Full name must be at least 2 characters.", "danger")
            return render_template("auth/profile.html"), 400
        if role not in ("driver", "passenger", "both"):
            flash("Invalid account role.", "danger")
            return render_template("auth/profile.html"), 400

        current_user.full_name = full_name
        current_user.role = role
        current_user.phone_number = phone_number or None
        current_user.vehicle_make_model = vehicle_make_model or None
        current_user.vehicle_plate = vehicle_plate or None
        db.session.commit()
        flash("Profile updated successfully.", "success")
        return redirect(url_for("auth.profile"))

    return render_template("auth/profile.html")
