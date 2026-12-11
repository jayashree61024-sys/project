from app.extensions import db
from app.models import (
    AdminAction,
    AdminRideRemoval,
    AdminReview,
    Booking,
    EnvironmentalStat,
    Message,
    Notification,
    Payment,
    Ride,
    SupportComplaint,
    User,
)
from app.routes.admin import _dashboard_context
from app.services.environmental_service import record_environmental_impact_for_ride
from app.services.booking_service import create_booking
from tests.conftest import create_ride, create_user, login_as


def create_admin(email="admin@example.com"):
    administrator = create_user(email, "Platform Admin")
    administrator.role = "admin"
    administrator.is_admin_account = True
    db.session.commit()
    return administrator


def test_guest_home_and_role_specific_navigation(client, app):
    with app.app_context():
        passenger = create_user(
            "nav-passenger@example.com", "Passenger", role="passenger"
        )
        driver = create_user("nav-driver@example.com", "Driver", role="driver")
        passenger_email = passenger.email
        driver_email = driver.email

    guest_home = client.get("/")
    assert b"RideLink" in guest_home.data
    assert b"Login" in guest_home.data
    assert b"Admin Login" in guest_home.data
    assert b"Sign Up" in guest_home.data
    assert b'name="password"' not in guest_home.data
    admin_login_page = client.get("/login")
    assert b"Admin accounts use this sign-in too" in admin_login_page.data

    login_as(client, passenger_email)
    passenger_home = client.get("/")
    assert b"Find Your Ride" in passenger_home.data
    assert b"Offer a Ride" not in passenger_home.data
    assert b"My Rides &amp; Bookings" in passenger_home.data
    assert b"Find Rides" in passenger_home.data
    denied = client.get("/rides/create", follow_redirects=True)
    assert b"cannot access driver features" in denied.data.lower()

    login_as(client, driver_email)
    driver_home = client.get("/")
    assert b"Offer a Ride" in driver_home.data
    assert b"Find Your Ride" in driver_home.data
    assert b"My Rides" in driver_home.data
    assert b"Find Rides" in driver_home.data
    assert b'href="/rides/create"' in driver_home.data
    searchable = client.get("/rides/search")
    assert searchable.status_code == 200
    assert b"Find Available Rides" in searchable.data


def test_only_admin_accounts_can_open_admin_routes(client, app):
    with app.app_context():
        create_user("only-passenger@example.com", role="passenger")
        create_user("only-driver@example.com", role="driver")

    for email in ("only-passenger@example.com", "only-driver@example.com"):
        login_as(client, email)
        denied_dashboard = client.get("/admin/", follow_redirects=True)
        assert denied_dashboard.status_code == 200
        assert b"Access Denied" in denied_dashboard.data
        denied_users = client.get("/admin/users", follow_redirects=True)
        assert denied_users.status_code == 200
        assert b"Access Denied" in denied_users.data


