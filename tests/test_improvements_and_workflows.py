from datetime import date, time, timedelta
import json

from app.extensions import db
from app.models import Booking, Payment, Ride, User
from seed_data import ADMIN_EMAIL, ADMIN_PASSWORD, DEMO_PASSWORD, seed_demo_data
from tests.conftest import create_ride, create_user, login_as


def test_admin_login_and_route_protection(client, app):
    seed_demo_data(app)

    bad_login = client.post(
        "/login",
        data={"email": ADMIN_EMAIL, "password": "WrongPassword!123"},
    )
    assert bad_login.status_code == 401
    assert b"loginErrorModal" in bad_login.data

    admin_login = client.post(
        "/login?next=/rides/search",
        data={"email": ADMIN_EMAIL, "password": ADMIN_PASSWORD},
    )
    assert admin_login.status_code == 302
    assert admin_login.headers["Location"].endswith("/admin/")

    admin_dash = client.get("/admin/")
    assert admin_dash.status_code == 200
    assert b"Platform Dashboard" in admin_dash.data

    # Already-authenticated admin visiting /login goes to /admin/
    revisit = client.get("/login")
    assert revisit.status_code == 302
    assert revisit.headers["Location"].endswith("/admin/")

    # Passenger and driver cannot access /admin/ routes
    for email in ("demo.passenger1@ridelink.test", "demo.driver1@ridelink.test"):
        login_as(client, email, password=DEMO_PASSWORD)
        assert client.get("/admin/").status_code == 403
        assert client.get("/admin/users").status_code == 403
        assert client.get("/admin/rides").status_code == 403
        assert client.get("/admin/bookings").status_code == 403
        assert client.get("/admin/payments").status_code == 403


def test_driver_verification_pending_rejected_resubmit_and_approved_flow(client, app):
    with app.app_context():
        admin = create_user("verify-admin@example.com", "Admin User", role="admin")
        admin.is_admin_account = True
        driver = create_user(
            "verify-driver@example.com",
            "Verify Driver",
            role="driver",
        )
        driver.driver_verified = False
        driver.driver_verification_status = "unverified"
        driver.vehicle_make_model = None
        driver.vehicle_plate = None
        driver_id = driver.id
        db.session.commit()

    # 1. Unverified driver sees warning on Driver Dashboard
    login_as(client, "verify-driver@example.com")
    dash = client.get("/dashboard")
    assert dash.status_code == 200
    assert b"Add your vehicle make, model, and registration plate" in dash.data

    # 2. Submit verification request -> sees pending message
    req_res = client.post(
        "/profile",
        data={
            "full_name": "Verify Driver",
            "phone_number": "+91 9876543210",
            "vehicle_make_model": "Tata Punch",
            "vehicle_plate": "KA01AB1234",
            "action": "request_driver_verification",
        },
        follow_redirects=True,
    )
    assert req_res.status_code == 200
    assert b"Verification request submitted" in req_res.data
    dash_pending = client.get("/dashboard")
    assert b"Verification pending:" in dash_pending.data
    assert b"Add your vehicle make, model, and registration plate" not in dash_pending.data

    # 3. Admin rejects with reason -> driver sees rejection message and can resubmit
    login_as(client, "verify-admin@example.com")
    reject_res = client.post(
        f"/admin/users/{driver_id}/driver-verification",
        data={"operation": "reject", "reason": "Plate format unclear"},
        follow_redirects=True,
    )
    assert reject_res.status_code == 200
    assert b"Rejected" in reject_res.data

    login_as(client, "verify-driver@example.com")
    dash_rejected = client.get("/dashboard")
    assert b"Verification rejected:" in dash_rejected.data
    assert b"Plate format unclear" in dash_rejected.data

    # 4. Driver corrects details and resubmits
    resubmit_res = client.post(
        "/profile",
        data={
            "full_name": "Verify Driver",
            "phone_number": "+91 9876543210",
            "vehicle_make_model": "Tata Punch",
            "vehicle_plate": "KA01AB9999",
            "action": "request_driver_verification",
        },
        follow_redirects=True,
    )
    assert resubmit_res.status_code == 200
    assert b"Verification request submitted" in resubmit_res.data

    # 5. Admin approves -> driver sees success message, no warning, and can publish rides
    login_as(client, "verify-admin@example.com")
    approve_res = client.post(
        f"/admin/users/{driver_id}/driver-verification",
        data={"operation": "verify"},
        follow_redirects=True,
    )
    assert approve_res.status_code == 200
    assert b"Approved" in approve_res.data

    login_as(client, "verify-driver@example.com")
    dash_approved = client.get("/dashboard")
    assert b"Driver verification approved!" in dash_approved.data
    assert b"Add your vehicle make, model, and registration plate" not in dash_approved.data
    assert b"Verification pending:" not in dash_approved.data
    assert b"Offer a ride" in dash_approved.data

    create_page = client.get("/rides/create")
    assert create_page.status_code == 200


