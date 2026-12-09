import pytest

from app.extensions import db
from app.models import User
from create_demo_admin import DEMO_ADMIN_EMAIL, create_demo_admin
from tests.conftest import create_user


def test_demo_admin_is_hashed_idempotent_and_can_log_in(client, app):
    assert create_demo_admin("Admin@123", app) is True

    with app.app_context():
        administrator = User.query.filter_by(email=DEMO_ADMIN_EMAIL).one()
        password_hash = administrator.password_hash
        assert administrator.is_admin_account is True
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
    dashboard = client.get(response.location)
    assert dashboard.status_code == 302
    assert dashboard.location.endswith("/admin/")
    assert client.get(dashboard.location).status_code == 200


def test_demo_admin_initializer_does_not_promote_existing_user(app):
    with app.app_context():
        existing_user = create_user(DEMO_ADMIN_EMAIL, "Existing Account")
        original_hash = existing_user.password_hash

    with pytest.raises(RuntimeError, match="already belongs to a non-admin account"):
        create_demo_admin("Admin@123", app)

    with app.app_context():
        existing_user = User.query.filter_by(email=DEMO_ADMIN_EMAIL).one()
        assert existing_user.is_admin_account is False
        assert existing_user.password_hash == original_hash


def test_demo_admin_initializer_validates_password(app):
    with pytest.raises(ValueError, match="Password must be"):
        create_demo_admin("short", app)
    with app.app_context():
        assert User.query.filter_by(email=DEMO_ADMIN_EMAIL).count() == 0
