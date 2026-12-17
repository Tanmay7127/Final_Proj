from datetime import timedelta
from backend.auth import create_access_token, get_password_hash
from backend.models import User, UserRole


def _create_user(db, email="farmer@example.com", password="StrongPassword123", role=UserRole.FARMER):
    user = User(
        name="Test User",
        email=email,
        hashed_password=get_password_hash(password),
        phone="9876543210",
        role=role,
        is_equipment_owner=False,
        location="Nashik",
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


def test_mock_jwt_rejected(client, db_session):
    session, _ = db_session
    _create_user(session)
    resp = client.get("/api/auth/me", headers={"Authorization": "Bearer mock-jwt-1"})
    assert resp.status_code == 401


def test_password_reset_token_rejected_as_bearer(client, db_session):
    session, _ = db_session
    user = _create_user(session)
    reset_token = create_access_token(
        {"sub": str(user.id), "type": "password_reset", "email": user.email},
        expires_delta=timedelta(hours=1),
    )
    resp = client.get("/api/auth/me", headers={"Authorization": f"Bearer {reset_token}"})
    assert resp.status_code == 401


def test_login_empty_password_and_demo_password_rejected(client, db_session):
    session, _ = db_session
    _create_user(session, email="u@example.com", password="RealUniquePassword99")

    # Empty password -> 422
    r_empty = client.post("/api/auth/login", json={"email": "u@example.com", "password": ""})
    assert r_empty.status_code in (401, 422)

    # Demo password "admin123" when real password differs -> 401
    r_demo = client.post("/api/auth/login", json={"email": "u@example.com", "password": "admin123"})
    assert r_demo.status_code == 401
    assert r_demo.json()["detail"] == "Incorrect email or password."

    # Non-existent email returns same generic message
    r_no_user = client.post("/api/auth/login", json={"email": "missing@example.com", "password": "admin123"})
    assert r_no_user.status_code == 401
    assert r_no_user.json()["detail"] == "Incorrect email or password."


def test_forgot_password_never_returns_token_and_single_use(client, db_session):
    session, _ = db_session
    user = _create_user(session, email="reset@example.com", password="OldPassword123")

    r_existing = client.post("/api/auth/forgot-password", json={"email": "reset@example.com"})
    r_missing = client.post("/api/auth/forgot-password", json={"email": "nobody@example.com"})
    assert r_existing.status_code == 200
    assert r_missing.status_code == 200
    assert "reset_token" not in r_existing.json()
    assert r_existing.json() == r_missing.json()

    # Issue a valid reset token via forgot-password flow by creating and storing hash via endpoint,
    # or test single-use by capturing the hash-matching token:
    # Let's verify single-use by calling reset-password with a token whose hash matches DB
    from backend.routers.auth import _hash_token
    token = create_access_token(
        {"sub": str(user.id), "type": "password_reset", "email": user.email},
        expires_delta=timedelta(hours=1),
    )
    user.reset_token_hash = _hash_token(token)
    session.commit()

    r_reset1 = client.post(
        "/api/auth/reset-password",
        json={"token": token, "new_password": "NewPassword456"},
    )
    assert r_reset1.status_code == 200

    # Second use of the same reset token must fail
    r_reset2 = client.post(
        "/api/auth/reset-password",
        json={"token": token, "new_password": "AnotherPassword789"},
    )
    assert r_reset2.status_code == 400


def test_update_me_password_requires_current_password(client, db_session):
    session, _ = db_session
    user = _create_user(session, email="me@example.com", password="CurrentPassword123")
    token = create_access_token({"sub": str(user.id), "role": user.role.value})
    headers = {"Authorization": f"Bearer {token}"}

    # Missing current_password
    r_no_cur = client.put("/api/auth/me", json={"password": "NewPassword123"}, headers=headers)
    assert r_no_cur.status_code == 400

    # Wrong current_password
    r_wrong = client.put(
        "/api/auth/me",
        json={"current_password": "WrongPassword", "password": "NewPassword123"},
        headers=headers,
    )
    assert r_wrong.status_code == 401

    # Valid current_password
    r_ok = client.put(
        "/api/auth/me",
        json={"current_password": "CurrentPassword123", "password": "NewPassword123"},
        headers=headers,
    )
    assert r_ok.status_code == 200


def test_register_blocks_admin_and_enforces_password_min_length(client):
    r_short = client.post(
        "/api/auth/register",
        json={
            "name": "Short Pass",
            "email": "short@example.com",
            "phone": "9876543210",
            "role": "FARMER",
            "location": "Pune",
            "password": "123",
        },
    )
    assert r_short.status_code == 422

    r_admin = client.post(
        "/api/auth/register",
        json={
            "name": "Admin Wannabe",
            "email": "admin2@example.com",
            "phone": "9876543210",
            "role": "ADMIN",
            "location": "Pune",
            "password": "ValidPassword123",
        },
    )
    assert r_admin.status_code == 403
