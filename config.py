import os
from pathlib import Path
from datetime import timedelta
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")


class Config:
    """Base application configuration."""

    SECRET_KEY = os.environ.get("SECRET_KEY")
    SQLALCHEMY_DATABASE_URI = os.environ.get(
        "DATABASE_URL", f"sqlite:///{(BASE_DIR / 'carpool.db').as_posix()}"
    )
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    WTF_CSRF_ENABLED = True
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SECURE = os.environ.get("SESSION_COOKIE_SECURE", "true").lower() == "true"
    SESSION_COOKIE_SAMESITE = "Lax"
    REMEMBER_COOKIE_HTTPONLY = True
    REMEMBER_COOKIE_SECURE = SESSION_COOKIE_SECURE
    REMEMBER_COOKIE_SAMESITE = "Lax"
    PERMANENT_SESSION_LIFETIME = timedelta(hours=12)
    REMEMBER_COOKIE_DURATION = timedelta(days=14)
    PASSWORD_RESET_MAX_AGE_SECONDS = 3600
    LOGIN_RATE_LIMIT = 5
    LOGIN_RATE_WINDOW_MINUTES = 15

    SMTP_HOST = os.environ.get("SMTP_HOST", "")
    SMTP_PORT = int(os.environ.get("SMTP_PORT", "587"))
    SMTP_USERNAME = os.environ.get("SMTP_USERNAME", "")
    SMTP_PASSWORD = os.environ.get("SMTP_PASSWORD", "")
    SMTP_USE_TLS = os.environ.get("SMTP_USE_TLS", "true").lower() == "true"
    MAIL_DEFAULT_SENDER = os.environ.get("MAIL_DEFAULT_SENDER", "")
    PUBLIC_BASE_URL = os.environ.get("PUBLIC_BASE_URL", "")

    # OpenStreetMap, Nominatim and OSRM require no API key.

    # Server-only Razorpay credentials for UPI payments
    RAZORPAY_KEY_ID = os.environ.get("RAZORPAY_KEY_ID", "")
    RAZORPAY_KEY_SECRET = os.environ.get("RAZORPAY_KEY_SECRET", "")
    RAZORPAY_CURRENCY = os.environ.get("RAZORPAY_CURRENCY", "INR")

    # Configurable environmental calculation assumptions
    AVG_FUEL_EFFICIENCY_KM_PER_L = float(
        os.environ.get("AVG_FUEL_EFFICIENCY_KM_PER_L", "15.0")
    )
    FUEL_EMISSION_FACTOR_KG_PER_L = float(
        os.environ.get("FUEL_EMISSION_FACTOR_KG_PER_L", "2.31")
    )

    # Alternative ride matching parameters
    ALT_RIDE_MAX_RADIUS_KM = float(os.environ.get("ALT_RIDE_MAX_RADIUS_KM", "25.0"))
    ALT_RIDE_DATE_WINDOW_DAYS = int(os.environ.get("ALT_RIDE_DATE_WINDOW_DAYS", "1"))

    # Passenger route matching parameters
    RIDE_MATCH_MAX_PICKUP_DETOUR_KM = float(
        os.environ.get("RIDE_MATCH_MAX_PICKUP_DETOUR_KM", "5.0")
    )
    RIDE_MATCH_MAX_DROPOFF_DETOUR_KM = float(
        os.environ.get("RIDE_MATCH_MAX_DROPOFF_DETOUR_KM", "5.0")
    )
    RIDE_MATCH_DEPARTURE_TOLERANCE_MINUTES = int(
        os.environ.get("RIDE_MATCH_DEPARTURE_TOLERANCE_MINUTES", "120")
    )


class TestConfig(Config):
    """Testing configuration using an isolated in-memory or temporary SQLite database."""

    TESTING = True
    WTF_CSRF_ENABLED = False
    SESSION_COOKIE_SECURE = False
    REMEMBER_COOKIE_SECURE = False
    SQLALCHEMY_DATABASE_URI = "sqlite:///:memory:"
