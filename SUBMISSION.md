% RailYatra: submission document

# 1. Working application
FastAPI backend, SQLite database and a web UI with light and dark themes. Live link: *https://rail-reservation.onrender.com/*.

| Core requirement | How it is met |
|---|---|
| Journey search | Source, destination and date; times, fares and seats per class |
| Seat inventory | One claim row per seat and route segment; holds expire |
| Booking and confirmation | Hold, simulated payment, unique PNR reference |
| Concurrency control | BEGIN IMMEDIATE transactions and a unique primary key on claims |
| Cancellation | Releases seats once and records the refund |
| Booking management | History and status, including waitlist |
| Reliability | Idempotency keys, rollback, expiry, safe retries |
| Access control | Passenger and admin roles; owners only |

Extensions: waiting list (paid entries are confirmed automatically, oldest first; a smaller party may pass a larger one that does not fit), limit of 3 active bookings, rate limiting, availability refreshed every 5 seconds, and simulated refunds (90% if 2 or more days ahead, otherwise 50%; 100% for an unallocated waitlist). An unpaid hold or waitlist entry expires after 5 minutes.

# 2. Source code repository
https://github.com/vivek-314/rail-reservation

# 3. Setup instructions
Python 3.10+.

    pip install -r requirements.txt
    ADMIN_PASSWORD='choose-one' uvicorn app.main:app --workers 4
    python -m pytest -v -s

Open http://127.0.0.1:8000. Admin login: admin@rail.test. Delete any old rail.db first, as the schema changed.
Settings: DB_PATH, HOLD_SECONDS, MAX_ACTIVE, RATE_LIMIT, LOGIN_LIMIT.

# 4. Architecture and database
Browser to FastAPI (app/main.py) to app/db.py to SQLite (WAL mode).

## Tables
- users, trains, stops (ordered route), coaches (seat count and fare per class)
- bookings: state, amount, refund, expiry, idempotency key
- claims: one row per (train, date, class, seat, route segment)
- payments: one row per attempt

## States
HELD -> CONFIRMED -> CANCELLED; HELD -> CANCELLED or EXPIRED

## Guarantees
- No double booking: every write runs in BEGIN IMMEDIATE, and the primary key on claims is a second barrier.
- Seats can be resold on non-overlapping parts of a route.
- Duplicates: unique (user, key) for holds, unique (booking, key) and one successful payment per booking.
- Interrupted operations roll back completely.
- Expired holds are released at the start of every transaction, so no background job is needed.


Also: refunds (one per booking), hits (rate limiting). Waiting list state: WAITLISTED to CONFIRMED or CANCELLED (EXPIRED if unpaid).

## Trade-offs
SQLite allows a single writer on one host; PostgreSQL is the scale-out path. Payment is simulated. Login tokens do not expire.
Live updates use polling. Rate limits are basic and, for registration, keyed on the connecting IP, which may be shared behind a host's proxy.

# 5. API documentation
Interactive version at /docs. GET /api/stations is public. POST /api/bookings also accepts waitlist (true or false). 429 means a rate limit was hit.

Auth: `Authorization: Bearer <token>`. Full request schemas are at /docs.

| Method and path | Access | Body / notes |
|---|---|---|
| POST /api/register | public | email, password (8+) |
| POST /api/login | public | returns token, role |
| GET /api/search?source=&destination=&date= | public | trains, times, availability, fares |
| POST /api/bookings | passenger | Idempotency-Key; train_id, date, cls, source, destination, passengers[1-6], seats? |
| POST /api/bookings/{ref}/pay | owner/admin | Idempotency-Key; outcome: success, fail, timeout |
| POST /api/bookings/{ref}/cancel | owner/admin | safe to repeat |
| GET /api/bookings | passenger | own history |
| GET /api/admin/bookings | admin | all bookings |
| POST /api/admin/trains | admin | number, name, stops [[station,time]], coaches {cls:[seats,fare]} |

Errors: 401 not logged in, 402 declined, 403 not admin, 404 not found or not yours,
409 seats unavailable or wrong state, 422 invalid input or reused key, 503 database error, 504 gateway timeout.
A declined payment is final for its key; use a new key to try again. After a timeout, reuse the same key.


# Evidence

| Evaluation area (weight) | Proof |
|---|---|
| Booking correctness (25%) | concurrent, segment, cancellation and waitlist tests |
| Concurrency (20%) | 100 simultaneous requests on 4 workers: 1 success. This is a correctness check, not a throughput benchmark |
| Testing (20%) | 9 black-box tests below |
| Reliability (15%) | expiry, duplicate, timeout and interrupted-write tests |
| Security (10%) | authorization and rate limit tests |
| Architecture and code (10%) | sections 2 and 4 |

```
============================= test session starts ==============================
platform linux -- Python 3.12.3, pytest-9.2.0, pluggy-1.7.0 -- /usr/bin/python
rootdir: /home/claude/rail
plugins: platformdirs-4.13.0, anyio-4.16.0
collecting ... collected 9 items

tests/test_system.py::test_concurrent_same_seat 
100 concurrent attempts on one seat: 201=1 409=99
PASSED
tests/test_system.py::test_segments_share_seat_only_without_overlap PASSED
tests/test_system.py::test_hold_expiry PASSED
tests/test_system.py::test_duplicate_hold_and_confirm 
20 concurrent confirmations: 1 payment row
PASSED
tests/test_system.py::test_failure_timeout_and_interrupted_write PASSED
tests/test_system.py::test_cancellation_releases_inventory_once PASSED
tests/test_system.py::test_authorization PASSED
tests/test_system.py::test_waitlist_auto_confirms_and_refunds PASSED
tests/test_system.py::test_booking_limit_and_rate_limit PASSED

============================== 9 passed in 9.38s ===============================

```

![Home, light](evidence/home-light.png)

![Bookings, dark](evidence/bookings-dark.png)

![Search, dark](evidence/search-dark.png)