def test_admin_verifies_driver_before_ride_creation(client, app):
    with app.app_context():
        create_admin()
        driver = create_user(
            "verification-driver@example.com", "Verified Later", role="both"
        )
        other_driver = create_user(
            "verification-other-driver@example.com", "Another Driver", role="driver"
        )
        other_ride = create_ride(other_driver)
        other_ride_id = other_ride.id
        driver.driver_verified = False
        driver.driver_verification_requested = False
        driver_id = driver.id
        db.session.commit()

    login_as(client, "verification-driver@example.com")
    unverified_creation = client.post(
        "/rides/create",
        data={"source_name": "Unauthorized", "destination_name": "No Ride"},
    )
    assert unverified_creation.status_code == 302
    with app.app_context():
        assert Ride.query.filter_by(driver_id=driver_id).count() == 0

    login_as(client, "verification-driver@example.com")
    request_result = client.post(
        "/profile",
        data={
            "full_name": "Verified Later",
            "phone_number": "999-888-7777",
            "vehicle_make_model": "Honda Civic",
            "vehicle_plate": "ABC-123",
            "action": "request_driver_verification",
        },
        follow_redirects=True,
    )
    assert request_result.status_code == 200
    with app.app_context():
        driver = db.session.get(User, driver_id)
        assert driver.driver_verification_requested is True
        assert driver.driver_verified is False

    login_as(client, "admin@example.com")
    approval = client.post(
        f"/admin/users/{driver_id}/driver-verification",
        data={"operation": "verify"},
        follow_redirects=True,
    )
    assert approval.status_code == 200
    with app.app_context():
        driver = db.session.get(User, driver_id)
        assert driver.driver_verified is True
        assert driver.driver_verification_requested is False
        assert driver.driver_verified_at is not None
        assert AdminAction.query.filter_by(
            entity_type="user", entity_id=driver_id
        ).count() == 1

    login_as(client, "verification-driver@example.com")
    created = client.post(
        "/rides/create",
        data={
            "source_name": "Central Station",
            "source_lat": "12.9756",
            "source_lng": "77.6066",
            "destination_name": "Airport Terminal",
            "destination_lat": "13.1986",
            "destination_lng": "77.7066",
            "travel_date": "2099-01-01",
            "departure_time": "08:30",
            "total_seats": "2",
            "price_per_seat": "12.50",
            "distance_km": "35.4",
            "duration_minutes": "45",
        },
    )
    assert created.status_code == 302
    with app.app_context():
        own_rides = Ride.query.filter_by(driver_id=driver_id).all()
        assert len(own_rides) == 1
        assert db.session.get(User, driver_id).email == "verification-driver@example.com"

    login_as(client, "verification-driver@example.com")
    booked = client.post(
        f"/rides/{other_ride_id}/book",
        data={"seats_booked": "1", "payment_method": "cash"},
    )
    assert booked.status_code == 302
    with app.app_context():
        booking = Booking.query.one()
        assert booking.passenger_id == driver_id
        assert booking.payment_method == "cash"

    passenger_history = client.get("/my-rides")
    assert b"Bengaluru MG Road" in passenger_history.data
    assert b"Central Station" in passenger_history.data

    driver_history = client.get("/my-rides")
    assert b"Central Station" in driver_history.data
    assert b"Bengaluru MG Road" in driver_history.data


def test_admin_dashboard_uses_database_data_and_management_actions(client, app):
    with app.app_context():
        create_admin()
        passenger = create_user(
            "managed-passenger@example.com", "Managed Passenger", role="passenger"
        )
        passenger_id = passenger.id
        driver = create_user("managed-driver@example.com", "Managed Driver", role="driver")
        ride = create_ride(driver, total_seats=2)
        ride_id = ride.id

    login_as(client, "admin@example.com")
    dashboard = client.get("/admin/")
    assert dashboard.status_code == 200
    assert b"Platform Dashboard" in dashboard.data
    assert b"Dashboard" in dashboard.data
    assert b"Users" in dashboard.data
    assert b"Daily rides and bookings" in dashboard.data
    for path in (
        "/admin/reports",
        "/admin/drivers",
        "/admin/passengers",
        "/admin/rides",
        "/admin/bookings",
        "/admin/payments",
        "/admin/settings",
    ):
        response = client.get(path)
        assert response.status_code in (200, 302), path
    assert client.get(f"/admin/bookings?ride_id={ride_id}").status_code == 200

    users = client.get("/admin/users?role=passenger")
    assert b"Managed Passenger" in users.data
    assert b"password_hash" not in users.data
    profile = client.get(f"/admin/users/{passenger_id}")
    assert b"Credentials and password data are never displayed" in profile.data
    assert b"password_hash" not in profile.data

    response = client.post(
        f"/admin/users/{passenger_id}/account",
        data={"operation": "block"},
    )
    assert response.status_code == 302
    with app.app_context():
        passenger = db.session.get(User, passenger_id)
        assert passenger.is_blocked is True
        assert AdminAction.query.filter_by(
            action="block", entity_type="user", entity_id=passenger_id
        ).count() == 1
        assert db.session.get(Ride, ride_id) is not None


