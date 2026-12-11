# RideLink

RideLink is a Flask and SQLite carpooling application with role-based authentication,
ride booking, payments, messaging, GPS tracking, environmental impact, and an
administrator dashboard.

## Demo Credentials

| Role | Email | Password |
|---|---|---|
| Administrator | `admin@gmail.com` | `Admin@123456` |
| Driver | `demo.driver1@ridelink.test` | `RideLinkDemo@123` |
| Passenger | `demo.passenger1@ridelink.test` | `RideLinkDemo@123` |

Additional compact demo accounts:

| Role | Name | Email |
|---|---|---|
| Approved Driver | Arjun Menon | `demo.driver2@ridelink.test` |
| Pending Driver | Karthik Shetty | `demo.driver4@ridelink.test` |
| Passenger | Rohan Kumar | `demo.passenger2@ridelink.test` |

## Setup and Run

1. Create and activate a Python virtual environment.
2. Install dependencies:
   ```powershell
   pip install -r requirements.txt
   ```
3. Configure the required environment values in `.env`, including `SECRET_KEY`.
4. Initialize the database and seed repeatable demo records:
   ```powershell
   python seed_data.py
   ```
5. Start the application:
   ```powershell
   python run.py
   ```
6. Open `http://127.0.0.1:5000`.

The seed script is safe to run multiple times. It restores the fixed demo credentials
and does not duplicate the seeded users, rides, bookings, payments, or demo relationships.
