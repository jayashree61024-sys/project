# Web-Based Carpooling Platform — Project Implementation Plan

## 1. Executive Summary & Project Scope

This document defines the complete architecture, database schema, backend routes, frontend views, security model, and testing plan for a **Web-Based Carpooling Platform**. The platform integrates core carpooling workflows (authentication, ride publishing, ride discovery, seat booking, and ride lifecycle management) with four mandatory advanced modules specified in [`instruction.txt`](./instruction.txt):

1. **Privacy-Protected In-App Communication System**
2. **Automated Cancellation and Alternative Ride Allocation**
3. **Personalized Environmental Impact Dashboard**
4. **Google Maps API Integration & Authorized Live Driver Tracking**

All features must be implemented end-to-end with real Flask backend logic, persistent SQLite storage, responsive Bootstrap 5 templates, and vanilla JavaScript—without static mockups or placeholder functions.

---

## 2. Strict Technology Stack & Constraints

### Allowed Technologies (ONLY)
| Layer | Technology | Purpose |
| :--- | :--- | :--- |
| **Backend Language** | Python 3.10+ | Core application and business logic |
| **Web Framework** | Flask | Routing, request handling, blueprints, sessions |
| **ORM & Database** | Flask-SQLAlchemy + SQLite | Relational data modeling, transactions, persistence |
| **Authentication** | Flask-Login (+ Werkzeug security) | Session management, password hashing, access control |
| **Templating** | Jinja2 + HTML5 | Server-rendered pages and reusable components |
| **Styling** | CSS3 + Bootstrap 5 (CDN or local static) | Responsive desktop & mobile UI |
| **Client Scripting** | Vanilla JavaScript (ES6+ Fetch API) | Async updates, chat polling, geolocation, UI state |
| **Maps & Location** | Google Maps JavaScript API, Places API, Directions/Routes API | Autocomplete, route rendering, distance/duration, live tracking |
| **Data Visualization** | Chart.js (CDN or local static) | Environmental impact charts |
| **Configuration** | `python-dotenv` (standard Python env loading) | Managing `SECRET_KEY`, `GOOGLE_MAPS_API_KEY`, calculation constants |

### Strictly Prohibited Technologies
- **DO NOT USE:** React, Angular, Vue.js, Next.js, Tailwind CSS, Node.js, `npm`, or any other frontend framework or JS build pipeline.
- All third-party client assets (Bootstrap 5, Bootstrap Icons, Chart.js) must be loaded directly via `<link>` / `<script>` CDN tags or vendored as static files under `static/vendor/`.

---

## 3. Proposed Repository Structure

