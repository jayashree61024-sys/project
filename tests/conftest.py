import json
from datetime import date, time, timedelta
from decimal import Decimal
import pytest
from sqlalchemy import text

from app import create_app
from app.extensions import db
from app.models import Ride, User
from config import TestConfig


@pytest.fixture()
def app():
    app = create_app(TestConfig)
    with app.app_context():
        db.create_all()
        yield app
        db.session.remove()
        db.session.execute(text("PRAGMA foreign_keys=OFF"))
        db.drop_all()
        db.session.remove()
    with app.app_context():
        db.engine.dispose()


@pytest.fixture()
def client(app):
    return app.test_client()


def create_user(
    email: str,
    full_name: str = "Test User",
    password: str = "secret123",
    role: str = "both",
    phone_number: str = "999-888-7777",
) -> User:
    user = User(
        email=email,
        full_name=full_name,
        role=role,
        phone_number=phone_number,
        vehicle_make_model="Toyota Corolla",
        vehicle_plate="TEST-001",
        driver_verified=True,
    )
    user.set_password(password)
    db.session.add(user)
    db.session.commit()
    return user


def create_ride(
    driver: User,
    source_name: str = "Bengaluru MG Road",
    source_lat: float = 12.9756,
    source_lng: float = 77.6066,
    destination_name: str = "Mysuru Palace",
    destination_lat: float = 12.3052,
    destination_lng: float = 76.6552,
    travel_date: date | None = None,
    departure_time: time = time(9, 0),
    total_seats: int = 3,
    price_per_seat: str = "15.00",
    distance_km: float = 150.0,
    duration_minutes: int = 180,
) -> Ride:
    ride = Ride(
        driver_id=driver.id,
        source_name=source_name,
        source_lat=source_lat,
        source_lng=source_lng,
        destination_name=destination_name,
        destination_lat=destination_lat,
        destination_lng=destination_lng,
        travel_date=travel_date or (date.today() + timedelta(days=1)),
        departure_time=departure_time,
        total_seats=total_seats,
        available_seats=total_seats,
        price_per_seat=Decimal(price_per_seat),
        distance_km=distance_km,
        duration_minutes=duration_minutes,
        encoded_polyline=json.dumps({
            "type": "LineString",
            "coordinates": [
                [source_lng, source_lat],
                [destination_lng, destination_lat],
            ],
        }),
        status="scheduled",
    )
    db.session.add(ride)
    db.session.commit()
    return ride


def login_as(
    client, email: str, password: str = "secret123", mode: str | None = None
):
    client.post("/logout")
    response = client.post(
        "/login",
        data={"email": email, "password": password},
        follow_redirects=True,
    )
    if mode in ("passenger", "driver"):
        response = client.post(
            "/switch-mode",
            data={"mode": mode},
            follow_redirects=True,
        )
    return response
