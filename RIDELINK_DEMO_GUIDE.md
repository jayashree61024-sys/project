# RideLink — Compact College Demonstration Guide

## Start the Application

From the project root:

```powershell
python -m pip install -r requirements.txt
python seed_data.py
python run.py
```

Open `http://127.0.0.1:5000`.

## Demo Accounts

| Role | Name | Email | Password |
|---|---|---|---|
| Administrator | RideLink Demo Administrator | `admin@gmail.com` | `Admin@123456` |
| Approved Driver | Devika Rao | `demo.driver1@ridelink.test` | `RideLinkDemo@123` |
| Approved Driver | Arjun Menon | `demo.driver2@ridelink.test` | `RideLinkDemo@123` |
| Pending Driver | Karthik Shetty | `demo.driver4@ridelink.test` | `RideLinkDemo@123` |
| Passenger | Ananya Rao | `demo.passenger1@ridelink.test` | `RideLinkDemo@123` |
| Passenger | Rohan Kumar | `demo.passenger2@ridelink.test` | `RideLinkDemo@123` |

## Available Sample Records

- 1 administrator account
- 2 approved drivers
- 1 pending driver
- 2 passenger accounts
- 5 rides:
  - Electronic City to Koramangala — scheduled
  - Majestic to KSSEM College — completed
  - BTM Layout to Banashankari — active
  - Rajajinagar to MG Road — cancelled
  - Majestic to MG Road — scheduled alternative
- 5 bookings: confirmed, completed, active, pending-payment, and cancelled samples
- 5 payment records
- 2 private messages
- 1 active ride GPS location
- 1 cancellation record
- Environmental impact records for the completed ride

## Demonstration Steps

### 1. Admin Login and Verification

1. Sign in with `admin@gmail.com`.
2. Open **Users** or **Drivers**.
3. Show the two approved drivers and Karthik Shetty with pending verification.
4. Open Karthik's profile and approve or reject the verification request.
5. Return to the Platform Dashboard and show the database-based statistics.

### 2. Restricted Admin Login

1. Log out.
2. Open **Admin Login**.
3. Enter a seeded driver or passenger account.
4. Confirm the access-denied popup states:
   `Access Denied! You are not authorized to access the Admin Dashboard.`

### 3. Approved Driver

1. Sign in as `demo.driver1@ridelink.test`.
2. Show the `Driver` role in the profile and navigation.
3. Open the active BTM Layout to Banashankari ride.
4. Demonstrate ride details and live tracking.

### 4. Pending Driver

1. Sign in as `demo.driver4@ridelink.test`.
2. Show that the dashboard indicates verification is pending.
3. Confirm ride publishing remains unavailable until admin approval.

### 5. Travel as Passenger

1. Sign in as `demo.driver2@ridelink.test`.
2. Open **Travel as Passenger**.
3. Search for `Electronic City` to `Koramangala`.
4. Book an available seat with Cash or UPI.
5. Open **My Passenger Bookings**.
6. Confirm the account remains `Driver` and return to the Driver Dashboard.

### 6. Passenger Search and Booking

1. Sign in as `demo.passenger1@ridelink.test`.
2. Search for `Electronic City` to `Koramangala`.
3. Show the scheduled ride, booking information, messages, and payment history.
4. Open the passenger dashboard and profile to show the `Passenger` role.

### 7. Cancellation and Tracking

1. Sign in as `demo.passenger2@ridelink.test`.
2. Open the Rajajinagar to MG Road cancelled booking and cancellation record.
3. Open the active BTM Layout to Banashankari ride.
4. Show the seeded live GPS location and private messaging where available.

## Database Safety

The pre-cleanup database backup is named:

`carpool-pre-demo-cleanup-20261211-204325.db`

Running `python seed_data.py` safely resets the compact demonstration records without duplicating rides, bookings, users, payments, messages, or tracking records. Existing Gmail-registered project accounts are preserved.