```text
project/
├── instruction.txt
├── planning.md
├── requirements.txt
├── .env.example
├── config.py                     # App config, API keys, environmental calculation constants
├── run.py                        # Entry point
├── app/
│   ├── __init__.py               # Flask app factory, db/login_manager init, blueprint registration
│   ├── extensions.py             # SQLAlchemy, LoginManager, CSRF helpers
│   ├── models.py                 # All SQLite models (Users, Rides, Bookings + 5 new tables)
│   ├── services/
│   │   ├── __init__.py
│   │   ├── booking_service.py    # Atomic booking, seat reservation, duplicate prevention
│   │   ├── cancellation_service.py # Cancellation, seat release, notification, alternative matching
│   │   ├── environmental_service.py # Fuel/CO2 calculations & dashboard aggregations
│   │   ├── messaging_service.py  # Authorization checks, thread lookup, unread counts, reporting
│   │   ├── tracking_service.py   # Coordinate validation, live tracking state & access checks
│   │   └── maps_service.py       # Server-side helpers (Haversine fallback / validation)
│   ├── routes/
│   │   ├── __init__.py
│   │   ├── auth.py               # Register, login, logout, profile
│   │   ├── rides.py              # Create/edit/start/complete/cancel rides, search, details
│   │   ├── bookings.py           # Book ride, cancel booking, confirm alternative ride
│   │   ├── messages.py           # Inbox, private chat, send/poll messages, report message
│   │   ├── notifications.py      # View & mark notifications read, unread badge polling
│   │   ├── environmental.py      # Personalized environmental dashboard & JSON chart endpoints
│   │   └── tracking.py           # Live tracking view, driver GPS push, passenger poll, toggle sharing
│   ├── templates/
│   │   ├── base.html             # Shared Bootstrap 5 layout, navbar, notification/message badges
│   │   ├── index.html            # Landing & quick search
│   │   ├── auth/
│   │   │   ├── login.html
│   │   │   ├── register.html
│   │   │   └── profile.html
│   │   ├── rides/
│   │   │   ├── search.html       # Search with Google Places Autocomplete & map preview
│   │   │   ├── create_ride.html  # Publish ride with Places Autocomplete & route distance calculation
│   │   │   ├── ride_detail.html  # Ride details, route map, booking action, driver ride controls
│   │   │   └── my_rides.html     # Driver rides & passenger bookings management
│   │   ├── messages.html         # REQUIRED: User message inbox
│   │   ├── chat.html             # REQUIRED: Private driver-passenger chat
│   │   ├── alternative_rides.html # REQUIRED: Recommended alternative rides
│   │   ├── environmental_dashboard.html # REQUIRED: Environmental impact dashboard
│   │   └── live_tracking.html    # REQUIRED: Google Maps live tracking interface
│   └── static/
│       ├── css/
│       │   └── styles.css        # Custom theme overrides & responsive chat/map sizing
│       └── js/
│           ├── main.js           # Shared helpers, notification polling, CSRF fetch wrapper
│           ├── maps_autocomplete.js # Places Autocomplete + route/distance visualization
│           ├── chat.js           # Private chat send, timestamp formatting, polling, reporting
│           ├── environmental_charts.js # Chart.js monthly/yearly/overall charts
│           └── live_tracking.js  # Geolocation consent, driver location push, passenger map marker polling
└── tests/
    ├── conftest.py
    ├── test_auth_and_rides.py
    ├── test_bookings_and_cancellations.py
    ├── test_alternatives.py
    ├── test_messaging.py
    ├── test_environmental.py
    └── test_live_tracking.py
```

---

## 4. Database Design (SQLite + Flask-SQLAlchemy)

Enable SQLite foreign keys (`PRAGMA foreign_keys=ON`) on connection and use WAL mode or short transactions to handle concurrent seat updates cleanly.

### 4.1 Updated Existing Tables

#### 1. `users` (`User`)
| Column | Type | Constraints / Notes |
| :--- | :--- | :--- |
| `id` | Integer | PK |
| `full_name` | String(120) | Not null |
| `email` | String(120) | Unique, Not null, indexed |
| `password_hash` | String(255) | Not null (Werkzeug PBKDF2/scrypt) |
| `phone_number` | String(20) | Optional/stored securely; **never exposed in messaging/chat UI** |
| `role` | String(20) | Default `'both'` (`'driver'`, `'passenger'`, `'both'`) |
| `vehicle_make_model` | String(100) | Nullable (for drivers) |
| `vehicle_plate` | String(30) | Nullable |
| `is_active` | Boolean | Default `True` |
| `created_at` | DateTime | UTC timestamp |

#### 2. `rides` (`Ride`)
| Column | Type | Constraints / Notes |
| :--- | :--- | :--- |
| `id` | Integer | PK |
| `driver_id` | Integer | FK -> `users.id`, Not null |
| `source_name` | String(255) | Not null (from Google Places) |
| `source_place_id` | String(128) | Nullable |
| `source_lat` | Float | Not null |
| `source_lng` | Float | Not null |
| `destination_name` | String(255) | Not null (from Google Places) |
| `destination_place_id` | String(128) | Nullable |
| `destination_lat` | Float | Not null |
| `destination_lng` | Float | Not null |
| `travel_date` | Date | Not null, indexed |
| `departure_time` | Time | Not null |
| `total_seats` | Integer | Not null, `CHECK (total_seats >= 1)` |
| `available_seats` | Integer | Not null, `CHECK (available_seats >= 0 AND available_seats <= total_seats)` |
| `price_per_seat` | Numeric(10, 2) | Not null, `CHECK (price_per_seat >= 0)` |
| `distance_km` | Float | Not null, `CHECK (distance_km > 0)` (calculated via Google Routes/Directions, consistent km units) |
| `duration_minutes` | Integer | Not null, `CHECK (duration_minutes > 0)` |
| `encoded_polyline` | Text | Nullable (optional cached route polyline) |
| `status` | String(20) | Enum-like: `'scheduled'`, `'active'`, `'completed'`, `'cancelled'` |
| `is_tracking_enabled` | Boolean | Default `False` (explicit driver consent required to enable) |
| `tracking_consent_at` | DateTime | Nullable |
| `started_at` | DateTime | Nullable |
| `completed_at` | DateTime | Nullable |
| `created_at` | DateTime | UTC timestamp |