def test_admin_ride_removal_updates_bookings_payments_and_notifies_passengers(
    client, app
):
    with app.app_context():
        create_admin()
        driver = create_user(
            "remove-ride-driver@example.com", "Driver", role="driver"
        )
        passenger = create_user(
            "remove-ride-passenger@example.com", "Passenger", role="passenger"
        )
        passenger_id = passenger.id
        ride = create_ride(driver, total_seats=2)
        ride_id = ride.id

    login_as(client, "remove-ride-passenger@example.com")
    client.post(
        f"/rides/{ride_id}/book",
        data={"seats_booked": 1, "payment_method": "upi"},
    )
    with app.app_context():
        booking = Booking.query.filter_by(ride_id=ride_id).one()
        booking_id = booking.id
        assert booking.payment.payment_status == "pending"
        payment_id = booking.payment.id

    login_as(client, "admin@example.com")
    response = client.post(f"/admin/rides/{ride_id}/remove")
    assert response.status_code == 302
    with app.app_context():
        assert db.session.get(Ride, ride_id).status == "cancelled"
        assert db.session.get(Booking, booking_id).status == "cancelled"
        assert db.session.get(Payment, payment_id).payment_status == "cancelled"
        notice = Notification.query.filter_by(
            user_id=passenger_id, notification_type="ride_cancelled"
        ).one()
        assert "removed by platform administrators" in notice.message
        removal = AdminRideRemoval.query.one()
        assert removal.booking_id == booking_id
        assert removal.alternative_status == "none_available"
        assert notice.action_url == f"/admin-alternatives/{removal.id}"
        analytics = _dashboard_context()
        assert analytics["periods"]["today_cancellations"] == 1


def test_admin_removed_ride_offers_passenger_confirmed_alternatives(client, app):
    with app.app_context():
        create_admin()
        original_driver = create_user(
            "admin-alt-original-driver@example.com", "Original Driver", role="driver"
        )
        alternate_driver = create_user(
            "admin-alt-driver@example.com", "Alternative Driver", role="driver"
        )
        passenger = create_user(
            "admin-alt-passenger@example.com", "Alternative Passenger", role="passenger"
        )
        create_user(
            "admin-alt-outsider@example.com", "Unrelated Passenger", role="passenger"
        )
        passenger_id = passenger.id
        original_ride = create_ride(original_driver, total_seats=2)
        original_ride_id = original_ride.id
        alternate_ride = create_ride(alternate_driver, total_seats=2)
        alternate_ride_id = alternate_ride.id

    login_as(client, "admin-alt-passenger@example.com")
    client.post(
        f"/rides/{original_ride_id}/book",
        data={"seats_booked": 1, "payment_method": "cash"},
    )
    with app.app_context():
        booking = Booking.query.filter_by(
            ride_id=original_ride_id, passenger_id=passenger_id
        ).one()
        booking_id = booking.id

    login_as(client, "admin@example.com")
    client.post(f"/admin/rides/{original_ride_id}/remove")
    with app.app_context():
        removal = AdminRideRemoval.query.filter_by(booking_id=booking_id).one()
        removal_id = removal.id
        assert removal.alternative_status == "pending_selection"

    login_as(client, "admin-alt-passenger@example.com")
    options = client.get(f"/admin-alternatives/{removal_id}")
    assert options.status_code == 200
    assert b"Alternative Driver" in options.data
    assert f"/admin-alternatives/{removal_id}/confirm".encode() in options.data

    login_as(client, "admin-alt-outsider@example.com")
    assert client.get(f"/admin-alternatives/{removal_id}").status_code == 403
    assert client.post(
        f"/admin-alternatives/{removal_id}/confirm",
        data={"target_ride_id": alternate_ride_id, "payment_method": "cash"},
    ).status_code == 403

    login_as(client, "admin-alt-passenger@example.com")
    confirmation = client.post(
        f"/admin-alternatives/{removal_id}/confirm",
        data={"target_ride_id": alternate_ride_id, "payment_method": "cash"},
    )
    assert confirmation.status_code == 302
    with app.app_context():
        removal = db.session.get(AdminRideRemoval, removal_id)
        replacement = Booking.query.filter_by(
            ride_id=alternate_ride_id, passenger_id=passenger_id
        ).one()
        alternate_ride = db.session.get(Ride, alternate_ride_id)
        assert removal.alternative_status == "confirmed"
        assert removal.replacement_booking_id == replacement.id
        assert replacement.status == "confirmed"
        assert alternate_ride.available_seats == 1


