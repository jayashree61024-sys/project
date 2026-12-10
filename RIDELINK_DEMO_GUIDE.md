# RideLink — Complete College Project Demonstration Guide

This guide covers startup, test credentials, step-by-step live workflows for **Admin**, **Driver**, and **Passenger**, expected results, and troubleshooting for your college mentor demonstration.

---

## A. Application Startup

Run all commands from the project root directory (`C:\Users\Jayashree .L\OneDrive\Desktop\project`).

### 1. Activate the Virtual Environment
- **PowerShell:**
  ```powershell
  .\env\Scripts\Activate.ps1
  ```
- **Command Prompt (`cmd`):**
  ```bat
  env\Scripts\activate.bat
  ```

### 2. Install Dependencies (if needed)
```powershell
pip install -r requirements.txt
```

### 3. Initialize Database & Seed Demo Data
`seed_data.py` initializes SQLite tables/migrations automatically via `create_app()` and safely inserts reusable Bengaluru demo data without deleting existing records:
```powershell
python seed_data.py
```
> **Note:** Always run `python seed_data.py` right before your demonstration so scheduled demo rides are refreshed to tomorrow's date (`date.today() + 1 day`), matching the default travel date on the ride search page.

### 4. Start the Flask Application
```powershell
python run.py
```

### 5. Open in Browser
- Local URL: **http://127.0.0.1:5000**
- Make sure `.env` includes `SESSION_COOKIE_SECURE=false` for local HTTP (`http://127.0.0.1:5000`) so login sessions persist across browsers. Set `SESSION_COOKIE_SECURE=true` only behind HTTPS in production.

---

## B. Test Account Credentials

| Role | Name | Email | Password | Verification / Notes |
|---|---|---|---|---|
| **Admin** | RideLink Demo Administrator | `admin@gmail.com` | `Admin@123456` | Full platform admin access |
| **Driver (Approved)** | Devika Rao | `demo.driver1@ridelink.test` | `RideLinkDemo@123` | Hyundai i20 (`KA03MN4101`) — Approved |
| **Driver (Approved)** | Arjun Menon | `demo.driver2@ridelink.test` | `RideLinkDemo@123` | Maruti Baleno (`KA05PQ6202`) — Approved |
| **Driver (Approved)** | Nisha Iyer | `demo.driver3@ridelink.test` | `RideLinkDemo@123` | Honda City (`KA01RS7303`) — Approved |
| **Driver (Pending)** | Karthik Shetty | `demo.driver4@ridelink.test` | `RideLinkDemo@123` | Tata Nexon (`KA51TU8404`) — Pending approval |
| **Driver (Rejected)** | Meera Nair | `demo.driver5@ridelink.test` | `RideLinkDemo@123` | Toyota Glanza (`KA03VW9505`) — Rejected (can resubmit) |
| **Passenger** | Ananya Rao | `demo.passenger1@ridelink.test` | `RideLinkDemo@123` | Confirmed & completed bookings |
| **Passenger** | Rohan Kumar | `demo.passenger2@ridelink.test` | `RideLinkDemo@123` | Active ride tracking & chat history |
| **Passenger** | Priya Hegde | `demo.passenger3@ridelink.test` | `RideLinkDemo@123` | Cancelled booking with alternative rides |
| **Passenger** | Vivek Nair | `demo.passenger4@ridelink.test` | `RideLinkDemo@123` | Confirmed & failed UPI payment sample |
| **Passenger** | Sana Khan | `demo.passenger5@ridelink.test` | `RideLinkDemo@123` | Clean account for live search/book/cancel demo |

---

## C. Step-by-Step Demonstration

### Demo 1: Admin Login, Dashboard, Management & Driver Verification
1. **Log in as Admin:**
   - Open `http://127.0.0.1:5000/login` (or click **Admin Login** in the navbar).
   - Enter `admin@gmail.com` and `Admin@123456`, then click **Sign in**.
   - **Result:** Redirects directly to `/admin/` (**Platform Dashboard**).
2. **Demonstrate Failed Login Popup:**
   - Log out, enter `admin@gmail.com` with an incorrect password, click **Sign in**.
   - **Result:** A Bootstrap modal popup (**Sign-in failed**) appears.
   - Sign back in with `Admin@123456`.
