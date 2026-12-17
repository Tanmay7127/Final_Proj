import hashlib
import hmac
from fastapi import HTTPException
from backend.config import settings


def gateway_client():
    if not settings.RAZORPAY_KEY_ID or not settings.RAZORPAY_KEY_SECRET:
        raise HTTPException(502, "Payment gateway is not configured.")
    import razorpay
    return razorpay.Client(auth=(settings.RAZORPAY_KEY_ID, settings.RAZORPAY_KEY_SECRET))


def create_gateway_order(amount, reference):
    if settings.DEMO_MODE and not settings.RAZORPAY_KEY_ID:
        return {"id": f"order_demo_{reference}", "amount": amount, "currency": "INR"}
    try:
        return gateway_client().order.create(data={"amount": amount, "currency": "INR", "receipt": reference})
    except Exception:
        raise HTTPException(502, "Unable to create payment order.")


def verify_gateway_payment(order_id, payment_id, signature, amount):
    if settings.DEMO_MODE and order_id.startswith("order_demo_") and payment_id.startswith("pay_demo_"):
        return
    if not settings.RAZORPAY_KEY_SECRET:
        raise HTTPException(502, "Payment gateway is not configured.")
    expected = hmac.new(settings.RAZORPAY_KEY_SECRET.encode(), f"{order_id}|{payment_id}".encode(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, signature):
        raise HTTPException(400, "Payment verification failed: invalid signature.")
    try:
        payment = gateway_client().payment.fetch(payment_id)
    except Exception:
        raise HTTPException(502, "Unable to verify payment with gateway. Retry verification.")
    if (payment.get("order_id") != order_id or payment.get("amount") != amount or
            payment.get("currency") != "INR" or payment.get("status") != "captured"):
        raise HTTPException(400, "Payment has not been captured for the correct amount and order.")
