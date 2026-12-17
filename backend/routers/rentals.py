import logging
from typing import List, Optional
from datetime import datetime, date, time, timezone
from fastapi import APIRouter, Depends, HTTPException, status, Query
from sqlalchemy.orm import Session
from sqlalchemy import or_, and_, func, text
from backend.database import get_db
from backend.models import (
    User,
    UserRole,
    EquipmentListing,
    RentalRecord,
    RentalPayment,
    RentalQueue,
    Equipment,
    Notification,
    Order,
)
from backend.schemas import (
    EquipmentListingCreate,
    EquipmentListingUpdate,
    EquipmentListingResponse,
    RentalRecordCreate,
    RentalRecordUpdateStatus,
    RentalRecordResponse,
    RentalPaymentCreate,
    RentalPaymentResponse,
    RentalQueueCreate,
    RentalQueueResponse,
    AvailabilityCheckResponse,
    FarmerDashboardStatsResponse,
    OwnerDashboardStatsResponse,
)
from backend.auth import get_current_user
from backend.locking import lock_row
from backend.config import settings
from decimal import Decimal
import uuid
from pydantic import BaseModel, Field
from backend.gateway import create_gateway_order, verify_gateway_payment
from backend.rental_time import window, billing_duration, peak_reserved

logger = logging.getLogger(__name__)
def create_notification(db: Session, user_id: int, title: str, message: str, type: str, link: Optional[str] = None):
    try:
        notif = Notification(user_id=user_id, title=title, message=message, type=type, link=link)
        db.add(notif)
    except Exception as e:
        logger.warning(f"Failed to create notification: {e}")


router = APIRouter(prefix="/api/rentals", tags=["4-Table Agricultural Equipment Rental Module"])


# --------------------------------------------------------------------
# HELPER: Compute dynamic availability
# --------------------------------------------------------------------
def describe_window(start, end, start_time=None, end_time=None):
    if start_time is not None and end_time is not None:
        return f"{start} {start_time:%H:%M} to {end} {end_time:%H:%M} IST"
    return f"{start} to {end}"


def validate_window(unit, start, end, start_time=None, end_time=None):
    try:
        return billing_duration(unit, start, end, start_time, end_time)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


def compute_available_quantity(
    db: Session,
    listing_id: int,
    start_date: date,
    end_date: date,
    start_time: Optional[time] = None,
    end_time: Optional[time] = None,
) -> int:
    listing = db.query(EquipmentListing).filter(EquipmentListing.listing_id == listing_id).first()
    if not listing or listing.listing_status != "active":
        return 0
    try:
        requested = window(start_date, end_date, start_time, end_time)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    reservations = []
    for rental in db.query(RentalRecord).filter(
        RentalRecord.listing_id == listing_id,
        RentalRecord.rental_status.in_(["approved", "active"]),
        RentalRecord.rental_start_date <= end_date,
        RentalRecord.rental_end_date >= start_date,
    ).all():
        first, last = window(rental.rental_start_date, rental.rental_end_date,
                             rental.rental_start_time, rental.rental_end_time)
        reservations.append((first, last, rental.quantity_rented))
    return max(0, listing.total_quantity - peak_reserved(requested, reservations))


def process_queue_notifications(db: Session, listing_id: int):
    """
    Checks waiting queue entries for this listing and marks the first eligible
    farmer whose requested dates and quantity fit into the available quantity.
    """
    db.flush()
    waiting_entries = (
        db.query(RentalQueue)
        .filter(
            RentalQueue.listing_id == listing_id,
            RentalQueue.queue_status == "waiting",
        )
        .order_by(RentalQueue.queue_position.asc(), RentalQueue.created_at.asc())
        .all()
    )

    for entry in waiting_entries:
        avail = compute_available_quantity(
            db, listing_id, entry.requested_start_date, entry.requested_end_date,
            entry.requested_start_time, entry.requested_end_time
        )
        if avail >= entry.requested_quantity:
            entry.queue_status = "notified"
            listing = db.query(EquipmentListing).filter(EquipmentListing.listing_id == listing_id).first()
            eq_name = listing.equipment_name if listing else "Machinery"
            create_notification(
                db,
                user_id=entry.farmer_id,
                title="Machinery Available! (Queue Alert)",
                message=f"A unit of {eq_name} is now available for your requested dates ({describe_window(entry.requested_start_date, entry.requested_end_date, entry.requested_start_time, entry.requested_end_time)}). Claim your reservation now!",
                type="QUEUE_NOTIFIED",
                link="/bookings",
            )
            db.flush()
            logger.info(
                f"[Queue] Farmer {entry.farmer_id} notified for listing {listing_id}."
            )
            break
    renumber_rental_queue(db, listing_id)


def renumber_rental_queue(db, listing_id):
    db.flush()
    entries = db.query(RentalQueue).filter(RentalQueue.listing_id == listing_id, RentalQueue.queue_status == "waiting").order_by(RentalQueue.created_at, RentalQueue.queue_id).all()
    for i, entry in enumerate(entries, 1):
        entry.queue_position = i


# ====================================================================
# MODULE 1: EQUIPMENT LISTINGS
# ====================================================================

