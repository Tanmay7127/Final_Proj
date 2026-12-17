import logging
from datetime import datetime, timedelta, timezone
from typing import Optional
from apscheduler.schedulers.background import BackgroundScheduler
from sqlalchemy.orm import Session
from backend.database import SessionLocal
from backend.models import BookingRequest, BookingStatus
from backend.config import settings

logger = logging.getLogger("krishisetu.scheduler")


def promote_next_in_queue(
    db: Session,
    booking: BookingRequest,
    now: Optional[datetime] = None,
) -> Optional[BookingRequest]:
    """
    Promote the earliest eligible QUEUED booking overlapping `booking`'s window
    to CONFIRMATION_PENDING with a fresh deadline, and renumber remaining
    QUEUED bookings 1..n.
    """
    now = now or datetime.now(timezone.utc)
    queued_list = (
        db.query(BookingRequest)
        .filter(
            BookingRequest.equipment_id == booking.equipment_id,
            BookingRequest.status == BookingStatus.QUEUED,
            BookingRequest.start_date < booking.end_date,
            BookingRequest.end_date > booking.start_date,
        )
        .order_by(
            BookingRequest.queue_position.asc(),
            BookingRequest.created_at.asc(),
            BookingRequest.id.asc(),
        )
        .all()
    )

    promoted: Optional[BookingRequest] = None
    remaining: list[BookingRequest] = []

    for candidate in queued_list:
        if promoted is None:
            has_active_overlap = (
                db.query(BookingRequest)
                .filter(
                    BookingRequest.equipment_id == candidate.equipment_id,
                    BookingRequest.id != booking.id,
                    BookingRequest.id != candidate.id,
                    BookingRequest.status.in_(
                        [BookingStatus.CONFIRMATION_PENDING, BookingStatus.CONFIRMED]
                    ),
                    BookingRequest.start_date < candidate.end_date,
                    BookingRequest.end_date > candidate.start_date,
                )
                .first()
            )
            if not has_active_overlap:
                candidate.status = BookingStatus.CONFIRMATION_PENDING
                candidate.queue_position = None
                candidate.confirmation_deadline = now + timedelta(
                    hours=settings.BOOKING_CONFIRMATION_HOURS
                )
                promoted = candidate
                continue
        remaining.append(candidate)

    for idx, q_item in enumerate(remaining, start=1):
        q_item.queue_position = idx

    return promoted


def process_expired_bookings():
    """
    APScheduler Background Task:
    1. Scans for bookings in CONFIRMATION_PENDING past their confirmation deadline,
       using FOR UPDATE SKIP LOCKED so multiple workers do not double-process.
    2. Marks them as EXPIRED.
    3. Promotes the next eligible QUEUED booking via promote_next_in_queue.
    """
    db: Session = SessionLocal()
    now = datetime.now(timezone.utc)
    try:
        expired_bookings = (
            db.query(BookingRequest)
            .filter(
                BookingRequest.status == BookingStatus.CONFIRMATION_PENDING,
                BookingRequest.confirmation_deadline < now,
            )
            .with_for_update(skip_locked=True)
            .all()
        )

        for booking in expired_bookings:
            logger.info("Booking %s expired past deadline: %s", booking.id, booking.confirmation_deadline)
            booking.status = BookingStatus.EXPIRED
            booking.queue_position = None
            promote_next_in_queue(db, booking, now=now)

        db.commit()
    except Exception as e:
        logger.error("Error in APScheduler process_expired_bookings: %s", e)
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
