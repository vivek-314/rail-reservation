# Rail reservation platform
FastAPI, SQLite (WAL) and a single-page UI. Needs Python 3.10+.

## Setup
    pip install -r requirements.txt
    ADMIN_PASSWORD='choose-one' uvicorn app.main:app --workers 4
Open http://127.0.0.1:8000. API docs (Swagger) are at /docs. Admin email: admin@rail.test.
Settings: DB_PATH (rail.db), HOLD_SECONDS (300). On Windows PowerShell set `$env:ADMIN_PASSWORD` first.

## Tests
    python -m pytest -v -s
See docs/ARCHITECTURE.md and docs/API.md. A recorded run is in evidence/test-output.txt.