def test_profile_update_redirects_to_respective_dashboard_with_popup(client, app):
    with app.app_context():
        admin = create_user("prof-admin@example.com", "Admin One", role="admin")
        admin.is_admin_account = True
        create_user("prof-driver@example.com", "Driver One", role="driver")
        create_user("prof-passenger@example.com", "Passenger One", role="passenger")
        db.session.commit()

    # Invalid profile update stays on /profile with error
    login_as(client, "prof-passenger@example.com")
    invalid = client.post(
        "/profile",
        data={"full_name": "A", "phone_number": "123", "action": "save_profile"},
    )
    assert invalid.status_code == 400
    assert b"Profile Settings" in invalid.data
    assert b"Full name must be at least 2 characters." in invalid.data

    # Passenger -> Passenger Dashboard
    pax_res = client.post(
        "/profile",
        data={
            "full_name": "Passenger Updated",
            "phone_number": "+91 9876543211",
            "action": "save_profile",
        },
    )
    assert pax_res.status_code == 302
    assert pax_res.headers["Location"].endswith("/dashboard")
    pax_dash = client.get("/dashboard")
    assert b"Passenger dashboard" in pax_dash.data
    assert b"Profile updated successfully!" in pax_dash.data
    assert b"successPopupModal" in pax_dash.data

    # Driver -> Driver Dashboard
    login_as(client, "prof-driver@example.com")
    drv_res = client.post(
        "/profile",
        data={
            "full_name": "Driver Updated",
            "phone_number": "+91 9876543212",
            "vehicle_make_model": "Toyota Corolla",
            "vehicle_plate": "KA-01-9999",
            "action": "save_profile",
        },
    )
    assert drv_res.status_code == 302
    assert drv_res.headers["Location"].endswith("/dashboard")
    drv_dash = client.get("/dashboard")
    assert b"Driver dashboard" in drv_dash.data
    assert b"Profile updated successfully!" in drv_dash.data
    assert b"successPopupModal" in drv_dash.data

    # Admin -> Admin Dashboard
    login_as(client, "prof-admin@example.com")
    adm_res = client.post(
        "/profile",
        data={
            "full_name": "Admin Updated",
            "phone_number": "+91 9876543213",
            "action": "save_profile",
        },
    )
    assert adm_res.status_code == 302
    assert adm_res.headers["Location"].endswith("/admin/")
    adm_dash = client.get("/admin/")
    assert b"Platform Dashboard" in adm_dash.data
    assert b"Profile updated successfully!" in adm_dash.data
    assert b"successPopupModal" in adm_dash.data


def test_search_aliases_intermediate_stops_and_other_date_suggestions(client, app):
    seed_demo_data(app)
    tomorrow = (date.today() + timedelta(days=1)).isoformat()
    today_str = date.today().isoformat()

    login_as(client, "demo.passenger5@ridelink.test", password=DEMO_PASSWORD)

    # Alias matching: K.S. School of Engineering and Management -> Banashankari
    alias_res = client.get(
        "/rides/search",
        query_string={
            "source": "K.S. School of Engineering and Management, Bengaluru",
            "destination": "  banashankari  ",
            "travel_date": tomorrow,
            "seats": 1,
        },
    )
    assert alias_res.status_code == 200
    assert b"Best Route Matches" in alias_res.data
    assert b"Devika Rao" in alias_res.data

    # Intermediate-stop text search without map coordinates: BTM Layout -> Electronic City
    segment_res = client.get(
        "/rides/search",
        query_string={
            "source": "BTM Layout",
            "destination": "Electronic City",
            "travel_date": tomorrow,
            "seats": 1,
        },
    )
    assert segment_res.status_code == 200
    assert b"Best Route Matches" in segment_res.data

    # Searching today suggests tomorrow's available date from DB
    today_res = client.get(
        "/rides/search",
        query_string={
            "source": "Electronic City",
            "destination": "Koramangala",
            "travel_date": today_str,
            "seats": 1,
        },
    )
    assert today_res.status_code == 200
    assert b"Available rides for this route on other upcoming dates:" in today_res.data
    assert tomorrow.encode() in today_res.data


def test_travel_as_passenger_and_booking_success_popup(client, app):
    seed_demo_data(app)
    tomorrow = (date.today() + timedelta(days=1)).isoformat()

    login_as(client, "demo.driver1@ridelink.test", password=DEMO_PASSWORD)
    dash = client.get("/dashboard")
    assert dash.status_code == 200
    assert b"Travel as Passenger" in dash.data
    assert b"Switch to Passenger" not in dash.data

    search_res = client.get(
        "/rides/search",
        query_string={
            "source": "Electronic City",
            "destination": "Koramangala",
            "travel_date": tomorrow,
            "seats": 1,
        },
    )
    assert search_res.status_code == 200
    assert b"Arjun Menon" in search_res.data
    assert b"KA05PQ6202" in search_res.data

    with app.app_context():
        ride = Ride.query.filter(
            Ride.notes.like("RideLink demo seed v1:ride-02 |%")
        ).one()
        ride_id = ride.id

    book_res = client.post(
        f"/rides/{ride_id}/book",
        data={"seats_booked": "1", "payment_method": "cash"},
        follow_redirects=True,
    )
    assert book_res.status_code == 200
    assert b"Booking Confirmed!" in book_res.data
    assert b"successPopupModal" in book_res.data

    with app.app_context():
        driver = User.query.filter_by(email="demo.driver1@ridelink.test").one()
        assert driver.role == "driver"
        assert driver.driver_verified is True
        booking = Booking.query.filter_by(
            ride_id=ride_id, passenger_id=driver.id, status="confirmed"
        ).one()
        assert Payment.query.filter_by(booking_id=booking.id).one().payment_method == "cash"
