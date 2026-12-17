# KrishiSetu

Smart Agricultural Marketplace & Equipment Rental Platform (FastAPI + SQLAlchemy + Alembic + React/Vite).

## Repository Structure
- `backend/`: FastAPI API, SQLAlchemy models, Alembic migrations, APScheduler, and pytest suite.
- `frontend/`: React + TypeScript + Vite web application.
- `render.yaml`: Render deployment configuration.

## Local Development

### Backend (from repo root)
1. Copy `backend/.env.example` to `.env` and configure `DATABASE_URL` and `SECRET_KEY` (or set `DEMO_MODE=true` for local SQLite development).
2. Run migrations:
   ```bash
   alembic -c backend/alembic.ini upgrade head
   ```
3. Start the API server:
   ```bash
   uvicorn backend.main:app --reload --port 8000
   ```
4. Run backend tests:
   ```bash
   pip install -r backend/requirements-dev.txt
   python -m pytest -v
   ```

### Frontend
1. Configure `VITE_API_URL` (defaults to same-origin / Vite local proxy) and optionally `VITE_DEMO_MODE=false`.
2. Install dependencies and start the dev server:
   ```bash
   cd frontend
   npm ci
   npm run dev
   ```


## Deployment and behavior notes

- Set a real `DATABASE_URL`, a long random `SECRET_KEY`, and explicit `ALLOWED_ORIGINS` on the backend. Configure `VITE_API_URL` on a separately hosted frontend. Never put backend secrets in Vite variables.
- Configure Razorpay keys and enable automatic capture. Orders are verified against the stored gateway order, amount, currency, and captured payment. Local demo seeding generates unique passwords and prints them to the local console. Simulation requires explicit backend and frontend demo flags; no offline login/payment fallback exists.
- Set the SMTP settings in `backend/.env.example` for password reset emails. Demo reset tokens appear only in server logs. Rotate previously exposed credentials.
- The live rental catalog is `equipment_listings` (daily or hourly prices), not the legacy `equipment` table. Revision 007 copies missing legacy catalog entries without overwriting existing rows. Existing legacy bookings remain intact; before switching an older installation, reconcile overlapping legacy booking records and their rental-record equivalents. Prices copied from the old catalog follow the historical migration convention (the stored rate becomes the daily price); review hourly-origin prices before publishing.
- Cash rental payments are recorded by the owner after receiving money. Orders with an initiated gateway payment need reconciliation before cancellation; paid cancellation/refunds are intentionally not automated. Multi-vendor order fulfillment requires an administrator; vendors can modify orders only if all items belong to them.
- Run the Alembic migrations on staging before production, especially if the older handwritten SQL schema was applied independently. Do not run the archived scratch scripts against a live database.
- This repository includes CI for Python tests, migrations, TypeScript checks and the Vite build.
- Revision 008 enables PostgreSQL RLS and removes direct table access from Supabase's browser roles, since this frontend exclusively uses FastAPI. The backend must connect as table owner or an appropriately privileged service role. If you have any other application using PostgREST directly, review that access change before merging.

### Hourly machinery billing

Revision 009 adds a billing unit (DAY by default) and optional local India start/end times to rentals and queue entries. The historical `price_per_day` field stores the price per selected unit; existing daily listings and totals are unchanged. Hourly requests require both times, and charge the whole number of hours rounded up. Availability uses half-open time windows so adjacent slots can be booked without a conflict. Daily bookings continue to include both dates. Owners cannot change a billing unit while open rentals or active queue entries exist. Apply revision 009 before deploying the updated API, then deploy the frontend.
