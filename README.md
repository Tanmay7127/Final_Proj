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
   pytest backend/tests -v
   ```

### Frontend
1. Configure `VITE_API_URL` (defaults to `http://localhost:8000`) and optionally `VITE_DEMO_MODE=false`.
2. Install dependencies and start the dev server:
   ```bash
   cd frontend
   npm install
   npm run dev
   ```