@router.get("/listings", response_model=List[EquipmentListingResponse])
def get_equipment_listings(
    category: Optional[str] = None,
    location: Optional[str] = None,
    search: Optional[str] = None,
    min_price: Optional[float] = None,
    max_price: Optional[float] = None,
    start_date: Optional[date] = None,
    end_date: Optional[date] = None,
    db: Session = Depends(get_db),
):
    query = db.query(EquipmentListing).filter(EquipmentListing.listing_status == "active")

    if min_price is not None:
        query = query.filter(EquipmentListing.price_per_day >= min_price)
    if max_price is not None:
        query = query.filter(EquipmentListing.price_per_day <= max_price)

    if category and category != "ALL":
        query = query.filter(EquipmentListing.category.ilike(f"%{category.strip()}%"))

    if location:
        query = query.filter(EquipmentListing.location.ilike(f"%{location.strip()}%"))

    if search:
        s = f"%{search.strip()}%"
        query = query.filter(
            or_(
                EquipmentListing.equipment_name.ilike(s),
                EquipmentListing.description.ilike(s),
                EquipmentListing.specifications.ilike(s),
                EquipmentListing.location.ilike(s),
            )
        )

    listings = query.order_by(EquipmentListing.created_at.desc()).all()
    results = []
    
    check_start = start_date or date.today()
    check_end = end_date or date.today()

    for item in listings:
        resp = EquipmentListingResponse.model_validate(item)
        resp.owner_name = item.owner.name if item.owner else "Machinery Owner"
        resp.owner_phone = item.owner.phone if item.owner else None
        resp.available_quantity = compute_available_quantity(
            db, item.listing_id, check_start, check_end
        )
        results.append(resp)

    return results


@router.get("/listings/{listing_id}", response_model=EquipmentListingResponse)
def get_listing_detail(
    listing_id: int,
    start_date: Optional[date] = None,
    end_date: Optional[date] = None,
    db: Session = Depends(get_db),
):
    item = db.query(EquipmentListing).filter(EquipmentListing.listing_id == listing_id).first()
    if not item:
        raise HTTPException(status_code=404, detail="Equipment listing not found.")

    check_start = start_date or date.today()
    check_end = end_date or date.today()

    resp = EquipmentListingResponse.model_validate(item)
    resp.owner_name = item.owner.name if item.owner else "Machinery Owner"
    resp.owner_phone = item.owner.phone if item.owner else None
    resp.available_quantity = compute_available_quantity(
        db, item.listing_id, check_start, check_end
    )
    return resp


