# API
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

## Evidence map (tests/test_system.py)
| Requirement | Test |
|---|---|
| Concurrent attempts | test_concurrent_same_seat |
| Hold expiry | test_hold_expiry |
| Duplicate confirmation | test_duplicate_hold_and_confirm |
| Cancellation and release | test_cancellation_releases_inventory_once |
| Authorization | test_authorization |
| Failures and retries | test_failure_timeout_and_interrupted_write |