def test_admin_reviews_reports_and_exports_payment_records(client, app):
    with app.app_context():
        create_admin()
        driver = create_user("review-driver@example.com", "Driver", role="driver")
        passenger = create_user(
            "review-passenger@example.com", "Passenger", role="passenger"
        )
        ride = create_ride(driver, total_seats=2)
        from app.services.booking_service import create_booking

        booking = create_booking(
            ride.id, passenger, 1, payment_method="cash"
        )
        message = Message(
            booking_id=booking.id,
            ride_id=ride.id,
            sender_id=driver.id,
            recipient_id=passenger.id,
            content="Reported message content",
            is_reported=True,
            report_reason="Inappropriate content",
            reported_by_id=passenger.id,
        )
        db.session.add(message)
        db.session.commit()
        message_id = message.id
        payment_id = booking.payment.id

    login_as(client, "admin@example.com")
    complaints = client.get("/admin/complaints")
    assert b"Reported message content" in complaints.data
    assert b"Booking #" in complaints.data
    response = client.post(
        f"/admin/complaints/{message_id}/review",
        data={"status": "resolved", "action_taken": "Reviewed and resolved."},
    )
    assert response.status_code == 302
    with app.app_context():
        review = AdminReview.query.filter_by(message_id=message_id).one()
        assert review.status == "resolved"
        assert AdminAction.query.filter_by(action="review_report").count() == 1

    payments = client.get("/admin/payments")
    assert f"#{payment_id}".encode() in payments.data
    assert b"CASH" in payments.data
    csv_report = client.get("/admin/payments/export.csv")
    assert csv_report.status_code == 200
    assert b"Payment ID,Booking ID,Passenger,Method,Amount,Status,Date" in csv_report.data
    assert b"gateway_order_id" not in csv_report.data


def test_booking_participant_can_submit_support_complaint_for_admin_review(client, app):
    with app.app_context():
        create_admin()
        driver = create_user(
            "complaint-driver@example.com", "Complaint Driver", role="driver"
        )
        driver_id = driver.id
        passenger = create_user(
            "complaint-passenger@example.com", "Complaint Passenger", role="passenger"
        )
        passenger_id = passenger.id
        outsider = create_user(
            "complaint-outsider@example.com", "Unrelated User", role="passenger"
        )
        ride = create_ride(driver, total_seats=2)
        booking = create_booking(ride.id, passenger, 1, payment_method="cash")
        booking_id = booking.id

    login_as(client, "complaint-outsider@example.com")
    denied = client.post(
        f"/bookings/{booking_id}/report-issue",
        data={"category": "user_conduct", "description": "Unrelated report"},
    )
    assert denied.status_code == 403

    login_as(client, "complaint-passenger@example.com")
    chat = client.get(f"/chat/{booking_id}")
    assert b"Report an issue" in chat.data
    response = client.post(
        f"/bookings/{booking_id}/report-issue",
        data={
            "category": "user_conduct",
            "description": "The pickup location changed without notice.",
        },
        follow_redirects=True,
    )
    assert response.status_code == 200
    assert b"Your report has been sent" in response.data

    with app.app_context():
        complaint = SupportComplaint.query.one()
        complaint_id = complaint.id
        assert complaint.reporter_id == passenger_id
        assert complaint.reported_user_id == driver_id
        assert complaint.booking_id == booking_id
        assert complaint.status == "open"

    login_as(client, "admin@example.com")
    reports = client.get("/admin/complaints")
    assert b"Booking and participant complaints" in reports.data
    assert b"Complaint Passenger" in reports.data
    assert b"Complaint Driver" in reports.data
    reviewed = client.post(
        f"/admin/complaints/support/{complaint_id}/review",
        data={"status": "resolved", "action_taken": "Reviewed with both participants."},
    )
    assert reviewed.status_code == 302
    with app.app_context():
        complaint = db.session.get(SupportComplaint, complaint_id)
        assert complaint.status == "resolved"
        assert complaint.action_taken == "Reviewed with both participants."
        assert complaint.admin_id is not None
        assert AdminAction.query.filter_by(
            action="review_support_complaint",
            entity_type="support_complaint",
            entity_id=complaint_id,
        ).count() == 1


