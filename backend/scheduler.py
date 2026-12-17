import logging
from datetime import datetime, timedelta, timezone
from typing import Optional
from apscheduler.schedulers.background import BackgroundScheduler
from sqlalchemy.orm import Session
from backend.database import SessionLocal
from backend.models import BookingRequest, BookingStatus, Equipment
from backend.locking import lock_row
from backend.config import settings

logger = logging.getLogger("krishisetu.scheduler")


def _queue(db, equipment_id):
    return (db.query(BookingRequest)
            .filter(BookingRequest.equipment_id == equipment_id, BookingRequest.status == BookingStatus.QUEUED)
            .order_by(BookingRequest.created_at, BookingRequest.id).all())


def renumber_queue(db, equipment_id):
    db.flush()
    for position, entry in enumerate(_queue(db, equipment_id), 1):
        entry.queue_position = position


def promote_next_in_queue(db, booking, now=None):
    """Promote all eligible non-overlapping requests in chronological order."""
    now = now or datetime.now(timezone.utc)
    db.flush()
    first = None
    for candidate in _queue(db, booking.equipment_id):
        active = db.query(BookingRequest).filter(
            BookingRequest.equipment_id == candidate.equipment_id,
            BookingRequest.status.in_([BookingStatus.CONFIRMATION_PENDING, BookingStatus.CONFIRMED]),
            BookingRequest.start_date < candidate.end_date,
            BookingRequest.end_date > candidate.start_date,
        ).first()
        if not active:
            candidate.status = BookingStatus.CONFIRMATION_PENDING
            candidate.queue_position = None
            candidate.confirmation_deadline = now + timedelta(hours=settings.BOOKING_CONFIRMATION_HOURS)
            db.flush()
            if first is None:
                first = candidate
    renumber_queue(db, booking.equipment_id)
    return first


def process_expired_bookings():
    """Acquire equipment locks in stable order, recheck deadlines after locking."""
    db = SessionLocal()
    now = datetime.now(timezone.utc)
    try:
        equipment_ids = [r[0] for r in db.query(BookingRequest.equipment_id).filter(
            BookingRequest.status == BookingStatus.CONFIRMATION_PENDING,
            BookingRequest.confirmation_deadline <= now,
        ).distinct().order_by(BookingRequest.equipment_id).all()]
        for equipment_id in equipment_ids:
            lock_row(db, Equipment, Equipment.id, equipment_id)
            expired = db.query(BookingRequest).filter(
                BookingRequest.equipment_id == equipment_id,
                BookingRequest.status == BookingStatus.CONFIRMATION_PENDING,
                BookingRequest.confirmation_deadline <= now,
            ).populate_existing().all()
            for booking in expired:
                booking.status = BookingStatus.EXPIRED
                booking.queue_position = None
                booking.confirmation_deadline = None
            db.flush()
            if expired:
                promote_next_in_queue(db, expired[0], now)
            db.commit()
    except Exception:
        logger.exception("Booking expiration failed")
        db.rollback()
    finally:
        db.close()


def start_scheduler():
    scheduler = BackgroundScheduler()
    # Runs every 1 minute to check for expired booking deadlines
    scheduler.add_job(process_expired_bookings, "interval", minutes=1, id="check_expired_bookings")
    scheduler.start()
    logger.info("APScheduler initialized for Krishisetu FCFS booking queues.")
    return scheduler