3. **Platform Dashboard & Analytics:**
   - Show live SQLite statistics (Registered users, Passengers, Drivers, Rides offered, Active rides, Completed rides, Bookings, Cancelled rides, Payment transactions) and Chart.js visualizations.
   - Click **Reports & Analytics** in the Admin sidebar (`/admin/reports`).
4. **User Management & Block/Unblock:**
   - Click **Users** (`/admin/users`), **Drivers** (`/admin/drivers`), and **Passengers** (`/admin/passengers`).
   - Search by name/email (e.g., `Sana`) and open **View profile**.
   - Demonstrate **Block account** / **Unblock account** (and remember to unblock afterwards).
5. **Driver Verification Approval / Rejection:**
   - Open **Drivers** (`/admin/drivers`) -> click **View profile** on **Karthik Shetty** (`demo.driver4@ridelink.test`, badge: **Pending**).
   - You can demonstrate **Approve driver verification** or **Reject verification request** (with an optional reason).
   - Open **Meera Nair** (`demo.driver5@ridelink.test`, badge: **Rejected**) to show rejected status and reason.
6. **Rides, Bookings, Payments & Complaints:**
   - Open **Rides** (`/admin/rides`), filter by status (`scheduled`, `active`, `completed`, `cancelled`).
   - Open **Bookings** (`/admin/bookings`) to view bookings and cancellation history.
   - Open **Payments** (`/admin/payments`) and click **Export payment report** to download `ridelink-payments.csv`.
   - Click **Logout** in the top-right user menu.

---

### Demo 2: Driver Verification Lifecycle & Ride Publishing
1. **Pending Driver:**
   - Log in as `demo.driver4@ridelink.test` / `RideLinkDemo@123`.
   - **Result:** Driver Dashboard shows an info banner: *"Verification pending: Your driver verification request has been submitted and is awaiting administrator approval."* Attempting `/rides/create` redirects to profile with a warning.
2. **Rejected Driver & Resubmission:**
   - Log in as `demo.driver5@ridelink.test` / `RideLinkDemo@123`.
   - **Result:** Driver Dashboard shows a red rejection banner with the reason and a **Correct & Resubmit** button.
   - Click **Correct & Resubmit** -> opens `/profile#vehicle-details`, update vehicle details if desired, and click **Resubmit Driver Verification** -> status changes to Pending.
3. **Approved Driver & Offer a Ride:**
   - Log in as `demo.driver1@ridelink.test` / `RideLinkDemo@123`.
   - **Result:** Driver Dashboard shows a green success banner (**Driver verification approved!**), **Offer a ride**, **Travel as Passenger**, and **My Bookings** buttons. There is **no** "Switch to Passenger Mode" option anywhere.
   - Click **Offer a ride** (`/rides/create`).
   - On the interactive map (centered on Bengaluru `[12.9716, 77.5946]`):
     - Type or click **Pickup Location** (e.g., `Koramangala`) and **Drop-off Location** (e.g., `Whitefield`), or click **Select Pickup on Map** / **Select Drop-off on Map** and click on the map.
     - Coordinates, distance (km), duration (min), and route polyline populate automatically.
     - Select tomorrow's date, departure time (e.g., `14:00`), `3` seats, price `150.00`, and click **Publish Ride**.
   - **Result:** Redirects to Ride Details (`/rides/<id>`) with `"Ride published successfully!"`.
4. **Driver Ride Controls (Start, Live Tracking, Complete):**
   - On a scheduled ride's detail page (or Dashboard), show **Edit Ride**, **Start Ride**, **Live Driver Tracking**, **Complete Ride**, and **Cancel Ride**.
   - Clicking **Start Ride** marks the ride `active` and opens Live Tracking (`/tracking/<id>`).
   - Clicking **Complete Ride** / **End ride** marks the ride `completed`, stops live tracking, updates confirmed bookings to `completed`, and records Environmental Impact entries.

---

