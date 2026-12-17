import sys
from contextlib import asynccontextmanager
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from backend.routers import auth, products, equipment, bookings, orders, payments, admin, rentals, notifications
from backend.scheduler import start_scheduler
from backend.config import settings


@asynccontextmanager
async def lifespan(app: FastAPI):
    scheduler = start_scheduler() if settings.ENABLE_SCHEDULER else None
    try:
        yield
    finally:
        if scheduler:
            scheduler.shutdown(wait=False)


app = FastAPI(
    title="Krishisetu API",
    description="Smart Agricultural Marketplace with Equipment Rental & FCFS Queue Management",
    version="1.0.0",
    lifespan=lifespan,
)

# Enable CORS for frontend (explicit origins only)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Mount API routers
app.include_router(auth.router)
app.include_router(products.router)
app.include_router(equipment.router)
app.include_router(bookings.router)
app.include_router(orders.router)
app.include_router(payments.router)
app.include_router(admin.router)
app.include_router(rentals.router)
app.include_router(notifications.router)


@app.get("/api/health")
def health_check():
    return {
        "status": "healthy",
        "service": "Krishisetu FastAPI Backend",
        "version": "1.0.0",
    }

