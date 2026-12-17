from datetime import date, datetime, timedelta, timezone

import pytest

from backend.auth import create_access_token
from backend.models import BookingRequest, BookingStatus, Equipment, EquipmentType, RateUnit, User, UserRole


@pytest.fixture
def rental_users(db_session):
    db, _ = db_session
    roles = {
        "owner": UserRole.FARMER,
        "farmer": UserRole.FARMER,
        "waiting": UserRole.FARMER,
        "other_owner": UserRole.FARMER,
        "admin": UserRole.ADMIN,
        "vendor": UserRole.VENDOR,
    }
    users = {}
    for name, role in roles.items():
        user = User(
            name=name, email=f"{name}@example.com", hashed_password="unused-test-hash",
            phone="9876500000", role=role, location="Nashik",
            is_equipment_owner=name in {"owner", "other_owner"},
        )
        db.add(user)
        users[name] = user
    db.commit()
    return {
        name: (user.id, {"Authorization": f"Bearer {create_access_token({'sub': str(user.id)})}"})
        for name, user in users.items()
    }


def _listing(client, headers, name="Precision Tractor"):
    response = client.post("/api/rentals/listings", headers=headers, json={
        "equipment_name": name, "category": "TRACTOR",
        "price_per_day": 1000, "total_quantity": 1, "location": "Nashik",
    })
    assert response.status_code == 201, response.text
    return response.json()


def _rental(client, headers, listing_id, start, end):
    response = client.post("/api/rentals/records", headers=headers, json={
        "listing_id": listing_id, "quantity_rented": 1,
        "rental_start_date": start, "rental_end_date": end,
    })
    assert response.status_code == 201, response.text
    return response.json()


def _join_queue(client, headers, listing_id, start, end):
    response = client.post("/api/rentals/queue", headers=headers, json={
        "listing_id": listing_id, "requested_quantity": 1,
        "requested_start_date": start, "requested_end_date": end,
    })
    assert response.status_code == 201, response.text
    return response.json()


def _status(client, headers, rental_id, status):
    return client.patch(f"/api/rentals/records/{rental_id}/status", headers=headers,
                        json={"rental_status": status})


def _activity(client, headers):
    response = client.get("/api/admin/rental-activity", headers=headers)
    assert response.status_code == 200, response.text
    return response.json()


def _stats(client, headers):
    response = client.get("/api/admin/stats", headers=headers)
    assert response.status_code == 200, response.text
    return response.json()


