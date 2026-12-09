import pytest

from app.extensions import db
from app.models import User
from create_demo_admin import (
    DEMO_ADMIN_EMAIL,
    DEMO_ADMIN_PASSWORD,
    create_demo_admin,
)
from tests.conftest import create_user


def test_demo_admin_is_hashed_idempotent_and_can_log_in(client, app):
    assert create_demo_admin("Admin@123", app) is True

    with app.app_context():
        administrator = User.query.filter_by(email=DEMO_ADMIN_EMAIL).one()
        password_hash = administrator.password_hash
        assert administrator.is_admin_account is True
        assert administrator.role == "admin"
        assert administrator.password_hash != "Admin@123"
        assert administrator.check_password("Admin@123")

    assert create_demo_admin("DifferentDemo@456", app) is False
    with app.app_context():
        administrator = User.query.filter_by(email=DEMO_ADMIN_EMAIL).one()
        assert administrator.password_hash == password_hash

    response = client.post(
        "/login",
        data={"email": DEMO_ADMIN_EMAIL, "password": "Admin@123"},
    )
    assert response.status_code == 302
    assert response.location.endswith("/admin/")
    assert client.get(response.location).status_code == 200
    client.post("/logout")
    response = client.post(
        "/login",
        data={"email": DEMO_ADMIN_EMAIL, "password": "Admin@123"},
    )
    assert response.status_code == 302
    assert response.location.endswith("/admin/")


def test_demo_admin_initializer_promotes_existing_user_without_changing_password(app):
    with app.app_context():
        existing_user = create_user(DEMO_ADMIN_EMAIL, "Existing Account")
        original_hash = existing_user.password_hash

    assert create_demo_admin(DEMO_ADMIN_PASSWORD, app) is False

    with app.app_context():
        existing_user = User.query.filter_by(email=DEMO_ADMIN_EMAIL).one()
        assert existing_user.is_admin_account is True
        assert existing_user.role == "admin"
        assert existing_user.password_hash == original_hash


def test_demo_admin_initializer_validates_password(app):
    with pytest.raises(ValueError, match="Password must be"):
        create_demo_admin("short", app)
    with app.app_context():
        assert User.query.filter_by(email=DEMO_ADMIN_EMAIL).count() == 0


def test_login_failures_and_admin_role_mismatch_show_modal(client, app):
    with app.app_context():
        mismatched_user = User(
            full_name="Misconfigured Admin",
            email=DEMO_ADMIN_EMAIL,
            role="driver",
            is_admin_account=True,
        )
        mismatched_user.set_password(DEMO_ADMIN_PASSWORD)
        db.session.add(mismatched_user)
        db.session.commit()

    failed_login = client.post(
        "/login",
        data={"email": DEMO_ADMIN_EMAIL, "password": "IncorrectPassword!123"},
    )
    assert failed_login.status_code == 401
    assert b"loginErrorModal" in failed_login.data

    role_error = client.post(
        "/login",
        data={"email": DEMO_ADMIN_EMAIL, "password": DEMO_ADMIN_PASSWORD},
    )
    assert role_error.status_code == 403
    assert b"Account role problem" in role_error.data
    assert b"loginErrorModal" in role_error.data
    assert client.get("/admin/").status_code == 302
