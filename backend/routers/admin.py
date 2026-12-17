from typing import List
from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session, joinedload
from sqlalchemy import func
from backend.database import get_db
from backend.models import (
    User, Product, EquipmentListing, Order, BookingRequest, UserRole, OrderStatus,
    RentalRecord, RentalQueue, RentalPayment,
)
from backend.schemas import (
    UserResponse, OrderResponse, BookingResponse, AdminStatsResponse,
    RentalRecordResponse, RentalQueueResponse, AdminRentalRecordResponse,
    AdminRentalQueueResponse, AdminRentalActivityResponse,
)
from backend.auth import require_roles
from backend.routers.bookings import format_booking_response
from backend.routers.orders import format_order_response

router = APIRouter(prefix="/api/admin", tags=["Admin Governance"])

@router.get("/stats", response_model=AdminStatsResponse)
def get_admin_stats(
    current_user: User = Depends(require_roles([UserRole.ADMIN])),
    db: Session = Depends(get_db),
):
    total_users = db.query(User).count()
    total_farmers = db.query(User).filter(User.role == UserRole.FARMER).count()
    total_vendors = db.query(User).filter(User.role == UserRole.VENDOR).count()
    total_equipment_owners = db.query(User).filter(User.is_equipment_owner == True).count()
    total_equipment = db.query(EquipmentListing).count()
    total_products = db.query(Product).count()
    total_orders = db.query(Order).count()
    total_bookings = db.query(RentalRecord).count()
    pending_rental_requests = db.query(RentalRecord).filter(RentalRecord.rental_status == "pending").count()
    active_queue_entries = db.query(RentalQueue).filter(RentalQueue.queue_status.in_(["waiting", "notified"])).count()
    completed_rentals = db.query(RentalRecord).filter(RentalRecord.rental_status == "completed").count()

    revenue_query = db.query(func.sum(Order.total_amount)).filter(Order.razorpay_payment_id.is_not(None), Order.status != OrderStatus.CANCELLED).scalar()
    total_revenue = float(revenue_query or 0.0)

    return {
        "total_users": total_users,
        "total_farmers": total_farmers,
        "total_vendors": total_vendors,
        "total_equipment_owners": total_equipment_owners,
        "total_equipment": total_equipment,
        "total_products": total_products,
        "total_orders": total_orders,
        "total_bookings": total_bookings,
        "pending_rental_requests": pending_rental_requests,
        "active_queue_entries": active_queue_entries,
        "completed_rentals": completed_rentals,
        "total_revenue": total_revenue,
    }

@router.get("/users", response_model=List[UserResponse])
def get_all_users(
    current_user: User = Depends(require_roles([UserRole.ADMIN])),
    db: Session = Depends(get_db),
):
    users = db.query(User).order_by(User.created_at.desc()).all()
    return [UserResponse.model_validate(u) for u in users]

@router.get("/orders", response_model=List[OrderResponse])
def get_all_orders(
    current_user: User = Depends(require_roles([UserRole.ADMIN])),
    db: Session = Depends(get_db),
):
    orders = db.query(Order).order_by(Order.created_at.desc()).all()
    results = []
    for o in orders:
        resp = OrderResponse.model_validate(o)
        if o.farmer:
            resp.farmer_name = o.farmer.name
        results.append(resp)
    return results

@router.get("/bookings", response_model=List[BookingResponse])
def get_all_bookings(
    current_user: User = Depends(require_roles([UserRole.ADMIN])),
    db: Session = Depends(get_db),
):
    bookings = _legacy_bookings(db)
    return [format_booking_response(b) for b in bookings]


def _legacy_bookings(db: Session):
    return db.query(BookingRequest).options(
        joinedload(BookingRequest.farmer), joinedload(BookingRequest.equipment)
    ).order_by(BookingRequest.created_at.desc(), BookingRequest.id.desc()).all()


@router.get("/rental-activity", response_model=AdminRentalActivityResponse)
def get_rental_activity(
    current_user: User = Depends(require_roles([UserRole.ADMIN])),
    db: Session = Depends(get_db),
):
    """Inspect the same persisted rental requests and queue entries used by both participants."""
    records = db.query(RentalRecord).options(
        joinedload(RentalRecord.farmer),
        joinedload(RentalRecord.listing).joinedload(EquipmentListing.owner),
    ).order_by(RentalRecord.created_at.desc(), RentalRecord.rental_id.desc()).all()

    # Only verified successful payments contribute to the displayed paid amount.
    paid_totals = dict(db.query(RentalPayment.rental_id, func.sum(RentalPayment.amount)).filter(
        RentalPayment.payment_status == "successful"
    ).group_by(RentalPayment.rental_id).all())

    rentals = []
    for record in records:
        listing = record.listing
        paid = float(paid_totals.get(record.rental_id, 0))
        rentals.append(AdminRentalRecordResponse(
            **RentalRecordResponse.model_validate(record).model_dump(),
            owner_id=listing.owner_id,
            owner_name=listing.owner_name,
            owner_phone=listing.owner_phone,
            equipment_reference=listing.rental_id,
            paid_amount=paid,
            can_cancel=record.rental_status in {"pending", "approved"} and not record.razorpay_order_id and paid == 0,
        ))

    entries = db.query(RentalQueue).options(
        joinedload(RentalQueue.farmer),
        joinedload(RentalQueue.listing).joinedload(EquipmentListing.owner),
    ).order_by(RentalQueue.listing_id, RentalQueue.queue_position, RentalQueue.created_at, RentalQueue.queue_id).all()

    queue = []
    for entry in entries:
        listing = entry.listing
        queue.append(AdminRentalQueueResponse(
            **RentalQueueResponse.model_validate(entry).model_dump(),
            owner_id=listing.owner_id,
            owner_name=listing.owner_name,
            owner_phone=listing.owner_phone,
            equipment_reference=listing.rental_id,
            farmer_phone=entry.farmer.phone if entry.farmer else None,
            location=listing.location,
        ))

    return AdminRentalActivityResponse(
        rentals=rentals,
        queue=queue,
        legacy_bookings=[format_booking_response(booking) for booking in _legacy_bookings(db)],
    )