def test_admin_environmental_totals_count_passenger_impact_once(app):
    with app.app_context():
        driver = create_user("impact-driver@example.com", "Impact Driver", role="driver")
        passenger = create_user(
            "impact-passenger@example.com", "Impact Passenger", role="passenger"
        )
        ride = create_ride(driver, total_seats=2)
        booking = create_booking(ride.id, passenger, 1, payment_method="cash")
        ride.status = "completed"
        booking.status = "completed"
        db.session.flush()
        record_environmental_impact_for_ride(ride)
        db.session.commit()

        passenger_stat = EnvironmentalStat.query.filter_by(
            user_id=passenger.id, ride_id=ride.id
        ).one()
        all_stats = EnvironmentalStat.query.filter_by(ride_id=ride.id).all()
        assert len(all_stats) == 2

        environmental = _dashboard_context()["environmental"]
        assert environmental["fuel_saved"] == passenger_stat.estimated_fuel_saved_l
        assert environmental["co2_reduced"] == passenger_stat.estimated_co2_reduced_kg


def test_create_admin_cli_does_not_allow_public_registration(client, app):
    runner = app.test_cli_runner()
    result = runner.invoke(
        args=["create-admin"],
        input="cli-admin@example.com\nCLI Administrator\n"
        "StrongPassword123!\nStrongPassword123!\n",
    )
    assert result.exit_code == 0
    assert "Administrator account created" in result.output

    with app.app_context():
        administrator = User.query.filter_by(email="cli-admin@example.com").one()
        assert administrator.is_admin_account is True
        assert administrator.check_password("StrongPassword123!")

    second_admin = runner.invoke(args=["create-admin"])
    assert second_admin.exit_code != 0
    assert "An Admin account already exists" in second_admin.output
    with app.app_context():
        assert User.query.filter_by(is_admin_account=True).count() == 1

    registration = client.post(
        "/register",
        data={
            "full_name": "Public Admin",
            "email": "public-admin@example.com",
            "password": "StrongPassword123!",
            "confirm_password": "StrongPassword123!",
            "role": "admin",
            "phone_number": "9998887777",
        },
    )
    assert registration.status_code == 302
    with app.app_context():
        public_user = User.query.filter_by(email="public-admin@example.com").one()
        assert public_user.is_admin_account is False
        assert public_user.role == "passenger"


def test_admin_login_rejects_driver_and_passenger_with_modal(client, app):
    with app.app_context():
        create_user("admin-page-driver@example.com", role="driver")
        create_user("admin-page-passenger@example.com", role="passenger")

    for email in ("admin-page-driver@example.com", "admin-page-passenger@example.com"):
        denied = client.post(
            "/admin-login",
            data={"email": email, "password": "secret123"},
        )
        assert denied.status_code == 403
        assert b"Access Denied" in denied.data
        assert b"You are not authorized to access the Admin Dashboard" in denied.data
