import hashlib
import hmac
import logging
from datetime import timedelta
from jose import JWTError, jwt
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session
from backend.database import get_db
from backend.models import User, UserRole
from backend.schemas import (
    UserCreate,
    UserUpdate,
    UserResponse,
    Token,
    LoginRequest,
    ForgotPasswordRequest,
    ResetPasswordRequest,
)
from backend.auth import get_password_hash, verify_password, create_access_token, get_current_user
from backend.config import settings

logger = logging.getLogger("krishisetu.auth")
router = APIRouter(prefix="/api/auth", tags=["Authentication"])


def _hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


@router.post("/register", response_model=Token, status_code=status.HTTP_201_CREATED)
def register(user_in: UserCreate, db: Session = Depends(get_db)):
    if user_in.role == UserRole.ADMIN:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Direct registration as ADMIN is not permitted.",
        )
    existing = db.query(User).filter(User.email == user_in.email).first()
    if existing:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="A user with this email address is already registered."
        )

    db_user = User(
        name=user_in.name,
        email=user_in.email,
        hashed_password=get_password_hash(user_in.password),
        phone=user_in.phone,
        role=user_in.role,
        is_equipment_owner=user_in.is_equipment_owner,
        location=user_in.location,
    )
    db.add(db_user)
    db.commit()
    db.refresh(db_user)

    token = create_access_token(data={"sub": str(db_user.id), "role": db_user.role.value})
    return {
        "access_token": token,
        "token_type": "bearer",
        "user": db_user,
    }


@router.post("/login", response_model=Token)
def login(login_data: LoginRequest, db: Session = Depends(get_db)):
    user = db.query(User).filter(User.email == login_data.email).first()
    if not user or not verify_password(login_data.password, user.hashed_password):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect email or password.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    token = create_access_token(data={"sub": str(user.id), "role": user.role.value})
    return {
        "access_token": token,
        "token_type": "bearer",
        "user": user,
    }


@router.post("/forgot-password")
def forgot_password(payload: ForgotPasswordRequest, db: Session = Depends(get_db)):
    generic_message = (
        "If that email address is registered, password reset instructions have been generated."
    )
    user = db.query(User).filter(User.email == payload.email).first()
    if not user:
        return {
            "status": "success",
            "message": generic_message,
        }

    reset_token = create_access_token(
        data={"sub": str(user.id), "type": "password_reset", "email": user.email},
        expires_delta=timedelta(hours=1),
    )
    user.reset_token_hash = _hash_token(reset_token)
    db.commit()

    if settings.DEMO_MODE:
        logger.info("DEMO_MODE password reset token for %s: %s", user.email, reset_token)

    return {
        "status": "success",
        "message": generic_message,
    }


@router.post("/reset-password")
def reset_password(payload: ResetPasswordRequest, db: Session = Depends(get_db)):
    new_pw = payload.new_password.strip()
    if len(new_pw) < 8:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Password must be at least 8 characters long.",
        )
    try:
        data = jwt.decode(payload.token, settings.SECRET_KEY, algorithms=[settings.ALGORITHM])
        if data.get("type") != "password_reset":
            raise HTTPException(status_code=400, detail="Invalid reset token.")
        user_id = int(data.get("sub"))
    except (JWTError, ValueError):
        raise HTTPException(status_code=400, detail="Invalid or expired reset token.")

    user = db.query(User).filter(User.id == user_id).first()
    if not user or not user.reset_token_hash:
        raise HTTPException(status_code=400, detail="Invalid or already used reset token.")

    expected_hash = _hash_token(payload.token)
    if not hmac.compare_digest(user.reset_token_hash, expected_hash):
        raise HTTPException(status_code=400, detail="Invalid or already used reset token.")

    user.hashed_password = get_password_hash(new_pw)
    user.reset_token_hash = None
    db.commit()
    return {
        "status": "success",
        "message": "Password reset successfully. You can now log in with your new password.",
    }


@router.get("/me", response_model=UserResponse)
def get_me(current_user: User = Depends(get_current_user)):
    return current_user


@router.put("/me", response_model=UserResponse)
def update_me(
    user_update: UserUpdate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if user_update.name is not None and user_update.name.strip():
        current_user.name = user_update.name.strip()
    if user_update.phone is not None and user_update.phone.strip():
        current_user.phone = user_update.phone.strip()
    if user_update.location is not None and user_update.location.strip():
        current_user.location = user_update.location.strip()
    if user_update.is_equipment_owner is not None:
        current_user.is_equipment_owner = user_update.is_equipment_owner
    if user_update.password is not None:
        new_pw = user_update.password.strip()
        if len(new_pw) < 8:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Password must be at least 8 characters long.",
            )
        if not user_update.current_password:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Current password is required to change password.",
            )
        if not verify_password(user_update.current_password, current_user.hashed_password):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Current password is incorrect.",
            )
        current_user.hashed_password = get_password_hash(new_pw)

    db.commit()
    db.refresh(current_user)
    return current_user