def test_admin_sees_same_rental_and_queue_lifecycle(client, rental_users, db_session):
    db, _ = db_session
    owner_id, owner = rental_users["owner"]
    farmer_id, farmer = rental_users["farmer"]
    waiting_id, waiting = rental_users["waiting"]
    _, other_owner = rental_users["other_owner"]
    _, admin = rental_users["admin"]

    listing = _listing(client, owner)
    other_listing = _listing(client, other_owner, "Second Owner Tractor")
    listing_id = listing["listing_id"]
    start = str(date.today() + timedelta(days=10))
    end = str(date.today() + timedelta(days=12))

    # Old system records must remain distinct and must not inflate live counts.
    legacy = Equipment(
        owner_id=owner_id, rental_id="OLD-1", name="Old Tractor",
        type=EquipmentType.TRACTOR, description="Legacy listing", specifications="",
        rate=500, rate_unit=RateUnit.DAY, location="Nashik", image_url="/old.jpg",
    )
    db.add(legacy)
    db.flush()
    db.add(BookingRequest(
        farmer_id=farmer_id, equipment_id=legacy.id,
        start_date=datetime.now(timezone.utc), end_date=datetime.now(timezone.utc) + timedelta(days=1),
        status=BookingStatus.QUEUED, queue_position=1,
    ))
    db.commit()

    # A farmer request is visible in all three views immediately.
    rental = _rental(client, farmer, listing_id, start, end)
    rental_id = rental["rental_id"]
    assert client.get("/api/rentals/my-rentals", headers=farmer).json()[0]["rental_id"] == rental_id
    assert client.get("/api/rentals/owner-requests", headers=owner).json()[0]["rental_id"] == rental_id
    result = _activity(client, admin)
    assert len(result["rentals"]) == 1
    assert len(result["legacy_bookings"]) == 1
    assert result["legacy_bookings"][0]["equipment_name"] == "Old Tractor"
    row = result["rentals"][0]
    assert row["rental_id"] == rental_id
    assert row["listing_id"] == listing_id
    assert row["equipment_reference"] == listing["rental_id"]
    assert row["equipment_name"] == listing["equipment_name"]
    assert row["owner_id"] == owner_id and row["owner_name"] == "owner"
    assert row["farmer_id"] == farmer_id and row["farmer_name"] == "farmer"
    assert row["rental_start_date"] == start and row["rental_end_date"] == end
    assert row["rental_status"] == "pending"
    assert row["paid_amount"] == 0 and row["can_cancel"]
    stats = _stats(client, admin)
    assert stats["total_equipment"] == 2
    assert stats["total_bookings"] == stats["pending_rental_requests"] == 1
    assert stats["active_queue_entries"] == stats["completed_rentals"] == 0

    assert _status(client, owner, rental_id, "approved").status_code == 200
    assert _activity(client, admin)["rentals"][0]["rental_status"] == "approved"

    entry = _join_queue(client, waiting, listing_id, start, end)
    queue_id = entry["queue_id"]
    assert client.get("/api/rentals/my-queue", headers=waiting).json()[0]["queue_id"] == queue_id
    assert client.get(f"/api/rentals/listings/{listing_id}/queue", headers=owner).json()[0]["queue_id"] == queue_id
    queued = _activity(client, admin)["queue"][0]
    assert queued["queue_id"] == queue_id and queued["queue_position"] == 1
    assert queued["queue_status"] == "waiting"
    assert queued["farmer_id"] == waiting_id and queued["owner_id"] == owner_id
    assert queued["farmer_phone"] == "9876500000"
    assert _stats(client, admin)["active_queue_entries"] == 1

    # Accurate recorded payment and lifecycle, without admin modifying paid rentals.
    payment = client.post("/api/rentals/payments", headers=owner, json={
        "rental_id": rental_id, "amount": 3000, "payment_method": "CASH",
    })
    assert payment.status_code == 201, payment.text
    paid = _activity(client, admin)["rentals"][0]
    assert paid["paid_amount"] == paid["total_amount"] == 3000 and not paid["can_cancel"]
    assert _status(client, admin, rental_id, "cancelled").status_code == 409
    assert _status(client, owner, rental_id, "active").status_code == 200
    assert _activity(client, admin)["rentals"][0]["rental_status"] == "active"
    assert _status(client, owner, rental_id, "completed").status_code == 200
    result = _activity(client, admin)
    assert result["rentals"][0]["rental_status"] == "completed"
    assert result["queue"][0]["queue_status"] == "notified"
    assert _stats(client, admin)["completed_rentals"] == 1

    claimed = _rental(client, waiting, listing_id, start, end)
    other_rental = _rental(client, farmer, other_listing["listing_id"], start, end)
    result = _activity(client, admin)
    assert {row["rental_id"] for row in result["rentals"]} == {
        rental_id, claimed["rental_id"], other_rental["rental_id"]
    }
    assert result["queue"][0]["queue_status"] == "claimed"
    assert not client.get("/api/rentals/my-queue", headers=waiting).json()
    assert _stats(client, admin)["active_queue_entries"] == 0
    assert _stats(client, admin)["total_bookings"] == 3
    assert _stats(client, admin)["pending_rental_requests"] == 2

    # All current and historical participant data is admin-only.
    for role in ("owner", "farmer", "waiting", "other_owner", "vendor"):
        headers = rental_users[role][1]
        assert client.get("/api/admin/rental-activity", headers=headers).status_code == 403
        assert client.get("/api/admin/stats", headers=headers).status_code == 403
    assert client.get("/api/admin/rental-activity").status_code == 401


def test_admin_cancellation_updates_participants_and_queue(client, rental_users):
    _, owner = rental_users["owner"]
    _, farmer = rental_users["farmer"]
    _, waiting = rental_users["waiting"]
    _, admin = rental_users["admin"]
    listing_id = _listing(client, owner)["listing_id"]
    start = str(date.today() + timedelta(days=3))
    end = str(date.today() + timedelta(days=5))
    rental_id = _rental(client, farmer, listing_id, start, end)["rental_id"]
    assert _status(client, owner, rental_id, "approved").status_code == 200
    queue_id = _join_queue(client, waiting, listing_id, start, end)["queue_id"]

    assert _status(client, admin, rental_id, "cancelled").status_code == 200
    assert client.get("/api/rentals/my-rentals", headers=farmer).json()[0]["rental_status"] == "cancelled"
    assert client.get("/api/rentals/owner-requests", headers=owner).json()[0]["rental_status"] == "cancelled"
    assert _activity(client, admin)["queue"][0]["queue_status"] == "notified"
    for headers in (farmer, owner):
        notifications = client.get("/api/notifications", headers=headers).json()
        assert any(n["title"] == "Rental Cancelled by Administrator" for n in notifications)

    assert client.delete(f"/api/rentals/queue/{queue_id}", headers=admin).status_code == 200
    activity = _activity(client, admin)
    assert activity["rentals"][0]["rental_status"] == "cancelled"
    assert activity["queue"][0]["queue_status"] == "cancelled"
    assert client.get("/api/rentals/my-queue", headers=waiting).json() == []
    assert _stats(client, admin)["active_queue_entries"] == 0
    notifications = client.get("/api/notifications", headers=waiting).json()
    assert any(n["title"] == "Queue Entry Cancelled by Administrator" for n in notifications)
