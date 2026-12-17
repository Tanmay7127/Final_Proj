import hashlib
import hmac
from concurrent.futures import ThreadPoolExecutor

from backend.auth import create_access_token, get_password_hash
from backend.config import settings
from backend.models import CartItem, OrderStatus, Product, ProductCategory, User, UserRole


def _seed_users_and_product(session, stock=5, price=100.0):
    vendor = User(
        name="Vendor One",
        email="vendor1@example.com",
        hashed_password=get_password_hash("Password123"),
        phone="9876543210",
        role=UserRole.VENDOR,
        is_equipment_owner=False,
        location="Nagpur",
    )
    other_vendor = User(
        name="Vendor Two",
        email="vendor2@example.com",
        hashed_password=get_password_hash("Password123"),
        phone="9876543211",
        role=UserRole.VENDOR,
        is_equipment_owner=False,
        location="Pune",
    )
    farmer_a = User(
        name="Farmer A",
        email="farmera@example.com",
        hashed_password=get_password_hash("Password123"),
        phone="9876543212",
        role=UserRole.FARMER,
        is_equipment_owner=False,
        location="Nashik",
    )
    farmer_b = User(
        name="Farmer B",
        email="farmerb@example.com",
        hashed_password=get_password_hash("Password123"),
        phone="9876543213",
        role=UserRole.FARMER,
        is_equipment_owner=False,
        location="Satara",
    )
    session.add_all([vendor, other_vendor, farmer_a, farmer_b])
    session.commit()
    for u in (vendor, other_vendor, farmer_a, farmer_b):
        session.refresh(u)

    product = Product(
        product_id="P001",
        vendor_id=vendor.id,
        name="Wheat Seeds",
        category=ProductCategory.SEEDS,
        description="High yield wheat seeds",
        price=price,
        stock=stock,
        availability_status="IN_STOCK",
        image_url="/img/wheat.jpg",
    )
    session.add(product)
    session.commit()
    session.refresh(product)
    return vendor, other_vendor, farmer_a, farmer_b, product


def _auth_header(user):
    token = create_access_token({"sub": str(user.id), "role": user.role.value})
    return {"Authorization": f"Bearer {token}"}


def test_create_order_from_cart_and_insufficient_stock(client, db_session):
    session, _ = db_session
    vendor, _, farmer_a, _, product = _seed_users_and_product(session, stock=3, price=250.0)
    headers = _auth_header(farmer_a)

    # Add 2 units to cart
    r_add = client.post("/api/cart", json={"product_id": product.id, "quantity": 2}, headers=headers)
    assert r_add.status_code == 201

    # Checkout from cart
    r_order = client.post("/api/orders", json={"delivery_address": "Plot 12, Nashik"}, headers=headers)
    assert r_order.status_code == 201, r_order.text
    data = r_order.json()
    assert data["total_amount"] == 500.0
    assert data["status"] == "PLACED"
    assert len(data["items"]) == 1
    assert data["items"][0]["price_at_purchase"] == 250.0

    session.refresh(product)
    assert product.stock == 1

    # Cart should be empty now
    assert client.get("/api/cart", headers=headers).json() == []

    # Ordering more than remaining stock -> 400 and stock unchanged
    r_fail = client.post(
        "/api/orders",
        json={"items": [{"product_id": product.id, "quantity": 5, "price_at_purchase": 1.0}]},
        headers=headers,
    )
    assert r_fail.status_code == 400
    session.refresh(product)
    assert product.stock == 1


def test_concurrent_orders_for_last_unit(client, db_session):
    session, _ = db_session
    _, _, farmer_a, farmer_b, product = _seed_users_and_product(session, stock=1, price=100.0)
    headers_a = _auth_header(farmer_a)
    headers_b = _auth_header(farmer_b)
    prod_id = product.id

    def place(headers):
        return client.post(
            "/api/orders",
            json={"items": [{"product_id": prod_id, "quantity": 1}]},
            headers=headers,
        ).status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(place, [headers_a, headers_b]))

    assert results.count(201) == 1
    assert results.count(400) == 1
    session.expire_all()
    session.refresh(product)
    assert product.stock == 0


