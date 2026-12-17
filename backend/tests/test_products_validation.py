from datetime import datetime, timedelta, timezone
from backend.auth import create_access_token, get_password_hash
from backend.models import ProductCategory, User, UserRole


def _create_vendor_and_farmer(session):
    vendor = User(
        name="Vendor P",
        email="vendorp@example.com",
        hashed_password=get_password_hash("Password123"),
        phone="9876543210",
        role=UserRole.VENDOR,
        is_equipment_owner=False,
        location="Nagpur",
    )
    farmer = User(
        name="Farmer P",
        email="farmerp@example.com",
        hashed_password=get_password_hash("Password123"),
        phone="9876543211",
        role=UserRole.FARMER,
        is_equipment_owner=False,
        location="Pune",
    )
    session.add_all([vendor, farmer])
    session.commit()
    session.refresh(vendor)
    session.refresh(farmer)
    return vendor, farmer


def _auth_header(user):
    token = create_access_token({"sub": str(user.id), "role": user.role.value})
    return {"Authorization": f"Bearer {token}"}


def test_product_id_generation_and_delete_conflict(client, db_session):
    session, _ = db_session
    vendor, farmer = _create_vendor_and_farmer(session)
    v_headers = _auth_header(vendor)
    f_headers = _auth_header(farmer)

    r1 = client.post(
        "/api/products",
        json={
            "name": "Seeds A",
            "category": ProductCategory.SEEDS.value,
            "description": "Desc",
            "price": 100.0,
            "stock": 5,
            "image_url": "/img/a.jpg",
        },
        headers=v_headers,
    )
    assert r1.status_code == 201
    p1 = r1.json()
    assert p1["product_id"] == "P001"

    r2 = client.post(
        "/api/products",
        json={
            "name": "Seeds B",
            "category": ProductCategory.SEEDS.value,
            "description": "Desc",
            "price": 120.0,
            "stock": 5,
            "image_url": "/img/b.jpg",
        },
        headers=v_headers,
    )
    assert r2.status_code == 201
    assert r2.json()["product_id"] == "P002"

    # Explicit duplicate product_id -> 409
    r_dup = client.post(
        "/api/products",
        json={
            "product_id": "P001",
            "name": "Seeds Dup",
            "category": ProductCategory.SEEDS.value,
            "description": "Desc",
            "price": 120.0,
            "stock": 5,
            "image_url": "/img/c.jpg",
        },
        headers=v_headers,
    )
    assert r_dup.status_code == 409

    # Create an order referencing P001 -> deleting P001 must return 409, not 500
    r_ord = client.post(
        "/api/orders",
        json={"items": [{"product_id": p1["id"], "quantity": 1}]},
        headers=f_headers,
    )
    assert r_ord.status_code == 201

    r_del = client.delete(f"/api/products/{p1['id']}", headers=v_headers)
    assert r_del.status_code == 409


def test_schema_validation_limits(client, db_session):
    session, _ = db_session
    vendor, farmer = _create_vendor_and_farmer(session)
    v_headers = _auth_header(vendor)
    f_headers = _auth_header(farmer)

    # price <= 0
    assert (
        client.post(
            "/api/products",
            json={
                "name": "Bad Price",
                "category": ProductCategory.SEEDS.value,
                "description": "Desc",
                "price": 0,
                "stock": 5,
                "image_url": "/img/a.jpg",
            },
            headers=v_headers,
        ).status_code
        == 422
    )

    # stock < 0
    assert (
        client.post(
            "/api/products",
            json={
                "name": "Bad Stock",
                "category": ProductCategory.SEEDS.value,
                "description": "Desc",
                "price": 10,
                "stock": -1,
                "image_url": "/img/a.jpg",
            },
            headers=v_headers,
        ).status_code
        == 422
    )

    # cart quantity < 1
    assert (
        client.post(
            "/api/cart",
            json={"product_id": 1, "quantity": 0},
            headers=f_headers,
        ).status_code
        == 422
    )

    # booking start_date >= end_date
    now = datetime.now(timezone.utc)
    assert (
        client.post(
            "/api/bookings",
            json={
                "equipment_id": 1,
                "start_date": (now + timedelta(days=2)).isoformat(),
                "end_date": (now + timedelta(days=1)).isoformat(),
            },
            headers=f_headers,
        ).status_code
        == 422
    )