#### 3. `bookings` (`Booking`)
| Column | Type | Constraints / Notes |
| :--- | :--- | :--- |
| `id` | Integer | PK |
| `ride_id` | Integer | FK -> `rides.id`, Not null |
| `passenger_id` | Integer | FK -> `users.id`, Not null |
| `seats_booked` | Integer | Not null, `CHECK (seats_booked >= 1)` |
| `total_price` | Numeric(10, 2) | Not null |
| `status` | String(20) | `'confirmed'`, `'cancelled'`, `'completed'` |
| `rebooked_from_cancellation_id` | Integer | FK -> `cancellations.id`, Nullable (tracks alternative ride conversion) |
| `created_at` | DateTime | UTC timestamp |
| `updated_at` | DateTime | UTC timestamp |

*Constraints on `bookings`*:
- Prevent a driver from booking their own ride (enforced in service/validation layer).
- Prevent duplicate active bookings by the same passenger on the same ride (partial unique index on `(ride_id, passenger_id)` where `status = 'confirmed'`, plus service-level check).

---

### 4.2 Required New Tables

#### 4. `messages` (`Messages`)
Stores private, booking-based conversations between drivers and passengers.
| Column | Type | Constraints / Notes |
| :--- | :--- | :--- |
| `id` | Integer | PK |
| `booking_id` | Integer | FK -> `bookings.id`, Not null, indexed |
| `ride_id` | Integer | FK -> `rides.id`, Not null |
| `sender_id` | Integer | FK -> `users.id`, Not null |
| `recipient_id` | Integer | FK -> `users.id`, Not null |
| `content` | Text | Not null (length validated 1–2000 chars, HTML escaped in templates) |
| `is_read` | Boolean | Default `False`, indexed |
| `read_at` | DateTime | Nullable |
| `is_reported` | Boolean | Default `False` |
| `report_reason` | String(255) | Nullable |
| `reported_by_id` | Integer | FK -> `users.id`, Nullable |
| `reported_at` | DateTime | Nullable |
| `created_at` | DateTime | UTC timestamp, indexed |

#### 5. `notifications` (`Notifications`)
Stores booking, cancellation, alternative ride, and message alerts.
| Column | Type | Constraints / Notes |
| :--- | :--- | :--- |
| `id` | Integer | PK |
| `user_id` | Integer | FK -> `users.id`, Not null, indexed |
| `notification_type` | String(40) | `'booking_created'`, `'booking_cancelled'`, `'ride_cancelled'`, `'alternative_available'`, `'new_message'`, `'ride_started'`, `'ride_completed'` |
| `title` | String(150) | Not null |
| `message` | Text | Not null |
| `related_ride_id` | Integer | FK -> `rides.id`, Nullable |
| `related_booking_id` | Integer | FK -> `bookings.id`, Nullable |
| `action_url` | String(255) | Nullable (e.g., `/alternatives/<cancellation_id>` or `/chat/<booking_id>`) |
| `is_read` | Boolean | Default `False`, indexed |
| `created_at` | DateTime | UTC timestamp |

#### 6. `ride_locations` (`RideLocations`)
Stores authorized driver location updates during active rides.
| Column | Type | Constraints / Notes |
| :--- | :--- | :--- |
| `id` | Integer | PK |
| `ride_id` | Integer | FK -> `rides.id`, Not null, indexed |
| `driver_id` | Integer | FK -> `users.id`, Not null |
| `latitude` | Float | Not null, `CHECK (latitude >= -90 AND latitude <= 90)` |
| `longitude` | Float | Not null, `CHECK (longitude >= -180 AND longitude <= 180)` |
| `accuracy_meters` | Float | Nullable |
| `heading` | Float | Nullable |
| `speed_mps` | Float | Nullable |
| `recorded_at` | DateTime | UTC timestamp, indexed |