### Demo 3: Travel as Passenger (Same Driver Account, Role Unchanged)
1. Logged in as `demo.driver2@ridelink.test` (or `demo.driver1@ridelink.test`), open **Driver dashboard** (`/dashboard`).
2. Click **Travel as Passenger** (`/rides/search`).
3. Leave the default date (tomorrow), enter:
   - Pickup Location: `MG Road`
   - Destination: `Majestic`
   - Seats: `1`
4. Click **Find Rides** -> matching ride appears (`Nisha Iyer`, `Honda City (KA01RS7303)`).
5. Click **Book Ride** -> select `1` seat, choose **Cash**, click **Confirm Booking**.
6. **Result:** A Bootstrap **Booking Confirmed!** modal popup appears with a **View My Bookings** button.
7. Open **My Rides & Bookings** (`/my-rides`) -> the booked ride appears under **My Bookings (Passenger)** while the driver's own published rides stay under **Rides I'm Offering (Driver)**.
8. Open **My Profile** (`/profile`) -> role/capabilities and approved verification status remain completely intact.

---

### Demo 4: Passenger Ride Search, Matching, Booking, Cancellation & Alternatives
1. Log in as `demo.passenger5@ridelink.test` / `RideLinkDemo@123`.
2. **Exact & Extra-Space / Case-Insensitive Search:**
   - Click **Find a ride** (`/rides/search`).
   - Enter Pickup: `  electronic   CITY `, Destination: `koramangala`, Date: tomorrow, Seats: `1`.
   - Click **Find Rides**.
   - **Result:** Matches `Electronic City → Koramangala` (Driver: Arjun Menon, Maruti Baleno `KA05PQ6202`, ₹140.00/seat).
