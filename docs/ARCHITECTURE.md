# Architecture and database
Browser -> FastAPI (app/main.py: validation, auth, booking rules) -> app/db.py (schema, transactions) -> SQLite.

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

## Trade-offs and limits
- SQLite allows one writer at a time, on one host. To scale out, use PostgreSQL with the same unique constraints.
- Payment is simulated inside the transaction. A real gateway needs a PENDING state, webhooks and reconciliation.
- Tokens do not expire and there is no rate limiting or HTTPS; add these before real use.
- No waiting list or live updates. Refund is a recorded 90% of the fare.