@router.post("/listings", response_model=EquipmentListingResponse, status_code=status.HTTP_201_CREATED)
def create_equipment_listing(
    payload: EquipmentListingCreate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if payload.total_quantity <= 0:
        raise HTTPException(status_code=400, detail="Total quantity must be greater than 0.")
    if payload.price_per_day < 0:
        raise HTTPException(status_code=400, detail="Price per day cannot be negative.")

    # Auto-generate rental_id (e.g. R015) if not provided
    rental_id = payload.rental_id
    if not rental_id:
        rental_id = "R-" + uuid.uuid4().hex[:16]

    new_listing = EquipmentListing(
        owner_id=current_user.id,
        equipment_name=payload.equipment_name,
        category=payload.category,
        description=payload.description or "",
        specifications=payload.specifications or "",
        price_per_day=payload.price_per_day,
        rate_unit=payload.rate_unit,
        total_quantity=payload.total_quantity,
        location=payload.location or current_user.location,
        listing_status=payload.listing_status or "active",
        image_url=payload.image_url or "/assets/images/mahindra_red_tractor_1791501058296.jpg",
        rental_id=rental_id,
    )
    db.add(new_listing)
    current_user.is_equipment_owner = True
    db.commit()
    db.refresh(new_listing)

    resp = EquipmentListingResponse.model_validate(new_listing)
    resp.owner_name = current_user.name
    resp.owner_phone = current_user.phone
    resp.available_quantity = new_listing.total_quantity
    return resp


@router.put("/listings/{listing_id}", response_model=EquipmentListingResponse)
def update_equipment_listing(
    listing_id: int,
    payload: EquipmentListingUpdate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    item = lock_row(db, EquipmentListing, EquipmentListing.listing_id, listing_id)
    if not item:
        raise HTTPException(status_code=404, detail="Equipment listing not found.")

    if item.owner_id != current_user.id and current_user.role != UserRole.ADMIN:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Unauthorized: You can only edit your own equipment listings.",
        )

    if payload.rate_unit is not None and payload.rate_unit != item.rate_unit:
        if payload.price_per_day is None:
            raise HTTPException(400, "Provide the new rate when changing billing units.")
        outstanding = db.query(RentalRecord).filter(
            RentalRecord.listing_id == listing_id,
            RentalRecord.rental_status.in_(["pending", "approved", "active"]),
        ).first()
        queued = db.query(RentalQueue).filter(
            RentalQueue.listing_id == listing_id,
            RentalQueue.queue_status.in_(["waiting", "notified"]),
        ).first()
        if outstanding or queued:
            raise HTTPException(409, "Resolve open rentals and waiting queue entries before changing the billing unit.")
    if payload.total_quantity is not None and payload.total_quantity < item.total_quantity:
        # Conservatively prevent capacity reductions while approved future reservations exist.
        if db.query(RentalRecord).filter(RentalRecord.listing_id == listing_id, RentalRecord.rental_status.in_(["approved", "active"]), RentalRecord.rental_end_date >= date.today()).first():
            raise HTTPException(status_code=409, detail="Cannot reduce quantity while reservations are active.")
    for field, val in payload.model_dump(exclude_unset=True).items():
        if val is not None:
            setattr(item, field, val)

    item.updated_at = datetime.now(timezone.utc)
    process_queue_notifications(db, listing_id)
    db.commit()
    db.refresh(item)

    resp = EquipmentListingResponse.model_validate(item)
    resp.owner_name = current_user.name
    resp.owner_phone = current_user.phone
    resp.available_quantity = compute_available_quantity(
        db, item.listing_id, date.today(), date.today()
    )
    return resp


@router.delete("/listings/{listing_id}")
def delete_or_deactivate_listing(
    listing_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    item = lock_row(db, EquipmentListing, EquipmentListing.listing_id, listing_id)
    if not item:
        raise HTTPException(status_code=404, detail="Equipment listing not found.")

    if item.owner_id != current_user.id and current_user.role != UserRole.ADMIN:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Unauthorized: You can only delete your own equipment listings.",
        )

    # Check for active or approved rentals
    active_rentals = (
        db.query(RentalRecord)
        .filter(
            RentalRecord.listing_id == listing_id,
            RentalRecord.rental_status.in_(["approved", "active"]),
            RentalRecord.rental_end_date >= date.today(),
        )
        .count()
    )

    if active_rentals > 0:
        # Safe deactivation policy
        item.listing_status = "deactivated"
        item.updated_at = datetime.now(timezone.utc)
        db.commit()
        return {
            "status": "deactivated",
            "message": f"Listing has {active_rentals} active/approved rental bookings. It has been safely deactivated from the public catalog instead of deleted.",
        }

    # Safe deactivation
    item.listing_status = "deactivated"
    item.updated_at = datetime.now(timezone.utc)
    db.commit()
    return {"status": "success", "message": "Equipment listing successfully deactivated."}


@router.get("/my-listings", response_model=List[EquipmentListingResponse])
def get_my_listings(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    listings = (
        db.query(EquipmentListing)
        .filter(EquipmentListing.owner_id == current_user.id)
        .order_by(EquipmentListing.created_at.desc())
        .all()
    )
    results = []
    for item in listings:
        resp = EquipmentListingResponse.model_validate(item)
        resp.owner_name = current_user.name
        resp.owner_phone = current_user.phone
        resp.available_quantity = compute_available_quantity(
            db, item.listing_id, date.today(), date.today()
        )
        results.append(resp)
    return results


# ====================================================================
# MODULE 2: AVAILABILITY CHECK
# ====================================================================

@router.get("/listings/{listing_id}/schedule")
def get_public_schedule(listing_id: int, db: Session = Depends(get_db)):
    listing = db.query(EquipmentListing).filter(EquipmentListing.listing_id == listing_id).first()
    if not listing:
        raise HTTPException(404, "Equipment listing not found.")
    records = db.query(RentalRecord).filter(
        RentalRecord.listing_id == listing_id,
        RentalRecord.rental_status.in_(["approved", "active"]),
        RentalRecord.rental_end_date >= date.today(),
    ).order_by(RentalRecord.rental_start_date).all()
    return [{"id": r.rental_id, "equipment_id": listing_id, "farmer_id": 0,
             "farmer_name": "Reserved", "start_date": r.rental_start_date,
             "end_date": r.rental_end_date, "start_time": r.rental_start_time,
             "end_time": r.rental_end_time, "created_at": r.created_at,
             "status": "CONFIRMED", "queue_position": 0} for r in records]


@router.get("/listings/{listing_id}/availability", response_model=AvailabilityCheckResponse)
def check_availability(
    listing_id: int,
    start_date: date = Query(..., description="Start date (YYYY-MM-DD)"),
    end_date: date = Query(..., description="End date (YYYY-MM-DD)"),
    start_time: Optional[time] = None,
    end_time: Optional[time] = None,
    db: Session = Depends(get_db),
):
    if end_date < start_date:
        raise HTTPException(status_code=400, detail="End date must be on or after start date.")

    listing = db.query(EquipmentListing).filter(EquipmentListing.listing_id == listing_id).first()
    if not listing:
        raise HTTPException(status_code=404, detail="Equipment listing not found.")

    validate_window(listing.rate_unit, start_date, end_date, start_time, end_time)
    avail = compute_available_quantity(db, listing_id, start_date, end_date, start_time, end_time)
    booked = listing.total_quantity - avail

    return AvailabilityCheckResponse(
        listing_id=listing_id,
        total_quantity=listing.total_quantity,
        booked_quantity=int(booked),
        available_quantity=avail,
        start_date=start_date,
        end_date=end_date,
    )


# ====================================================================
# MODULE 3: RENTAL RECORDS (REQUEST, APPROVAL, AVAILABILITY ENFORCEMENT)
# ====================================================================

@router.post("/records", response_model=RentalRecordResponse, status_code=status.HTTP_201_CREATED)
def request_rental(
    payload: RentalRecordCreate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if payload.rental_end_date < payload.rental_start_date:
        raise HTTPException(status_code=400, detail="Rental end date must be on or after start date.")

    if payload.quantity_rented <= 0:
        raise HTTPException(status_code=400, detail="Quantity rented must be greater than 0.")

    listing = lock_row(db, EquipmentListing, EquipmentListing.listing_id, payload.listing_id)
    if not listing:
        raise HTTPException(status_code=404, detail="Equipment listing not found.")

    if listing.listing_status != "active":
        raise HTTPException(status_code=400, detail="This equipment listing is currently inactive.")

    if listing.owner_id == current_user.id:
        raise HTTPException(status_code=400, detail="You cannot rent your own listing.")
    duration = validate_window(listing.rate_unit, payload.rental_start_date, payload.rental_end_date,
                               payload.rental_start_time, payload.rental_end_time)
    available_qty = compute_available_quantity(db, payload.listing_id, payload.rental_start_date, payload.rental_end_date,
                                              payload.rental_start_time, payload.rental_end_time)

    if payload.quantity_rented > available_qty:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                f"Requested quantity ({payload.quantity_rented}) exceeds available quantity ({available_qty}) "
                f"for the selected dates ({describe_window(payload.rental_start_date, payload.rental_end_date, payload.rental_start_time, payload.rental_end_time)}). "
                f"You can join the waiting queue for this equipment."
            ),
        )

    # Compute duration and total amount
    total_amount = listing.price_per_day * duration * payload.quantity_rented
    if total_amount > Decimal("99999999.99"):
        raise HTTPException(status_code=400, detail="Rental total exceeds the supported amount.")

    new_rental = RentalRecord(
        listing_id=payload.listing_id,
        farmer_id=current_user.id,
        quantity_rented=payload.quantity_rented,
        rental_start_date=payload.rental_start_date,
        rental_end_date=payload.rental_end_date,
        rental_start_time=payload.rental_start_time,
        rental_end_time=payload.rental_end_time,
        rate_unit=listing.rate_unit,
        rental_status="pending",
        total_amount=total_amount,
    )
    db.add(new_rental)
    db.query(RentalQueue).filter(RentalQueue.listing_id == payload.listing_id, RentalQueue.farmer_id == current_user.id, RentalQueue.queue_status.in_(["waiting", "notified"]), RentalQueue.requested_start_date == payload.rental_start_date, RentalQueue.requested_end_date == payload.rental_end_date, RentalQueue.requested_start_time == payload.rental_start_time, RentalQueue.requested_end_time == payload.rental_end_time).update({RentalQueue.queue_status: "claimed"}, synchronize_session=False)
    renumber_rental_queue(db, listing.listing_id)
    create_notification(
        db,
        user_id=listing.owner_id,
        title="New Rental Request",
        message=f"Farmer {current_user.name} submitted a rental request for {payload.quantity_rented} unit(s) of {listing.equipment_name} ({describe_window(payload.rental_start_date, payload.rental_end_date, payload.rental_start_time, payload.rental_end_time)}).",
        type="RENTAL_REQUEST",
        link="/owner/bookings",
    )
    db.commit()
    db.refresh(new_rental)

    resp = RentalRecordResponse.model_validate(new_rental)
    resp.farmer_name = current_user.name
    resp.farmer_phone = current_user.phone
    resp.equipment_name = listing.equipment_name
    resp.location = listing.location
    return resp


@router.get("/my-rentals", response_model=List[RentalRecordResponse])
def get_my_rentals(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    records = (
        db.query(RentalRecord)
        .filter(RentalRecord.farmer_id == current_user.id)
        .order_by(RentalRecord.created_at.desc())
        .all()
    )
    results = []
    for r in records:
        resp = RentalRecordResponse.model_validate(r)
        resp.farmer_name = current_user.name
        resp.farmer_phone = current_user.phone
        resp.equipment_name = r.listing.equipment_name if r.listing else "Machinery"
        resp.location = r.listing.location if r.listing else ""
        results.append(resp)
    return results


@router.get("/owner-requests", response_model=List[RentalRecordResponse])
def get_owner_rental_requests(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    records = (
        db.query(RentalRecord)
        .join(EquipmentListing, RentalRecord.listing_id == EquipmentListing.listing_id)
        .filter(EquipmentListing.owner_id == current_user.id)
        .order_by(RentalRecord.created_at.desc())
        .all()
    )
    results = []
    for r in records:
        resp = RentalRecordResponse.model_validate(r)
        resp.farmer_name = r.farmer.name if r.farmer else "Farmer"
        resp.farmer_phone = r.farmer.phone if r.farmer else ""
        resp.equipment_name = r.listing.equipment_name if r.listing else "Machinery"
        resp.location = r.listing.location if r.listing else ""
        results.append(resp)
    return results


@router.patch("/records/{rental_id}/status", response_model=RentalRecordResponse)
def update_rental_status(
    rental_id: int,
    payload: RentalRecordUpdateStatus,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    rental = db.query(RentalRecord).filter(RentalRecord.rental_id == rental_id).first()
    if not rental:
        raise HTTPException(status_code=404, detail="Rental record not found.")

    listing = lock_row(db, EquipmentListing, EquipmentListing.listing_id, rental.listing_id)
    if not listing:
        raise HTTPException(status_code=404, detail="Associated equipment listing not found.")
    # Serialize status changes with payments, which also lock this rental row.
    rental = lock_row(db, RentalRecord, RentalRecord.rental_id, rental_id)
    if not rental:
        raise HTTPException(status_code=404, detail="Rental record not found.")

    is_owner = listing.owner_id == current_user.id
    is_farmer = rental.farmer_id == current_user.id
    is_admin = current_user.role == UserRole.ADMIN

    new_status = payload.rental_status.lower()
    allowed_rental_transitions = {
        "pending": {"approved", "rejected", "cancelled"},
        "approved": {"active", "cancelled"},
        "active": {"completed", "cancelled"},
        "completed": set(),
        "cancelled": set(),
        "rejected": set(),
    }
    valid_statuses = set(allowed_rental_transitions.keys())
    if new_status not in valid_statuses:
        raise HTTPException(status_code=400, detail=f"Invalid rental status: {new_status}")

    current_status = (rental.rental_status or "").lower()
    if new_status not in allowed_rental_transitions.get(current_status, set()):
        raise HTTPException(
            status_code=400,
            detail=f"Invalid rental status transition from '{current_status}' to '{new_status}'.",
        )

    # Permission verification
    if new_status in ["approved", "rejected", "active", "completed"]:
        if not is_owner and not is_admin:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Only the machinery owner can approve, reject, activate, or complete rental requests.",
            )
        # When approving, verify stock has not been exhausted with row-level locking
        if new_status == "approved":
            avail = compute_available_quantity(
                db, rental.listing_id, rental.rental_start_date, rental.rental_end_date,
                rental.rental_start_time, rental.rental_end_time
            )
            if rental.quantity_rented > avail:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"Cannot approve: remaining available quantity ({avail}) is insufficient for requested quantity ({rental.quantity_rented}).",
                )
    elif new_status == "cancelled":
        if not is_farmer and not is_owner and not is_admin:
            raise HTTPException(status_code=403, detail="Unauthorized to cancel this rental.")

    if new_status == "cancelled" and rental.razorpay_order_id:
        raise HTTPException(409, "Reconcile the online payment before cancelling this rental.")
    if new_status == "cancelled" and is_admin and not is_farmer and not is_owner:
        if current_status not in {"pending", "approved"}:
            raise HTTPException(409, "An administrator cannot cancel a rental already in progress.")
        paid = db.query(RentalPayment).filter(
            RentalPayment.rental_id == rental.rental_id,
            RentalPayment.payment_status == "successful",
        ).first()
        if paid:
            raise HTTPException(409, "Reconcile the recorded payment before administrator cancellation.")
    rental.rental_status = new_status
    rental.updated_at = datetime.now(timezone.utc)

    # Issue status notifications
    if new_status == "approved":
        create_notification(
            db,
            user_id=rental.farmer_id,
            title="Rental Request Approved!",
            message=f"Your request for {listing.equipment_name} was approved by {current_user.name}.",
            type="RENTAL_APPROVED",
            link="/bookings",
        )
    elif new_status == "rejected":
        create_notification(
            db,
            user_id=rental.farmer_id,
            title="Rental Request Declined",
            message=f"Your request for {listing.equipment_name} was declined by the machinery owner.",
            type="RENTAL_REJECTED",
            link="/bookings",
        )
    elif new_status == "cancelled":
        if is_admin and not is_farmer and not is_owner:
            for user_id, link in [(rental.farmer_id, "/bookings"), (listing.owner_id, "/owner/bookings")]:
                create_notification(
                    db, user_id=user_id, title="Rental Cancelled by Administrator",
                    message=f"Rental #{rental.rental_id} for {listing.equipment_name} was cancelled by the administrator.",
                    type="RENTAL_CANCELLED", link=link,
                )
        elif current_user.id == rental.farmer_id:
            create_notification(
                db,
                user_id=listing.owner_id,
                title="Rental Cancelled by Farmer",
                message=f"Rental #{rental.rental_id} for {listing.equipment_name} was cancelled by {current_user.name}.",
                type="RENTAL_CANCELLED",
                link="/owner/bookings",
            )
        else:
            create_notification(
                db,
                user_id=rental.farmer_id,
                title="Rental Cancelled by Owner",
                message=f"Rental #{rental.rental_id} for {listing.equipment_name} was cancelled.",
                type="RENTAL_CANCELLED",
                link="/bookings",
            )
    elif new_status == "completed":
        create_notification(
            db,
            user_id=rental.farmer_id,
            title="Rental Completed",
            message=f"Rental #{rental.rental_id} for {listing.equipment_name} marked as completed. Thank you for using Krishisetu!",
            type="RENTAL_COMPLETED",
            link="/bookings",
        )

    if new_status in ["completed", "cancelled", "rejected"]:
        process_queue_notifications(db, rental.listing_id)
    db.commit()
    db.refresh(rental)

    resp = RentalRecordResponse.model_validate(rental)
    resp.farmer_name = rental.farmer.name if rental.farmer else "Farmer"
    resp.farmer_phone = rental.farmer.phone if rental.farmer else ""
    resp.equipment_name = listing.equipment_name
    resp.location = listing.location
    return resp


# ====================================================================
# MODULE 4: RENTAL PAYMENTS
# ====================================================================

@router.post("/payments", response_model=RentalPaymentResponse, status_code=status.HTTP_201_CREATED)
def record_rental_payment(
    payload: RentalPaymentCreate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    rental = lock_row(db, RentalRecord, RentalRecord.rental_id, payload.rental_id)
    if not rental:
        raise HTTPException(status_code=404, detail="Rental record not found.")

    listing = db.query(EquipmentListing).filter(EquipmentListing.listing_id == rental.listing_id).first()

    # Only farmer who rented it, or owner, or admin can record payment
    if (
        rental.farmer_id != current_user.id
        and (not listing or listing.owner_id != current_user.id)
        and current_user.role != UserRole.ADMIN
    ):
        raise HTTPException(status_code=403, detail="Unauthorized to record payment for this rental.")

    if payload.amount <= 0:
        raise HTTPException(status_code=400, detail="Payment amount must be greater than 0.")

    if float(payload.amount) > float(rental.total_amount):
        raise HTTPException(
            status_code=400,
            detail=f"Payment amount ({payload.amount}) exceeds total rental amount ({rental.total_amount}).",
        )

    if rental.rental_status not in {"approved", "active", "completed"}:
        raise HTTPException(status_code=400, detail="Rental must be approved before recording payment.")
    if payload.payment_method.upper() not in {"CASH", "CASH_ON_DELIVERY"}:
        raise HTTPException(status_code=400, detail="Online payment must use the verified gateway endpoint.")
    if not listing or (current_user.id != listing.owner_id and current_user.role != UserRole.ADMIN):
        raise HTTPException(status_code=403, detail="Only the owner can confirm receipt of cash.")
    if rental.razorpay_order_id:
        raise HTTPException(409, "An online payment session exists; reconcile it before confirming cash.")
    paid = db.query(func.coalesce(func.sum(RentalPayment.amount), 0)).filter(
        RentalPayment.rental_id == rental.rental_id, RentalPayment.payment_status == "successful"
    ).scalar()
    if Decimal(str(payload.amount)) > rental.total_amount - paid:
        raise HTTPException(status_code=400, detail="Payment exceeds outstanding balance.")
    status_val = (payload.payment_status or "successful").lower()
    if status_val not in {"successful", "failed", "pending"}:
        raise HTTPException(status_code=400, detail="Payment status must be 'successful', 'failed', or 'pending'.")

    tx_ref = payload.transaction_reference or f"TXN-RENT-{payload.rental_id}-{uuid.uuid4().hex}"

    # Duplicate transaction reference prevention
    existing_txn = db.query(RentalPayment).filter(RentalPayment.transaction_reference == tx_ref).first()
    if existing_txn:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Duplicate transaction reference '{tx_ref}'. A payment with this reference already exists.",
        )

    new_payment = RentalPayment(
        rental_id=payload.rental_id,
        amount=payload.amount,
        payment_method=payload.payment_method.upper(),
        payment_status=status_val,
        transaction_reference=tx_ref,
        payment_date=datetime.now(timezone.utc),
    )
    db.add(new_payment)

    # Notifications
    if status_val == "successful":
        create_notification(
            db,
            user_id=rental.farmer_id,
            title="Rent Payment Confirmed",
            message=f"Your payment of ₹{payload.amount} for {listing.equipment_name if listing else 'equipment'} was recorded.",
            type="PAYMENT_RECEIVED",
            link="/bookings",
        )
        if listing:
            create_notification(
                db,
                user_id=listing.owner_id,
                title="Rent Payment Received",
                message=f"Received payment of ₹{payload.amount} from {rental.farmer.name if rental.farmer else 'Farmer'} for rental #{rental.rental_id}.",
                type="PAYMENT_RECEIVED",
                link="/owner/bookings",
            )
    elif status_val == "failed":
        create_notification(
            db,
            user_id=rental.farmer_id,
            title="Payment Failed",
            message=f"Payment attempt of ₹{payload.amount} for rental #{rental.rental_id} failed.",
            type="PAYMENT_FAILED",
            link="/bookings",
        )

    db.commit()
    db.refresh(new_payment)

    return RentalPaymentResponse.model_validate(new_payment)


class RentalGatewayVerify(BaseModel):
    razorpay_order_id: str = Field(min_length=1, max_length=255)
    razorpay_payment_id: str = Field(min_length=1, max_length=255)
    razorpay_signature: str = Field(min_length=1, max_length=255)


def _outstanding(db, rental):
    paid = db.query(func.coalesce(func.sum(RentalPayment.amount), 0)).filter(
        RentalPayment.rental_id == rental.rental_id,
        RentalPayment.payment_status == "successful",
    ).scalar()
    return max(Decimal("0"), rental.total_amount - paid)


@router.post("/records/{rental_id}/payment-order")
def create_rental_gateway_order(rental_id: int, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    rental = lock_row(db, RentalRecord, RentalRecord.rental_id, rental_id)
    if not rental:
        raise HTTPException(404, "Rental not found.")
    if rental.farmer_id != current_user.id:
        raise HTTPException(403, "Only the renter may initiate online payment.")
    if rental.rental_status not in {"approved", "active", "completed"}:
        raise HTTPException(400, "Rental is not payable.")
    amount = int(_outstanding(db, rental) * 100)
    if amount <= 0:
        raise HTTPException(400, "Rental is already paid.")
    if not rental.razorpay_order_id:
        gateway_order = create_gateway_order(amount, f"rental-{rental_id}")
        rental.razorpay_order_id = gateway_order["id"]
        rental.razorpay_amount = amount
        db.commit()
    return {"id": rental.razorpay_order_id, "amount": rental.razorpay_amount,
            "currency": "INR", "key_id": settings.RAZORPAY_KEY_ID or "demo_key"}


@router.post("/records/{rental_id}/verify-payment", response_model=RentalPaymentResponse)
def verify_rental_gateway_payment(rental_id: int, payload: RentalGatewayVerify,
                                  current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    rental = lock_row(db, RentalRecord, RentalRecord.rental_id, rental_id)
    if not rental:
        raise HTTPException(404, "Rental not found.")
    if rental.farmer_id != current_user.id:
        raise HTTPException(403, "Not authorized to verify payment.")
    if not rental.razorpay_order_id or rental.razorpay_order_id != payload.razorpay_order_id:
        raise HTTPException(400, "Payment order does not match this rental.")
    verify_gateway_payment(payload.razorpay_order_id, payload.razorpay_payment_id,
                           payload.razorpay_signature, rental.razorpay_amount)
    existing = db.query(RentalPayment).filter(RentalPayment.transaction_reference == payload.razorpay_payment_id).first()
    if existing:
        if existing.rental_id == rental_id:
            return existing
        raise HTTPException(409, "Payment already linked to another rental.")
    amount = Decimal(rental.razorpay_amount) / 100
    if amount > _outstanding(db, rental):
        raise HTTPException(409, "Payment exceeds outstanding balance; contact support.")
    payment = RentalPayment(rental_id=rental_id, amount=amount, payment_method="RAZORPAY",
                            payment_status="successful", transaction_reference=payload.razorpay_payment_id,
                            payment_date=datetime.now(timezone.utc))
    db.add(payment)
    create_notification(db, rental.farmer_id, "Rental payment confirmed", f"Payment for rental #{rental_id} verified.", "PAYMENT_RECEIVED", "/bookings")
    db.commit()
    db.refresh(payment)
    return payment


@router.get("/records/{rental_id}/payments", response_model=List[RentalPaymentResponse])
def get_rental_payments(
    rental_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    rental = db.query(RentalRecord).filter(RentalRecord.rental_id == rental_id).first()
    if not rental:
        raise HTTPException(status_code=404, detail="Rental record not found.")

    listing = db.query(EquipmentListing).filter(EquipmentListing.listing_id == rental.listing_id).first()

    # RLS & Privacy check: Only the farmer who rented or the machine owner can view payment records
    is_farmer = rental.farmer_id == current_user.id
    is_owner = listing and listing.owner_id == current_user.id
    is_admin = current_user.role == UserRole.ADMIN

    if not is_farmer and not is_owner and not is_admin:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Forbidden: You cannot view payment records belonging to another farmer's rental.",
        )

    payments = (
        db.query(RentalPayment)
        .filter(RentalPayment.rental_id == rental_id)
        .order_by(RentalPayment.created_at.desc())
        .all()
    )
    return [RentalPaymentResponse.model_validate(p) for p in payments]


# ====================================================================
# MODULE 5: RENTAL QUEUE (WAITING LIST, PRIORITY, NOTIFICATIONS)
# ====================================================================

@router.post("/queue", response_model=RentalQueueResponse, status_code=status.HTTP_201_CREATED)
def join_rental_queue(
    payload: RentalQueueCreate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if payload.requested_end_date < payload.requested_start_date:
        raise HTTPException(status_code=400, detail="Requested end date must be on or after start date.")

    if payload.requested_quantity <= 0:
        raise HTTPException(status_code=400, detail="Requested quantity must be greater than 0.")

    listing = lock_row(db, EquipmentListing, EquipmentListing.listing_id, payload.listing_id)
    if not listing or listing.listing_status != "active":
        raise HTTPException(status_code=404, detail="Active equipment listing not found.")
    if payload.requested_quantity > listing.total_quantity or listing.owner_id == current_user.id:
        raise HTTPException(status_code=400, detail="Invalid quantity or own listing.")

    validate_window(listing.rate_unit, payload.requested_start_date, payload.requested_end_date,
                    payload.requested_start_time, payload.requested_end_time)

    # Prevent duplicate active queue entries
    existing_queue = (
        db.query(RentalQueue)
        .filter(
            RentalQueue.listing_id == payload.listing_id,
            RentalQueue.farmer_id == current_user.id,
            RentalQueue.queue_status.in_(["waiting", "notified"]),
        )
        .first()
    )
    if existing_queue:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"You are already in the waiting queue for this equipment at position #{existing_queue.queue_position}.",
        )

    # Next queue position
    current_max_pos = (
        db.query(func.coalesce(func.max(RentalQueue.queue_position), 0))
        .filter(
            RentalQueue.listing_id == payload.listing_id,
            RentalQueue.queue_status == "waiting",
        )
        .scalar()
    )

    new_queue = RentalQueue(
        listing_id=payload.listing_id,
        farmer_id=current_user.id,
        requested_quantity=payload.requested_quantity,
        requested_start_date=payload.requested_start_date,
        requested_end_date=payload.requested_end_date,
        requested_start_time=payload.requested_start_time,
        requested_end_time=payload.requested_end_time,
        rate_unit=listing.rate_unit,
        queue_position=int(current_max_pos) + 1,
        queue_status="waiting",
    )
    db.add(new_queue)
    db.commit()
    db.refresh(new_queue)

    resp = RentalQueueResponse.model_validate(new_queue)
    resp.farmer_name = current_user.name
    resp.equipment_name = listing.equipment_name
    return resp


@router.get("/my-queue", response_model=List[RentalQueueResponse])
def get_my_queue_entries(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    entries = (
        db.query(RentalQueue)
        .filter(
            RentalQueue.farmer_id == current_user.id,
            RentalQueue.queue_status.in_(["waiting", "notified"]),
        )
        .order_by(RentalQueue.created_at.desc())
        .all()
    )
    results = []
    for e in entries:
        resp = RentalQueueResponse.model_validate(e)
        resp.farmer_name = current_user.name
        resp.equipment_name = e.listing.equipment_name if e.listing else "Machinery"
        results.append(resp)
    return results


@router.delete("/queue/{queue_id}")
def leave_rental_queue(
    queue_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    entry = db.query(RentalQueue).filter(RentalQueue.queue_id == queue_id).first()
    if not entry:
        raise HTTPException(status_code=404, detail="Queue entry not found.")

    if entry.farmer_id != current_user.id and current_user.role != UserRole.ADMIN:
        raise HTTPException(status_code=403, detail="Unauthorized to leave this queue.")

    listing_id = entry.listing_id
    lock_row(db, EquipmentListing, EquipmentListing.listing_id, listing_id)
    db.refresh(entry)
    if entry.queue_status not in {"waiting", "notified"}:
        raise HTTPException(status_code=400, detail="Queue entry is no longer active.")
    entry.queue_status = "cancelled"
    if current_user.role == UserRole.ADMIN and entry.farmer_id != current_user.id:
        create_notification(
            db, user_id=entry.farmer_id, title="Queue Entry Cancelled by Administrator",
            message=f"Your waiting-list entry #{entry.queue_id} for {entry.listing.equipment_name} was cancelled by the administrator.",
            type="QUEUE_CANCELLED", link="/bookings",
        )
    renumber_rental_queue(db, listing_id)
    process_queue_notifications(db, listing_id)
    db.commit()

    return {"status": "success", "message": "Successfully left the waiting queue."}


@router.get("/listings/{listing_id}/queue", response_model=List[RentalQueueResponse])
def get_listing_queue(
    listing_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    listing = db.query(EquipmentListing).filter(EquipmentListing.listing_id == listing_id).first()
    if not listing:
        raise HTTPException(status_code=404, detail="Equipment listing not found.")

    if listing.owner_id != current_user.id and current_user.role != UserRole.ADMIN:
        raise HTTPException(status_code=403, detail="Unauthorized to view queue for this machinery.")

    entries = (
        db.query(RentalQueue)
        .filter(
            RentalQueue.listing_id == listing_id,
            RentalQueue.queue_status == "waiting",
        )
        .order_by(RentalQueue.queue_position.asc())
        .all()
    )
    results = []
    for e in entries:
        resp = RentalQueueResponse.model_validate(e)
        resp.farmer_name = e.farmer.name if e.farmer else "Farmer"
        resp.equipment_name = listing.equipment_name
        results.append(resp)
    return results

# ====================================================================
# MODULE 6: DASHBOARD AGGREGATE METRICS FROM SUPABASE
# ====================================================================

@router.get("/dashboard/farmer", response_model=FarmerDashboardStatsResponse)
def get_farmer_dashboard_stats(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    active_rentals = db.query(RentalRecord).filter(
        RentalRecord.farmer_id == current_user.id,
        RentalRecord.rental_status.in_(["pending", "approved", "active"])
    ).count()

    completed_rentals = db.query(RentalRecord).filter(
        RentalRecord.farmer_id == current_user.id,
        RentalRecord.rental_status == "completed"
    ).count()

    waiting_queue = db.query(RentalQueue).filter(
        RentalQueue.farmer_id == current_user.id,
        RentalQueue.queue_status == "waiting"
    ).count()

    notified_queue = db.query(RentalQueue).filter(
        RentalQueue.farmer_id == current_user.id,
        RentalQueue.queue_status == "notified"
    ).count()

    total_orders = db.query(Order).filter(
        Order.farmer_id == current_user.id
    ).count()

    rental_spent = db.query(func.coalesce(func.sum(RentalPayment.amount), 0)).join(
        RentalRecord, RentalPayment.rental_id == RentalRecord.rental_id
    ).filter(
        RentalRecord.farmer_id == current_user.id,
        RentalPayment.payment_status == "successful"
    ).scalar()

    mkt_spent = db.query(func.coalesce(func.sum(Order.total_amount), 0)).filter(
        Order.farmer_id == current_user.id
    ).scalar()

    return FarmerDashboardStatsResponse(
        active_rentals_count=active_rentals,
        completed_rentals_count=completed_rentals,
        waiting_queue_count=waiting_queue,
        notified_queue_count=notified_queue,
        total_orders_count=total_orders,
        total_rental_spent=float(rental_spent or 0.0),
        total_marketplace_spent=float(mkt_spent or 0.0),
    )


@router.get("/dashboard/owner", response_model=OwnerDashboardStatsResponse)
def get_owner_dashboard_stats(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    total_listings = db.query(EquipmentListing).filter(
        EquipmentListing.owner_id == current_user.id,
        EquipmentListing.listing_status != "deactivated"
    ).count()

    pending_requests = db.query(RentalRecord).join(
        EquipmentListing, RentalRecord.listing_id == EquipmentListing.listing_id
    ).filter(
        EquipmentListing.owner_id == current_user.id,
        RentalRecord.rental_status == "pending"
    ).count()

    active_rentals = db.query(RentalRecord).join(
        EquipmentListing, RentalRecord.listing_id == EquipmentListing.listing_id
    ).filter(
        EquipmentListing.owner_id == current_user.id,
        RentalRecord.rental_status.in_(["approved", "active"])
    ).count()

    completed_rentals = db.query(RentalRecord).join(
        EquipmentListing, RentalRecord.listing_id == EquipmentListing.listing_id
    ).filter(
        EquipmentListing.owner_id == current_user.id,
        RentalRecord.rental_status == "completed"
    ).count()

    earnings = db.query(func.coalesce(func.sum(RentalPayment.amount), 0)).join(
        RentalRecord, RentalPayment.rental_id == RentalRecord.rental_id
    ).join(
        EquipmentListing, RentalRecord.listing_id == EquipmentListing.listing_id
    ).filter(
        EquipmentListing.owner_id == current_user.id,
        RentalPayment.payment_status == "successful"
    ).scalar()

    waiting_queue = db.query(RentalQueue).join(
        EquipmentListing, RentalQueue.listing_id == EquipmentListing.listing_id
    ).filter(
        EquipmentListing.owner_id == current_user.id,
        RentalQueue.queue_status == "waiting"
    ).count()

    return OwnerDashboardStatsResponse(
        total_listings_count=total_listings,
        pending_requests_count=pending_requests,
        active_rentals_count=active_rentals,
        completed_rentals_count=completed_rentals,
        total_rental_earnings=float(earnings or 0.0),
        waiting_queue_count=waiting_queue,
    )
