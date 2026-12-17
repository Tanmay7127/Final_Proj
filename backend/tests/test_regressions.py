from datetime import date, timedelta
from decimal import Decimal
from types import SimpleNamespace
from backend.auth import create_access_token, get_password_hash
from backend.models import User, UserRole, EquipmentListing, RentalRecord
from backend import gateway
from backend.config import settings
import hmac
import hashlib


def user(db, name):
    result = User(name=name, email=f"{name}@example.com", phone="9876543210",
                  location="Nashik", role=UserRole.FARMER,
                  hashed_password=get_password_hash("Test-password-123"))
    db.add(result)
    db.commit()
    return result


def headers(u):
    return {"Authorization": "Bearer " + create_access_token({"sub": str(u.id)})}


def test_canonical_listing_and_verified_rental_payment(client, db_session, monkeypatch):
    db, _ = db_session
    owner, farmer = user(db, "owner"), user(db, "farmer")
    listing = client.post("/api/rentals/listings", json={
        "equipment_name": "Sprayer", "category": "SPRAYER",
        "price_per_day": 100.0, "total_quantity": 2,
    }, headers=headers(owner))
    assert listing.status_code == 201, listing.text
    lid = listing.json()["listing_id"]
    day = date.today() + timedelta(days=5)
    assert client.get("/api/rentals/listings").json()[0]["listing_id"] == lid
    r = client.post("/api/rentals/records", headers=headers(farmer), json={
        "listing_id": lid, "quantity_rented": 1,
        "rental_start_date": str(day), "rental_end_date": str(day),
    })
    assert r.status_code == 201, r.text
    rid = r.json()["rental_id"]
    assert r.json()["total_amount"] == 100
    assert client.patch(f"/api/rentals/records/{rid}/status", json={"rental_status": "approved"}, headers=headers(owner)).status_code == 200
    schedule = client.get(f"/api/rentals/listings/{lid}/schedule").json()
    assert schedule[0]["farmer_id"] == 0
    assert "farmer_phone" not in schedule[0]

    monkeypatch.setattr(settings, "RAZORPAY_KEY_ID", "test-key")
    monkeypatch.setattr(settings, "RAZORPAY_KEY_SECRET", "test-secret")
    provider = SimpleNamespace(
        order=SimpleNamespace(create=lambda data: {"id": "order_rental", "amount": data["amount"], "currency": "INR"}),
        payment=SimpleNamespace(fetch=lambda _: {"order_id": "order_rental", "amount": 10000, "currency": "INR", "status": "captured"}),
    )
    monkeypatch.setattr(gateway, "gateway_client", lambda: provider)
    endpoint = f"/api/rentals/records/{rid}/payment-order"
    assert client.post(endpoint, headers=headers(owner)).status_code == 403
    order = client.post(endpoint, headers=headers(farmer))
    assert order.status_code == 200
    assert client.post(endpoint, headers=headers(farmer)).json() == order.json()
    verify = f"/api/rentals/records/{rid}/verify-payment"
    payload = {"razorpay_order_id": "order_rental", "razorpay_payment_id": "pay_ref", "razorpay_signature": "invalid"}
    assert client.post(verify, headers=headers(farmer), json=payload).status_code == 400
    payload["razorpay_signature"] = hmac.new(b"test-secret", b"order_rental|pay_ref", hashlib.sha256).hexdigest()
    assert client.post(verify, headers=headers(owner), json=payload).status_code == 403
    payment = client.post(verify, headers=headers(farmer), json=payload)
    assert payment.status_code == 200, payment.text
    assert client.post(verify, headers=headers(farmer), json=payload).json()["payment_id"] == payment.json()["payment_id"]
    assert client.post(endpoint, headers=headers(farmer)).status_code == 400


def test_availability_uses_peak_not_sum(client, db_session):
    db, _ = db_session
    owner, farmer = user(db, "peakowner"), user(db, "peakfarmer")
    listing = EquipmentListing(owner_id=owner.id, equipment_name="Tractor", category="TRACTOR",
                               price_per_day=Decimal("100"), total_quantity=2, listing_status="active")
    db.add(listing)
    db.commit()
    day = date.today() + timedelta(days=5)
    for offset in (0, 2):
        db.add(RentalRecord(listing_id=listing.listing_id, farmer_id=farmer.id, quantity_rented=1,
                            rental_start_date=day+timedelta(days=offset), rental_end_date=day+timedelta(days=offset),
                            rental_status="approved", total_amount=Decimal("100")))
    db.commit()
    result = client.get(f"/api/rentals/listings/{listing.listing_id}/availability",
                        params={"start_date": str(day), "end_date": str(day+timedelta(days=2))})
    assert result.status_code == 200
    assert result.json()["available_quantity"] == 1
