import hmac
import hashlib
import logging
from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from sqlalchemy.orm import Session
from backend.database import get_db
from backend.models import Order, OrderStatus, Notification, UserRole
from backend.schemas import PaymentVerifyRequest
from backend.auth import get_current_user
from backend.config import settings

logger = logging.getLogger("krishisetu.payments")
router = APIRouter(prefix="/api/payments", tags=["Razorpay Payments"])


class RazorpayOrderCreate(BaseModel):
    order_id: int


@router.post("/create-order")
def create_razorpay_order(
    payload: RazorpayOrderCreate,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    """
    Creates a Razorpay Order from a persisted Order's server-computed total_amount.
    """
    order = db.query(Order).filter(Order.id == payload.order_id).first()
    if not order:
        raise HTTPException(status_code=404, detail="Order not found")

    if order.farmer_id != current_user.id and current_user.role != UserRole.ADMIN:
        raise HTTPException(status_code=403, detail="Not authorized to pay for this order")

    if order.status != OrderStatus.PLACED or order.razorpay_payment_id:
        raise HTTPException(status_code=400, detail="Order is already paid or cannot be paid in its current state")

    amount_in_paise = int(round(float(order.total_amount) * 100))
    if amount_in_paise <= 0:
        raise HTTPException(status_code=400, detail="Order total amount must be positive")

    try:
        if not settings.RAZORPAY_KEY_ID or not settings.RAZORPAY_KEY_SECRET:
            raise RuntimeError("Razorpay credentials are not configured.")

        import razorpay
        client = razorpay.Client(auth=(settings.RAZORPAY_KEY_ID, settings.RAZORPAY_KEY_SECRET))
        client.set_app_details({"title": "Krishisetu Marketplace", "version": "1.0.0"})
        order_data = {
            "amount": amount_in_paise,
            "currency": "INR",
            "payment_capture": "1",
            "notes": {
                "order_id": order.id,
                "user_id": current_user.id,
            },
        }
        razorpay_order = client.order.create(data=order_data)
        order.razorpay_order_id = razorpay_order["id"]
        db.commit()
        return {
            "id": razorpay_order["id"],
            "amount": razorpay_order["amount"],
            "currency": razorpay_order["currency"],
            "key_id": settings.RAZORPAY_KEY_ID,
        }
    except Exception as exc:
        if settings.DEMO_MODE:
            sim_id = f"order_demo_{order.id}"
            order.razorpay_order_id = sim_id
            db.commit()
            return {
                "id": sim_id,
                "amount": amount_in_paise,
                "currency": "INR",
                "key_id": settings.RAZORPAY_KEY_ID or "demo_key",
            }
        logger.error("Razorpay order creation failed for order %s: %s", order.id, exc)
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Payment gateway error: unable to create payment order.",
        )


@router.post("/verify")
def verify_payment(
    verify_in: PaymentVerifyRequest,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    """
    Verifies Razorpay HMAC-SHA256 signature and marks order as CONFIRMED.
    """
    order = db.query(Order).filter(Order.id == verify_in.order_id).first()
    if not order:
        raise HTTPException(status_code=404, detail="Order not found")

    if order.farmer_id != current_user.id and current_user.role != UserRole.ADMIN:
        raise HTTPException(status_code=403, detail="Not authorized to verify payment for this order")

    if not order.razorpay_order_id or order.razorpay_order_id != verify_in.razorpay_order_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Payment verification failed: Razorpay order ID mismatch.",
        )

    # Idempotency check
    if order.status == OrderStatus.CONFIRMED:
        if order.razorpay_payment_id == verify_in.razorpay_payment_id:
            return {
                "status": "success",
                "message": "Payment already verified",
                "order_id": order.id,
                "order_status": order.status.value,
                "razorpay_payment_id": order.razorpay_payment_id,
            }
        raise HTTPException(status_code=400, detail="Order is already confirmed with a different payment.")

    if order.status != OrderStatus.PLACED:
        raise HTTPException(status_code=400, detail="Order cannot be verified in its current status.")

    is_demo_sim = settings.DEMO_MODE and verify_in.razorpay_payment_id.startswith("pay_demo_")
    if not is_demo_sim:
        if not settings.RAZORPAY_KEY_SECRET:
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail="Payment gateway secret is not configured.",
            )
        generated_signature = hmac.new(
            key=settings.RAZORPAY_KEY_SECRET.encode(),
            msg=f"{verify_in.razorpay_order_id}|{verify_in.razorpay_payment_id}".encode(),
            digestmod=hashlib.sha256,
        ).hexdigest()
        if not hmac.compare_digest(generated_signature, verify_in.razorpay_signature):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Payment verification failed: Invalid cryptographic payment signature.",
            )

    order.status = OrderStatus.CONFIRMED
    order.razorpay_payment_id = verify_in.razorpay_payment_id

    try:
        notif = Notification(
            user_id=order.farmer_id,
            title="Order Payment Confirmed",
            message=f"Payment for Order #{order.id} (INR {order.total_amount:.2f}) was verified successfully. Dispatch in progress.",
            type="PAYMENT_RECEIVED",
            link=f"/orders/{order.id}",
        )
        db.add(notif)
    except Exception:
        pass

    db.commit()
    db.refresh(order)

    return {
        "status": "success",
        "message": "Payment verified successfully",
        "order_id": order.id,
        "order_status": order.status.value,
        "razorpay_payment_id": order.razorpay_payment_id,
    }