#### 7. `environmental_stats` (`EnvironmentalStats`)
Stores auditable environmental impact calculations per completed ride/user participation (prevents double-counting and preserves historical calculation assumptions).
| Column | Type | Constraints / Notes |
| :--- | :--- | :--- |
| `id` | Integer | PK |
| `user_id` | Integer | FK -> `users.id`, Not null, indexed |
| `ride_id` | Integer | FK -> `rides.id`, Not null |
| `participation_role` | String(20) | `'driver'` or `'passenger'` |
| `shared_distance_km` | Float | Not null (`ride.distance_km`) |
| `avoided_vehicle_km` | Float | Not null (see Section 5.3 methodology) |
| `fuel_efficiency_km_per_l` | Float | Not null (snapshot of configured assumption) |
| `emission_factor_kg_per_l` | Float | Not null (default `2.31`) |
| `estimated_fuel_saved_l` | Float | Not null |
| `estimated_co2_reduced_kg` | Float | Not null |
| `ride_completed_at` | DateTime | Not null, indexed (for monthly/yearly grouping) |
| `created_at` | DateTime | UTC timestamp |

*Constraints on `environmental_stats`*:
- Unique constraint on `(user_id, ride_id)` to strictly prevent double-counting a user for the same completed ride.

#### 8. `cancellations` (`Cancellations`)
Maintains booking and ride cancellation records and tracks alternative ride allocation status.
| Column | Type | Constraints / Notes |
| :--- | :--- | :--- |
| `id` | Integer | PK |
| `booking_id` | Integer | FK -> `bookings.id`, Not null |
| `ride_id` | Integer | FK -> `rides.id`, Not null |
| `passenger_id` | Integer | FK -> `users.id`, Not null |
| `cancelled_by_user_id` | Integer | FK -> `users.id`, Not null |
| `cancelled_by_role` | String(20) | `'passenger'` or `'driver'` |
| `seats_released` | Integer | Not null |
| `reason` | String(255) | Nullable |
| `alternative_status` | String(30) | `'pending_selection'`, `'confirmed'`, `'none_available'`, `'declined'` |
| `replacement_booking_id` | Integer | FK -> `bookings.id`, Nullable |
| `cancelled_at` | DateTime | UTC timestamp |

---

## 5. Detailed Functional & Technical Specifications

### 5.1 Privacy-Protected In-App Communication System
- **Privacy Guarantee:** User phone numbers and email addresses are never included in `messages.html`, `chat.html`, or chat JSON responses. Only display name and ride role (`Driver` / `Passenger`) are shown.
- **Booking-Based Threads:** Every conversation is anchored to a specific `Booking` (`booking_id`). Both the ride's `driver_id` and the booking's `passenger_id` are the **only** authorized participants.
- **Authorization Rules:**
  - Any user accessing `/chat/<booking_id>`, `GET /api/chat/<booking_id>/messages`, `POST /api/chat/<booking_id>/messages`, or `POST /api/messages/<message_id>/report` must be verified as `current_user.id in (booking.passenger_id, booking.ride.driver_id)`.
  - Unauthorized requests return `HTTP 403 Forbidden`.
- **Messaging Features:**
  - `messages.html`: Lists all active/past booking conversations with ride summary (source -> destination, date), counterpart name, last message preview, timestamp, and unread count per thread.
  - `chat.html`: Displays full chronological message history, sender badge/name, formatted timestamp, read status, and a message composer.
  - **Unread Notifications:** Sending a message marks `is_read=False` for the recipient and creates/updates an unread `Notification` (`new_message`). Opening `chat.html` or fetching new messages marks incoming messages as `is_read=True`. Navbar displays total unread message count via lightweight vanilla JS polling.
  - **Report Inappropriate Message:** Each received message has a "Report" button opening a Bootstrap 5 modal to select/enter a reason, submitting to `POST /api/messages/<message_id>/report` which sets `is_reported=True`, `report_reason`, `reported_by_id`, and `reported_at`.

### 5.2 Automated Cancellation and Alternative Ride Allocation
- **Cancellation Triggers:**
  1. **Passenger Cancels Booking:** Marks `Booking.status = 'cancelled'`, atomically increments `Ride.available_seats` by `booking.seats_booked` (capped at `total_seats`), logs a `Cancellations` record, and notifies the driver.
  2. **Driver Cancels Ride:** Marks `Ride.status = 'cancelled'`, cancels all `'confirmed'` bookings on that ride, releases seats, creates a `Cancellations` record per affected passenger, and notifies each affected passenger with a direct link to `alternative_rides.html` (`/alternatives/<cancellation_id>`).
