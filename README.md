# RailYatra
A railway ticket reservation system built with FastAPI and SQLite.

**Live demo:** https://rail-reservation.onrender.com/
(The free host may take about a minute to wake, and data resets on restart.)

## Features
- Train search with live seat availability
- Seat holds, simulated payment and unique booking references
- No double booking under concurrent requests
- Waiting list with automatic allocation
- Cancellation with simulated refunds
- Booking limits, rate limiting, passenger and admin roles

## Run locally (Python 3.10+)
    pip install -r requirements.txt
    ADMIN_PASSWORD='choose-one' uvicorn app.main:app

Open http://127.0.0.1:8000. API docs are at /docs.

## Test
    python -m pytest -v -s

## Documentation
[SUBMISSION.md](SUBMISSION.md) covers architecture, database, API and evidence.

## Change the design
Edit `static/theme.css` and `static/hero.svg`. Keep the element IDs in `static/index.html`.
