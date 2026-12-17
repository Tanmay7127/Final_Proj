from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

from backend.auth import create_access_token, get_password_hash
from backend.models import (
    BookingRequest,
    BookingStatus,
    Equipment,
    EquipmentType,
    RateUnit,
    User,
    UserRole,
)
from backend.scheduler import process_expired_bookings


def _setup_booking_fixtures(session):
    owner = User(
        name="Equip Owner",
        email="owner@example.com",
        hashed_password=get_password_hash("Password123"),
        phone="9876543210",
        role=UserRole.FARMER,
        is_equipment_owner=True,
        location="Nashik",
    )
    farmers = [
        User(
            name=f"Farmer {i}",
            email=f"f{i}@example.com",
            hashed_password=get_password_hash("Password123"),
            phone=f"98765432{i:02d}",
            role=UserRole.FARMER,
            is_equipment_owner=False,
            location="Pune",
        )
        for i in range(21)
    ]
    session.add(owner)
    session.add_all(farmers)
    session.commit()
    session.refresh(owner)
    for f in farmers:
        session.refresh(f)

    eq = Equipment(
        rental_id="R001",
        owner_id=owner.id,
        name="John Deere Tractor",
        type=EquipmentType.TRACTOR,
        description="50HP tractor",
        specifications="50HP 4WD",
        rate=800.0,
        rate_unit=RateUnit.HOUR,
        location="Nashik",
        stock_quantity=1,
        availability_status="AVAILABLE",
        image_url="/img/tractor.jpg",
    )
    session.add(eq)
    session.commit()
    session.refresh(eq)
    return owner, farmers, eq


def _auth_header(user):
    token = create_access_token({"sub": str(user.id), "role": user.role.value})
    return {"Authorization": f"Bearer {token}"}


def test_20_concurrent_bookings_and_cancel_promotion(client, db_session):
    session, _ = db_session
    owner, farmers, eq = _setup_booking_fixtures(session)
    eq_id = eq.id
    headers_list = [_auth_header(f) for f in farmers[:20]]

    start = (datetime.now(timezone.utc) + timedelta(days=5)).isoformat()
    end = (datetime.now(timezone.utc) + timedelta(days=7)).isoformat()

    def make_booking(headers):
        resp = client.post(
            "/api/bookings",
            json={"equipment_id": eq_id, "start_date": start, "end_date": end},
            headers=headers,
        )
        return resp.status_code, resp.json()

    with ThreadPoolExecutor(max_workers=10) as pool:
        results = list(pool.map(make_booking, headers_list))

    assert all(code == 201 for code, _ in results), results
    bodies = [b for _, b in results]

    pending = [b for b in bodies if b["status"] == "CONFIRMATION_PENDING"]
    queued = [b for b in bodies if b["status"] == "QUEUED"]
    assert len(pending) == 1
    assert len(queued) == 19
    assert sorted(q["queue_position"] for q in queued) == list(range(1, 20))

    # Cancel the active pending booking -> promotes queue_position 1, renumbers rest 1..18
    active_id = pending[0]["id"]
    first_queued_id = min(queued, key=lambda x: x["queue_position"])["id"]
    r_cancel = client.post(f"/api/bookings/{active_id}/cancel", headers=_auth_header(owner))
    assert r_cancel.status_code == 200
    assert r_cancel.json()["status"] == "CANCELLED"

    # Cancelling an already cancelled booking -> 400
    r_cancel_again = client.post(f"/api/bookings/{active_id}/cancel", headers=_auth_header(owner))
    assert r_cancel_again.status_code == 400

    session.expire_all()
    promoted = session.query(BookingRequest).filter(BookingRequest.id == first_queued_id).first()
    assert promoted.status == BookingStatus.CONFIRMATION_PENDING
    assert promoted.queue_position is None
    assert promoted.confirmation_deadline is not None

    remaining_queued = (
        session.query(BookingRequest)
        .filter(BookingRequest.equipment_id == eq_id, BookingRequest.status == BookingStatus.QUEUED)
        .order_by(BookingRequest.queue_position.asc())
        .all()
    )
    assert len(remaining_queued) == 18
    assert [q.queue_position for q in remaining_queued] == list(range(1, 19))


def test_booking_get_authorization_and_scheduler_expiry(client, db_session, monkeypatch):
    session, TestingSessionLocal = db_session
    owner, farmers, eq = _setup_booking_fixtures(session)
    farmer_a, farmer_b, unrelated = farmers[0], farmers[1], farmers[2]

    start = (datetime.now(timezone.utc) + timedelta(days=10)).isoformat()
    end = (datetime.now(timezone.utc) + timedelta(days=12)).isoformat()

    r1 = client.post(
        "/api/bookings",
        json={"equipment_id": eq.id, "start_date": start, "end_date": end},
        headers=_auth_header(farmer_a),
    )
    assert r1.status_code == 201
    b1_id = r1.json()["id"]

    r2 = client.post(
        "/api/bookings",
        json={"equipment_id": eq.id, "start_date": start, "end_date": end},
        headers=_auth_header(farmer_b),
    )
    assert r2.status_code == 201
    b2_id = r2.json()["id"]

    # Unrelated user cannot view booking -> 403
    assert client.get(f"/api/bookings/{b1_id}", headers=_auth_header(unrelated)).status_code == 403
    # Farmer and equipment owner can view -> 200
    assert client.get(f"/api/bookings/{b1_id}", headers=_auth_header(farmer_a)).status_code == 200
    assert client.get(f"/api/bookings/{b1_id}", headers=_auth_header(owner)).status_code == 200

    # Expire b1 and run scheduler job
    b1 = session.query(BookingRequest).filter(BookingRequest.id == b1_id).first()
    b1.confirmation_deadline = datetime.now(timezone.utc) - timedelta(minutes=5)
    session.commit()

    import backend.scheduler as sched_mod
    monkeypatch.setattr(sched_mod, "SessionLocal", TestingSessionLocal)
    process_expired_bookings()

    session.expire_all()
    b1_after = session.query(BookingRequest).filter(BookingRequest.id == b1_id).first()
    b2_after = session.query(BookingRequest).filter(BookingRequest.id == b2_id).first()
    assert b1_after.status == BookingStatus.EXPIRED
    assert b2_after.status == BookingStatus.CONFIRMATION_PENDING
    assert b2_after.queue_position is None

    # Cancelling an expired booking -> 400
    assert client.post(f"/api/bookings/{b1_id}/cancel", headers=_auth_header(farmer_a)).status_code == 400