- **Concurrency & Anti-Overbooking Controls:**
  - Wrap booking creation, seat deduction, cancellation seat release, and alternative booking confirmation in atomic SQLite transactions (`BEGIN IMMEDIATE` or conditional SQL `UPDATE rides SET available_seats = available_seats - :seats WHERE id = :id AND available_seats >= :seats AND status = 'scheduled'`).
  - Reject any booking if `rows_affected == 0`, if the user already has a `'confirmed'` booking on that ride, or if `current_user.id == ride.driver_id`.
- **Alternative Ride Recommendation Engine (`cancellation_service.py`):**
  - **Hard Filters:**
    - `Ride.status == 'scheduled'`
    - `Ride.id != cancelled_ride.id`
    - `Ride.driver_id != passenger_id`
    - `Ride.available_seats >= original_booking.seats_booked`
    - `Ride.travel_date` within `[original_date - 1 day, original_date + 1 day]` (preferring exact date)
    - Passenger does not already have a `'confirmed'` booking on the candidate ride.
  - **Scoring & Ranking Factors (Explicitly Weighted):**
    1. **Source Proximity:** Haversine distance between original `source_lat/lng` and candidate `source_lat/lng` (filter within configurable max radius, e.g., 25 km).
    2. **Destination Proximity:** Haversine distance between original `destination_lat/lng` and candidate `destination_lat/lng` (filter within max radius, e.g., 25 km).
    3. **Route Similarity:** Combined source + destination proximity and route bearing/distance ratio similarity.
    4. **Date & Departure Time Closeness:** Same `travel_date` prioritized, then minimum delta in minutes from original `departure_time`.
    5. **Available Seats Fit:** Candidate has enough seats (`available_seats >= required_seats`).
    6. **Price Competitiveness:** Proximity to or lower than original `price_per_seat`.
- **Mandatory Passenger Confirmation:**
  - **Never auto-book an alternative ride.**
  - `alternative_rides.html` presents the cancelled booking summary alongside ranked alternative cards (route, departure time, driver name, seats left, price, match score/reason, route distance).
  - Clicking **"Confirm & Book Alternative"** triggers `POST /alternatives/<cancellation_id>/confirm` with `target_ride_id`.
  - Backend validates seat availability atomically, checks for duplicate booking, creates the new `Booking` (`rebooked_from_cancellation_id`), updates `Cancellation.alternative_status = 'confirmed'` and `replacement_booking_id`, and notifies both passenger and new driver.

