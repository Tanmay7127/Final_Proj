# Krishisetu Backend (Python + FastAPI + PostgreSQL + SQLAlchemy + Alembic)

## Overview
Krishisetu is an agricultural marketplace and equipment rental platform providing:
1. **Certified Inputs Marketplace**: Seeds, fertilizers, and crop protection products with transactional stock management.
2. **Machinery Sharing & Equipment Rental**: Tractors, rotavators, and harvesters with First-Come, First-Served (FCFS) booking queues.
3. **Razorpay Payments**: Server-computed order totals and HMAC-SHA256 payment signature verification.
4. **APScheduler Background Service**: Automated deadline expiration and queue promotion.

---

## Quick Start Guide (Run from Repo Root)

### 1. Prerequisites
- Python 3.10+
- PostgreSQL (or local SQLite for `DEMO_MODE=true` / tests)

### 2. Setup Virtual Environment & Install Dependencies
```bash
python -m venv .venv
# On Linux/macOS:
source .venv/bin/activate
# On Windows:
.venv\Scripts\activate

pip install -r backend/requirements-dev.txt
```

### 3. Environment Variables
Copy `backend/.env.example` to `.env` in the repo root (or `backend/.env`) and set your values:
- `DATABASE_URL` (required when `DEMO_MODE=false`): e.g. `postgresql://USER:PASSWORD@HOST:5432/krishisetu_db`
- `SECRET_KEY` (required when `DEMO_MODE=false`): long random JWT signing key
- `DEMO_MODE`: `false` by default. When `true`, allows local SQLite fallback, simulated payments, and demo seeding. Never enable in production.
- `ALLOWED_ORIGINS`: comma-separated CORS origins (defaults to `http://localhost:3000,http://localhost:5173`; never `*` with credentials)
- `RAZORPAY_KEY_ID` / `RAZORPAY_KEY_SECRET`: Razorpay API credentials
- `ACCESS_TOKEN_EXPIRE_MINUTES`: JWT expiry in minutes (default `10080`)
- `BOOKING_CONFIRMATION_HOURS`: FCFS confirmation window in hours (default `24`)

### 4. Apply Alembic Migrations
Alembic is the sole schema manager:
```bash
alembic -c backend/alembic.ini upgrade head
```

### 5. Seed Demonstration Data (Optional)
`python -m backend.seed` runs only with `DEMO_MODE=true` and local SQLite; newly generated demo passwords are printed to the local console:
```bash
DEMO_MODE=true python -m backend.seed
```

### 6. Run FastAPI Server (from Repo Root)
```bash
uvicorn backend.main:app --reload --port 8000
```
- Interactive Swagger UI: `http://localhost:8000/docs`
- ReDoc Documentation: `http://localhost:8000/redoc`

### 7. Run Tests
```bash
python -m pytest -v
```
