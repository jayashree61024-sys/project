from getpass import getpass

from flask import Flask

from app import create_app
from app.extensions import db
from app.models import User


DEMO_ADMIN_EMAIL = "admin@gmail.com"
DEMO_ADMIN_PASSWORD = "Admin@123456"


def create_demo_admin(password: str, app: Flask | None = None) -> bool:
    if (
        len(password) < 8
        or len(password) > 128
        or not any(character.islower() for character in password)
        or not any(character.isupper() for character in password)
        or not any(character.isdigit() for character in password)
        or not any(not character.isalnum() for character in password)
    ):
        raise ValueError(
            "Password must be 8–128 characters and include lowercase, uppercase, "
            "a number, and a symbol."
        )

    app = app or create_app()
    with app.app_context():
        existing_user = User.query.filter_by(email=DEMO_ADMIN_EMAIL).first()
        if existing_user is not None:
            existing_user.role = "admin"
            existing_user.is_admin_account = True
            db.session.commit()
            return False

        administrator = User(
            full_name="RideLink Administrator",
            email=DEMO_ADMIN_EMAIL,
            role="admin",
            is_admin_account=True,
        )
        administrator.set_password(password)
        db.session.add(administrator)
        db.session.commit()
        return True


def main() -> None:
    password = getpass(
        "Admin password (press Enter to use the RideLink demo default): "
    )
    if not password:
        password = DEMO_ADMIN_PASSWORD
    else:
        confirmation = getpass("Confirm admin password: ")
        if password != confirmation:
            raise SystemExit("Passwords do not match.")

    try:
        created = create_demo_admin(password)
    except (RuntimeError, ValueError) as error:
        raise SystemExit(str(error)) from error

    if created:
        print(f"Admin account created for {DEMO_ADMIN_EMAIL}.")
    else:
        print(
            f"Admin account {DEMO_ADMIN_EMAIL} already exists; admin access was "
            "ensured and the password was unchanged."
        )


if __name__ == "__main__":
    main()