### 5.3 Personalized Environmental Impact Dashboard
- **Strict Calculation Rules:**
  - **Completed Rides Only:** Only rides with `Ride.status == 'completed'` and confirmed participation (`Booking.status == 'completed'` for passengers; driver of completed ride with `>= 1` completed passenger booking) generate `EnvironmentalStats`.
  - **Avoid Counting Driver's Vehicle as Avoided:**
    - The driver's single car is the *shared* vehicle already making the trip.
    - Each confirmed passenger seat/trip (or each passenger sharing the ride) represents an avoided solo car trip.
    - **Allocation rule (No Double-Counting):**
      - For each **Passenger** (`booking.status == 'completed'`): `avoided_vehicle_km = ride.distance_km` (1 solo vehicle trip avoided by joining the carpool; note: if a passenger booked multiple seats for companions, document clearly whether `1` booking = `1` avoided vehicle or `seats_booked`, and apply consistently across passenger and driver views—recommended: `1` passenger user booking = `1` avoided vehicle trip for that user's personal dashboard, and clearly state this assumption in the UI).
      - For the **Driver**: To recognize the driver's contribution on their personal dashboard without claiming their own car was avoided, attribute the vehicle-kilometres saved from the shared passengers carried (or display total passengers carried × `ride.distance_km` as *facilitated shared impact*, while keeping system-wide totals free of double counting by aggregating `participation_role == 'passenger'` at the platform level). Document this clearly in the dashboard's Methodology card!
  - **Formulas (using configurable constants in `config.py`):**
    - `AVG_FUEL_EFFICIENCY_KM_PER_L = 15.0` (configurable via env var)
    - `FUEL_EMISSION_FACTOR_KG_PER_L = 2.31` (configurable petrol factor via env var)
    - `Estimated Fuel Saved (L) = Avoided Vehicle Kilometres / AVG_FUEL_EFFICIENCY_KM_PER_L`
    - `Estimated CO₂ Reduced (kg) = Estimated Fuel Saved (L) × FUEL_EMISSION_FACTOR_KG_PER_L`
- **Dashboard Metrics (`environmental_dashboard.html`):**
  - Summary KPI cards (all labeled as **Estimated**):
    - Total completed shared rides
    - Total shared travel distance (km)
    - Estimated fuel saved (litres)
    - Estimated CO₂ emissions reduced (kg)
  - Breakdown views & **Chart.js** charts:
    - **Monthly Environmental Impact** (Bar/Line chart of CO₂ reduced & fuel saved per month for the selected year)
    - **Yearly Environmental Impact** (Comparison across years)
    - **Overall Environmental Contribution** (Cumulative trajectory / passenger vs. driver contribution split)
  - **Documented Assumptions Card:** Explicitly displays the active `AVG_FUEL_EFFICIENCY_KM_PER_L`, `FUEL_EMISSION_FACTOR_KG_PER_L` (`2.31 kg CO₂/L`), "Completed rides only", "Driver vehicle excluded from avoided count", and a clear notice that values are **estimates**, not exact measurements.

### 5.4 Google Maps API Integration & Live Driver Tracking
- **Environment & API Key Security:**
  - Store `GOOGLE_MAPS_BROWSER_API_KEY` (restricted by HTTP referrer in Google Cloud Console to app domain & limited to Maps JS, Places, Directions/Routes APIs) and optional `GOOGLE_MAPS_SERVER_API_KEY` (if needed, never exposed to templates) in `.env`.
  - Load `.env` via `config.py`; pass only the referrer-restricted `GOOGLE_MAPS_BROWSER_API_KEY` to templates that require maps. Never embed server credentials in HTML/JS.
- **A & B. Interactive Maps & Location Search:**
  - `create_ride.html` & `search.html`: Google Places Autocomplete attached to Source and Destination inputs. Selecting a place populates hidden fields (`place_id`, `lat`, `lng`, formatted address).
  - `ride_detail.html`, `create_ride.html`, `live_tracking.html`: Embedded Google Map showing pickup marker, drop-off marker, and route polyline.
- **C. Route Visualization & Distance/Duration Calculation:**
  - On `create_ride.html`, once source and destination are selected, use Google Maps Directions/Routes service to render the route on the map and auto-populate `distance_km` (always in kilometres, rounded consistently to 2 decimals) and `duration_minutes`.
  - Backend validates `distance_km > 0` and `duration_minutes > 0` before saving the ride.
- **D. Authorized Live Driver Tracking (`live_tracking.html`):**
  - **Explicit Consent:** Before starting location sharing, driver must view a clear consent prompt explaining that real-time coordinates will be shared with confirmed passengers for the active ride and click **"I Consent & Start Live Sharing"**.
  - **Driver Side:**
    - Ride must be `'active'` (driver clicks "Start Ride").
    - Uses `navigator.geolocation.watchPosition` or periodic `getCurrentPosition` (e.g., every 5–10 seconds) to send `POST /api/tracking/<ride_id>/location` with `{latitude, longitude, accuracy, heading, speed}`.
    - Gracefully handles `PERMISSION_DENIED`, `POSITION_UNAVAILABLE`, and `TIMEOUT` errors with clear Bootstrap alert messages.
    - Driver can click **"Stop Sharing"** (`POST /api/tracking/<ride_id>/stop`), or when the driver clicks **"Complete Ride"**, backend sets `is_tracking_enabled = False` automatically and stops accepting updates.
  - **Backend Validation & Authorization:**
    - `POST /api/tracking/<ride_id>/location`: Verifies `current_user.id == ride.driver_id`, `ride.status == 'active'`, `ride.is_tracking_enabled == True`, and validates lat `[-90, 90]`, lng `[-180, 180]`.
    - `GET /api/tracking/<ride_id>/location`: Verifies `current_user.id == ride.driver_id` OR `current_user` has a `'confirmed'` booking for `ride_id`. Rejects all other users with `403`. Returns latest `RideLocations` point and sharing status.
  - **Passenger Side:**
    - Confirmed passengers open `live_tracking.html`, see pickup/drop-off markers, planned route, and a live moving driver marker updated via Fetch polling every 5 seconds while sharing is active.
- **E. Environmental Integration:**
  - Completed rides use the stored Google Maps `distance_km` to compute `EnvironmentalStats` on ride completion.

---

## 6. Frontend Pages & Navigation Design

All pages extend `templates/base.html` using **Bootstrap 5** for mobile-first responsiveness:
- **Navbar:** Brand logo, Search Rides, Offer a Ride, My Rides/Bookings, **Messages** (with live unread badge), **Environmental Impact**, **Notifications** dropdown/page (with unread badge), Profile/Logout.
- **Core Pages:**
  - `index.html`: Hero search form with Places Autocomplete + quick overview of platform features.
  - `auth/login.html`, `auth/register.html`, `auth/profile.html`: Authentication & vehicle details for drivers.
  - `rides/search.html`: Filter by source, destination, date, seats; interactive map preview.
  - `rides/create_ride.html`: Places Autocomplete + route preview + automatic distance/duration fill.
  - `rides/ride_detail.html`: Route map, ride info, booking form, link to chat (for booked passengers/driver), link to live tracking (when active), driver actions (Start Ride, Complete Ride, Cancel Ride).
  - `rides/my_rides.html`: Driver's published rides & passenger's bookings (with Cancel, Chat, Live Tracking, and View Alternatives links).
- **Mandatory Additional Pages:**
  1. `messages.html`: Responsive two-column or card-list inbox showing booking threads, unread indicators, and links to open each private chat.
  2. `chat.html`: Mobile-friendly chat window with ride header card, scrollable message history, timestamps, report message modal, and message input form (no phone numbers displayed).
  3. `alternative_rides.html`: Cancelled ride banner + ranked list of suitable alternative rides showing match criteria (route proximity, time difference, seats, price) and a mandatory **"Confirm & Book Alternative"** button.
  4. `environmental_dashboard.html`: KPI summary cards, Chart.js canvases (Monthly, Yearly, Overall impact), completed rides table, and clearly documented calculation methodology section.
  5. `live_tracking.html`: Full-width responsive Google Map container, driver consent & sharing toggle controls (visible to driver only), passenger status indicator ("Driver sharing active" / "Sharing paused" / "Ride completed"), and GPS permission/error banner.

---

## 7. Security, Authorization & Validation Checklist

- **Authentication:** `Flask-Login` `@login_required` on all non-public routes; password hashing via `werkzeug.security.generate_password_hash`.
- **CSRF Protection:** Flask-WTF `CSRFProtect` or custom session CSRF token verified on all `POST/PUT/DELETE` forms and Fetch JSON endpoints (`X-CSRFToken` header).
- **Object-Level Authorization (IDOR Prevention):**
  - Only `ride.driver_id` can start, complete, cancel a ride, or push/toggle live location.
  - Only `booking.passenger_id` can cancel their booking or confirm an alternative ride for their `Cancellation`.
  - Only `booking.passenger_id` or `ride.driver_id` can read/send/report messages in `chat/<booking_id>`.
  - Only `ride.driver_id` or a passenger with `Booking.status == 'confirmed'` on `ride_id` can read live driver coordinates.
- **Input Validation:** Validate dates (not in the past for new rides), positive integers for seats, numeric bounds for coordinates (`lat` -90..90, `lng` -180..180), non-negative prices, non-empty sanitized text for messages/reports.
- **Error Handling:** Custom 403/404/500 templates, JSON error payloads for Fetch endpoints, graceful fallbacks if Google Maps fails to load or Geolocation permission is denied.

---

## 8. Step-by-Step Implementation Roadmap

### Phase 1: Project Setup & Database Foundation
1. Create `requirements.txt` (`Flask`, `Flask-SQLAlchemy`, `Flask-Login`, `Flask-WTF`, `python-dotenv`, `pytest`).
2. Create `.env.example` and `config.py` (with `SECRET_KEY`, `SQLALCHEMY_DATABASE_URI`, `GOOGLE_MAPS_BROWSER_API_KEY`, `AVG_FUEL_EFFICIENCY_KM_PER_L`, `FUEL_EMISSION_FACTOR_KG_PER_L=2.31`).
3. Implement `app/__init__.py`, `app/extensions.py`, and all 8 models in `app/models.py` (`Users`, `Rides`, `Bookings`, `Messages`, `Notifications`, `RideLocations`, `EnvironmentalStats`, `Cancellations`) with constraints and relationships.
4. Create `base.html`, `styles.css`, and `main.js` with Bootstrap 5 responsive navigation and CSRF Fetch helper.

### Phase 2: Core Authentication, Rides & Atomic Bookings
1. Build `routes/auth.py` and `auth/` templates (`register`, `login`, `profile`).
2. Build `routes/rides.py` and `rides/` templates (`create_ride`, `search`, `ride_detail`, `my_rides`).
3. Implement `services/booking_service.py` with atomic SQLite seat deduction, duplicate booking prevention, and self-booking prevention.
4. Implement driver ride lifecycle transitions (`scheduled` -> `active` -> `completed` / `cancelled`).

### Phase 3: Google Maps Integration & Route Calculation
1. Integrate Google Maps JS + Places Autocomplete in `maps_autocomplete.js` for `create_ride.html` and `search.html`.
2. Integrate Directions/Routes calculation to draw routes and auto-fill `distance_km` and `duration_minutes`.
3. Add route visualization map on `ride_detail.html`.

### Phase 4: Privacy-Protected Messaging & Notifications
1. Implement `services/messaging_service.py` and `routes/messages.py` + `routes/notifications.py`.
2. Build `messages.html`, `chat.html`, and `chat.js` (polling for new messages, marking as read, report inappropriate message modal, strict phone number omission).
3. Wire unread notification & message counts into `base.html` navbar.

### Phase 5: Automated Cancellation & Alternative Ride Allocation
1. Implement `services/cancellation_service.py` (seat release, cancellation history, affected passenger notifications, multi-factor alternative ride scoring).
2. Build `routes/bookings.py` cancellation endpoints and `alternative_rides.html`.
3. Implement passenger-confirmed alternative booking endpoint with atomic seat checks and `Cancellations` status updates.

### Phase 6: Personalized Environmental Impact Dashboard
1. Hook ride completion (`scheduled`/`active` -> `completed`) to `services/environmental_service.py` to generate idempotent `EnvironmentalStats` rows using stored Google Maps `distance_km`.
2. Build `routes/environmental.py` (page + JSON API for Chart.js).
3. Build `environmental_dashboard.html` and `environmental_charts.js` (Monthly, Yearly, Overall Chart.js visualizations + assumptions documentation).

### Phase 7: Authorized Live Driver Tracking & End-to-End Testing
1. Implement `services/tracking_service.py` and `routes/tracking.py` (explicit consent, driver coordinate updates, authorized passenger polling, auto-stop on completion).
2. Build `live_tracking.html` and `live_tracking.js` with Geolocation API error handling and live Google Maps marker updates.
3. Build and run comprehensive automated `pytest` suite + responsive desktop/mobile manual verification.

---

## 9. Verification & Testing Plan

### Automated Test Suite (`tests/`)
| Test File | Coverage & Assertions |
| :--- | :--- |
| `test_auth_and_rides.py` | User registration/login, protected route redirects, ride creation validation, driver-only lifecycle transitions |
| `test_bookings_and_cancellations.py` | Seat decrement on booking, **overbooking prevention** (concurrent/excess seats rejected), **duplicate booking prevention**, seat release on passenger & driver cancellation, `Cancellations` & `Notifications` creation |
| `test_alternatives.py` | Alternative ride scoring & filtering (source/dest proximity, date/time, seats, price), **confirming alternative requires explicit user POST** (never auto-booked), `rebooked_from_cancellation_id` linkage |
| `test_messaging.py` | Participant-only chat access (`403` for third parties), phone number never leaked in response HTML/JSON, unread message counters, message reporting persistence |
| `test_environmental.py` | Stats generated **only** on `'completed'` rides (cancelled/scheduled ignored), driver's car not counted as avoided vehicle, no double counting on repeated completion calls, exact verification of `Fuel Saved = avoided_km / efficiency` and `CO2 = fuel_saved * 2.31` |
| `test_live_tracking.py` | Consent required before pushing coordinates, non-driver cannot push (`403`), unbooked user cannot read (`403`), confirmed passenger can read while `'active'`, sharing stops automatically when ride is marked `'completed'`, invalid lat/lng rejected (`400`) |

### Manual & Responsive Testing Checklist
- Verify Google Places Autocomplete, route polyline rendering, and distance/duration population in desktop and mobile viewports (Chrome DevTools responsive mode).
- Verify browser Geolocation permission grant, permission denial fallback banner, and live marker updates between driver and passenger sessions.
- Verify Chart.js charts render cleanly on mobile and desktop without horizontal overflow.
- Verify zero console errors and zero prohibited frontend frameworks/libraries in loaded assets.