def test_payment_create_and_verify_security_and_idempotency(client, db_session, monkeypatch):
    session, _ = db_session
    _, _, farmer_a, farmer_b, product = _seed_users_and_product(session, stock=5, price=300.0)

    r_order = client.post(
        "/api/orders",
        json={"items": [{"product_id": product.id, "quantity": 2}]},
        headers=_auth_header(farmer_a),
    )
    assert r_order.status_code == 201
    order_id = r_order.json()["id"]

    # Farmer B cannot create razorpay order for Farmer A's order
    r_forbidden = client.post(
        "/api/payments/create-order",
        json={"order_id": order_id},
        headers=_auth_header(farmer_b),
    )
    assert r_forbidden.status_code == 403

    # Without Razorpay creds and DEMO_MODE=false -> 502
    monkeypatch.setattr(settings, "DEMO_MODE", False)
    monkeypatch.setattr(settings, "RAZORPAY_KEY_ID", "")
    monkeypatch.setattr(settings, "RAZORPAY_KEY_SECRET", "")
    r_gw = client.post(
        "/api/payments/create-order",
        json={"order_id": order_id},
        headers=_auth_header(farmer_a),
    )
    assert r_gw.status_code == 502

    # Simulate stored razorpay_order_id and configured secret
    from backend.models import Order
    order = session.query(Order).filter(Order.id == order_id).first()
    order.razorpay_order_id = "order_real_123"
    session.commit()

    monkeypatch.setattr(settings, "RAZORPAY_KEY_SECRET", "test_hmac_secret_value")

    # Bypass prefix "rzp_sig_" / "pay_test_" must fail when DEMO_MODE=false
    r_bypass = client.post(
        "/api/payments/verify",
        json={
            "order_id": order_id,
            "razorpay_order_id": "order_real_123",
            "razorpay_payment_id": "pay_test_1",
            "razorpay_signature": "rzp_sig_x",
        },
        headers=_auth_header(farmer_a),
    )
    assert r_bypass.status_code == 400

    # User B verifying User A's order -> 403
    sig = hmac.new(
        b"test_hmac_secret_value",
        b"order_real_123|pay_real_1",
        hashlib.sha256,
    ).hexdigest()
    r_other = client.post(
        "/api/payments/verify",
        json={
            "order_id": order_id,
            "razorpay_order_id": "order_real_123",
            "razorpay_payment_id": "pay_real_1",
            "razorpay_signature": sig,
        },
        headers=_auth_header(farmer_b),
    )
    assert r_other.status_code == 403

    # Real verification also checks captured amount using a mocked provider response.
    from types import SimpleNamespace
    from backend import gateway
    provider_payment = {"order_id": "order_real_123", "amount": 60000, "currency": "INR", "status": "authorized"}
    monkeypatch.setattr(gateway, "gateway_client", lambda: SimpleNamespace(
        payment=SimpleNamespace(fetch=lambda _: provider_payment)))
    rejected = client.post("/api/payments/verify", json={
        "order_id": order_id, "razorpay_order_id": "order_real_123",
        "razorpay_payment_id": "pay_real_1", "razorpay_signature": sig,
    }, headers=_auth_header(farmer_a))
    assert rejected.status_code == 400
    provider_payment["status"] = "captured"
    # Valid signature by Farmer A -> 200 and idempotent
    r_ok1 = client.post(
        "/api/payments/verify",
        json={
            "order_id": order_id,
            "razorpay_order_id": "order_real_123",
            "razorpay_payment_id": "pay_real_1",
            "razorpay_signature": sig,
        },
        headers=_auth_header(farmer_a),
    )
    assert r_ok1.status_code == 200
    assert r_ok1.json()["order_status"] == "CONFIRMED"

    r_ok2 = client.post(
        "/api/payments/verify",
        json={
            "order_id": order_id,
            "razorpay_order_id": "order_real_123",
            "razorpay_payment_id": "pay_real_1",
            "razorpay_signature": sig,
        },
        headers=_auth_header(farmer_a),
    )
    assert r_ok2.status_code == 200


def test_order_authorization_status_transitions_and_cart_update(client, db_session):
    session, _ = db_session
    vendor, other_vendor, farmer_a, farmer_b, product = _seed_users_and_product(session, stock=5, price=100.0)

    # Add to cart, update quantity <= 0 returns 204
    r_add = client.post(
        "/api/cart",
        json={"product_id": product.id, "quantity": 2},
        headers=_auth_header(farmer_a),
    )
    cart_id = r_add.json()["id"]
    r_del = client.put(f"/api/cart/{cart_id}", json={"quantity": 0}, headers=_auth_header(farmer_a))
    assert r_del.status_code == 204

    # Place order
    r_order = client.post(
        "/api/orders",
        json={"items": [{"product_id": product.id, "quantity": 2}]},
        headers=_auth_header(farmer_a),
    )
    order_id = r_order.json()["id"]
    session.refresh(product)
    assert product.stock == 3

    # Unrelated user GET /orders/{id} -> 403
    assert client.get(f"/api/orders/{order_id}", headers=_auth_header(farmer_b)).status_code == 403
    assert client.get(f"/api/orders/{order_id}", headers=_auth_header(other_vendor)).status_code == 403
    # Farmer and owning vendor -> 200
    assert client.get(f"/api/orders/{order_id}", headers=_auth_header(farmer_a)).status_code == 200
    assert client.get(f"/api/orders/{order_id}", headers=_auth_header(vendor)).status_code == 200

    # Other vendor cannot update status -> 403
    assert client.put(
        f"/api/orders/{order_id}/status",
        json={"status": "CONFIRMED"},
        headers=_auth_header(other_vendor),
    ).status_code == 403

    # Invalid transition PLACED -> SHIPPED -> 400
    assert client.put(
        f"/api/orders/{order_id}/status",
        json={"status": "SHIPPED"},
        headers=_auth_header(vendor),
    ).status_code == 400

    # Valid transition PLACED -> CANCELLED restores stock
    r_cancel = client.put(
        f"/api/orders/{order_id}/status",
        json={"status": "CANCELLED"},
        headers=_auth_header(vendor),
    )
    assert r_cancel.status_code == 200
    session.refresh(product)
    assert product.stock == 5
