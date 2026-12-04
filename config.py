import os
from pathlib import Path
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")


class Config:
    """Base application configuration."""

    SECRET_KEY = os.environ.get("SECRET_KEY", "dev-carpool-secret-key-change-in-prod")
    SQLALCHEMY_DATABASE_URI = os.environ.get(
        "DATABASE_URL", f"sqlite:///{(BASE_DIR / 'carpool.db').as_posix()}"
    )
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    WTF_CSRF_ENABLED = True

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


class TestConfig(Config):
    """Testing configuration using an isolated in-memory or temporary SQLite database."""

    TESTING = True
    WTF_CSRF_ENABLED = False
    SQLALCHEMY_DATABASE_URI = "sqlite:///:memory:"
