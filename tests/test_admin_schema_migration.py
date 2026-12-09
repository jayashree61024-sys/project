import sqlite3
from pathlib import Path

from app import create_app
from app.extensions import db
from app.models import User
from config import TestConfig


def test_admin_schema_upgrade_preserves_existing_user_records(tmp_path: Path):
    database_path = tmp_path / "existing-ridelink.sqlite"
    connection = sqlite3.connect(database_path)
    connection.execute(
        """
        CREATE TABLE users (
            id INTEGER PRIMARY KEY,
            full_name VARCHAR(120) NOT NULL,
            email VARCHAR(120) NOT NULL UNIQUE,
            password_hash VARCHAR(255) NOT NULL,
            phone_number VARCHAR(20),
            role VARCHAR(20) NOT NULL DEFAULT 'both',
            vehicle_make_model VARCHAR(100),
            vehicle_plate VARCHAR(30),
            is_active_account BOOLEAN NOT NULL DEFAULT 1,
            created_at DATETIME NOT NULL,
            CONSTRAINT ck_users_role CHECK (role IN ('driver', 'passenger', 'both'))
        )
        """
    )
    connection.execute(
        """
        INSERT INTO users
            (id, full_name, email, password_hash, role, is_active_account, created_at)
        VALUES (7, 'Existing Passenger', 'existing@example.com', 'existing-hash',
                'passenger', 1, '2025-01-15 12:00:00')
        """
    )
    connection.execute(
        "CREATE TABLE user_refs (id INTEGER PRIMARY KEY, user_id INTEGER "
        "NOT NULL REFERENCES users(id))"
    )
    connection.execute("INSERT INTO user_refs (id, user_id) VALUES (1, 7)")
    connection.commit()
    connection.close()

    migration_config = type(
        "ExistingDatabaseConfig",
        (TestConfig,),
        {"SQLALCHEMY_DATABASE_URI": f"sqlite:///{database_path.as_posix()}"},
    )
    app = create_app(migration_config)
    with app.app_context():
        existing_user = db.session.get(User, 7)
        assert existing_user is not None
        assert existing_user.full_name == "Existing Passenger"
        assert existing_user.email == "existing@example.com"
        assert existing_user.role == "passenger"
        assert existing_user.is_admin_account is False
        assert existing_user.is_blocked is False
        assert existing_user.driver_verified is False
        assert existing_user.driver_verification_requested is False
        assert existing_user.driver_verified_at is None
        administrator = User(
            full_name="Migrated Administrator",
            email="admin@example.com",
            password_hash="hashed",
            role="admin",
            is_admin_account=True,
        )
        db.session.add(administrator)
        db.session.commit()
        db.session.remove()
        db.engine.dispose()

    connection = sqlite3.connect(database_path)
    user_schema = connection.execute(
        "SELECT sql FROM sqlite_master WHERE type='table' AND name='users'"
    ).fetchone()[0]
    assert "'admin'" in user_schema
    assert connection.execute(
        "SELECT users.email FROM user_refs JOIN users ON users.id = user_refs.user_id"
    ).fetchone()[0] == "existing@example.com"
    assert connection.execute("PRAGMA foreign_key_check").fetchall() == []
    connection.close()