3. **Additional Demo Routes (all available for tomorrow's date):**
   - `KSSEM College` → `Banashankari` (or `K.S. School of Engineering and Management` → `Banashankari`)
   - `MG Road` → `Majestic`
   - `Banashankari` → `Electronic City`
   - `Koramangala` → `MG Road`
   - `Majestic` → `KSSEM College`
   - `Jayanagar` → `Electronic City`
   - `Whitefield` → `Indiranagar`
   - `Marathahalli` → `Koramangala`
   - `BTM Layout` → `Banashankari`
4. **Intermediate Stop / Route-Segment Matching:**
   - Search Pickup: `BTM Layout`, Destination: `Electronic City`, Date: tomorrow.
   - **Result:** Matches rides passing through BTM Layout on the way to Electronic City (`Banashankari → Electronic City` and `Jayanagar → Electronic City`).
5. **No Matching Rides / Other-Date Suggestions:**
   - Search `Electronic City` → `Koramangala` on **today's date**.
   - **Result:** Shows `"No rides available for your selected route and travel date"` plus clickable upcoming dates where that route is scheduled.
   - Search `Hebbal` → `Whitefield` on `date.today() + 2 days` -> does not appear because `0` seats remain.
6. **Booking, Seat Deduction & Overbooking Prevention:**
   - Open `Marathahalli → Koramangala` (`2` seats available).
   - Attempt to book `3` seats -> rejected (`Not enough available seats`).
   - Book `1` seat with **Cash** -> **Booking Confirmed!** Bootstrap modal appears; available seats decrease from `2` to `1`.
7. **Cancellation, Seat Restoration & Alternative Rides:**
   - Go to **My Rides & Bookings** (`/my-rides`) or **Passenger dashboard** (`/dashboard`).
   - Click **Cancel Booking** -> enter a reason in the modal and submit.
   - **Result:** Booking status updates to **Cancelled**, available seats return from `1` to `2`, and a link to **Review alternative rides** (`/alternatives/<cancellation_id>`) appears (also seeded on `demo.passenger3@ridelink.test` for `Rajajinagar → MG Road`).

---

### Demo 5: Payments, Messaging, Live Tracking, Environmental Impact & Profile Redirect
1. **Cash Payment Confirmation:**
   - After a passenger books with Cash, open the booking's **Payment** page as the ride's Driver (`demo.driver3@ridelink.test` or `demo.driver1@ridelink.test`) and click **Confirm Cash Received**.
   - **Result:** Payment status changes from `Pending` to `Paid` and appears in **Payment History** (`/payments`).
2. **UPI Payment Flow (Gateway Dependency Note):**
   - RideLink uses **Razorpay** (`RAZORPAY_KEY_ID` / `RAZORPAY_KEY_SECRET`) for live UPI orders. Since live gateway keys are not configured in `.env` for college demo safety, no real financial transaction is performed; the payment page clearly displays a configuration notice while **Payment History** and **Admin Payments** display seeded `paid`, `pending`, and `failed` UPI records.
3. **In-App Private Messaging:**
   - Log in as `demo.passenger2@ridelink.test` -> open **Messages** (`/messages`) -> open chat with Arjun Menon (`Electronic City → Koramangala`).
   - Phone numbers and emails remain hidden; messages can be sent and reported (`Report`).
4. **Live GPS Tracking:**
   - Log in as `demo.passenger2@ridelink.test` -> on Passenger Dashboard under **Active ride tracking**, click **Track ride** (`BTM Layout → Banashankari`, active ride with seeded GPS coordinates).
5. **Environmental Impact Dashboard:**
   - Log in as `demo.passenger1@ridelink.test` or `demo.driver3@ridelink.test` -> open **More → Eco Impact** (`/environmental-dashboard`).
   - Shows completed shared rides, shared km, estimated fuel saved (`Avoided Vehicle km / 15.0`), estimated CO₂ reduced (`Fuel Saved × 2.31`), and Chart.js charts.
6. **Profile Update Redirection:**
   - Log in as any role (Driver, Passenger, or Admin), open **My Profile** (`/profile`), edit Full Name or Phone Number, and click **Save Changes**.
   - **Result:** Redirects directly to the user's respective dashboard (`Driver Dashboard`, `Passenger Dashboard`, or `Admin Dashboard`) and displays a Bootstrap modal popup: **"Profile updated successfully!"**.

---

## D. Map & Location Service Notes (OpenStreetMap vs Google Maps)

- This project's interactive maps, autocomplete, reverse geocoding, route geometry, and live tracking are implemented using **Leaflet + OpenStreetMap + Nominatim + OSRM** (configured without a Google Maps API key, as noted in `config.py`).
- **Default center:** Bengaluru (`12.9716, 77.5946`).
- **Offline / rate-limit behavior:**
  - `/api/maps/search` includes local Bengaluru area coordinate fallbacks (`KSSEM College`, `Electronic City`, `Koramangala`, `MG Road`, `Majestic`, `Banashankari`, `Jayanagar`, `Whitefield`, `Indiranagar`, `Marathahalli`, `BTM Layout`, etc.) if Nominatim is unreachable.
  - Map tiles (`tile.openstreetmap.org`), reverse geocoding (`nominatim.openstreetmap.org`), and road routing (`router.project-osrm.org`) require active internet access; if blocked or offline, the map displays a clear warning banner instead of failing silently.

---

## E. Troubleshooting

| Problem | Cause & Resolution |
|---|---|
| **No rides found when searching** | Run `python seed_data.py` so demo ride dates refresh to tomorrow (`date.today() + 1`). Also check that the travel date in the search form matches tomorrow's date or click one of the suggested upcoming dates shown under the empty search result. |
| **Admin login fails or stays logged out** | Verify `admin@gmail.com` / `Admin@123456`. Ensure `SESSION_COOKIE_SECURE=false` is set in `.env` when running locally over `http://127.0.0.1:5000`. |
| **Driver verification warning still visible** | Refresh the dashboard (`/dashboard`). Verify in `/admin/users/<id>` that the driver's verification status is **Approved** (not Pending or Rejected). |
| **Booking fails with "Not enough available seats" or "Already have a confirmed booking"** | Check `Seats Left` on the Ride Details page, or check **My Rides & Bookings** (`/my-rides`) to see if that account already booked the same ride. Remember a driver cannot book their own ride. |
| **Map tiles or route preview not loading** | Check internet connectivity (Leaflet CDN, OpenStreetMap tiles, Nominatim, and OSRM are external services). You can still search rides by typing Bengaluru location names directly without waiting for Nominatim/OSRM. |
| **Database locked / schema issues** | Stop duplicate `python run.py` processes, run `python seed_data.py` once to ensure all SQLite columns and demo rows are up to date, then restart `python run.py`. |
