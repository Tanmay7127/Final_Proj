from pydantic import BaseModel, EmailStr, Field, field_validator, model_validator
from typing import Optional, List, Literal
from datetime import datetime, date, time, timezone
from decimal import Decimal
from backend.models import UserRole, ProductCategory, EquipmentType, RateUnit, BookingStatus, OrderStatus

# User Schemas
class UserBase(BaseModel):
    name: str = Field(..., min_length=2, max_length=255)
    email: EmailStr
    phone: str = Field(..., min_length=10, max_length=30)
    role: UserRole
    is_equipment_owner: bool = False
    location: str = Field(..., min_length=2, max_length=255)

    @field_validator('name')
    @classmethod
    def validate_name(cls, v: str) -> str:
        if not v or len(v.strip()) < 2:
            raise ValueError('Name must be at least 2 characters.')
        return v.strip()

    @field_validator('phone')
    @classmethod
    def validate_phone(cls, v: str) -> str:
        digits = ''.join(c for c in v if c.isdigit())
        if len(digits) < 10:
            raise ValueError('Phone number must contain at least 10 digits.')
        return v.strip()

class UserCreate(UserBase):
    password: str = Field(..., min_length=8, max_length=128)

    @field_validator('password')
    @classmethod
    def validate_password_strength(cls, v: str) -> str:
        if not v or len(v.strip()) < 8:
            raise ValueError('Password must be at least 8 characters.')
        return v.strip()

class UserResponse(UserBase):
    id: int
    created_at: datetime

    class Config:
        from_attributes = True

class UserUpdate(BaseModel):
    name: Optional[str] = Field(default=None, min_length=2, max_length=255)
    phone: Optional[str] = Field(default=None, min_length=10, max_length=30)
    location: Optional[str] = Field(default=None, min_length=2, max_length=255)

    @field_validator("phone")
    @classmethod
    def validate_phone(cls, value):
        if value is not None and sum(c.isdigit() for c in value) < 10:
            raise ValueError("Phone number must contain at least 10 digits.")
        return value
    is_equipment_owner: Optional[bool] = None
    current_password: Optional[str] = None
    password: Optional[str] = Field(default=None, min_length=8, max_length=128)

class Token(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserResponse

class LoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(..., min_length=1, max_length=128)

class ForgotPasswordRequest(BaseModel):
    email: EmailStr

class ResetPasswordRequest(BaseModel):
    token: str = Field(..., min_length=1)
    new_password: str = Field(..., min_length=8, max_length=128)

# Product Schemas
class ProductBase(BaseModel):
    name: str = Field(..., min_length=2, max_length=255)
    category: ProductCategory
    description: str = Field(..., min_length=1, max_length=5000)
    price: float = Field(..., gt=0, allow_inf_nan=False)
    stock: int = Field(..., ge=0)
    availability_status: Optional[str] = Field(default="IN_STOCK", max_length=50)
    image_url: str = Field(..., min_length=1, max_length=500)

class ProductCreate(ProductBase):
    product_id: Optional[str] = Field(default=None, max_length=20)

class ProductUpdate(BaseModel):
    name: Optional[str] = Field(default=None, min_length=2, max_length=255)
    category: Optional[ProductCategory] = None
    description: Optional[str] = Field(default=None, min_length=1, max_length=5000)
    price: Optional[float] = Field(default=None, gt=0, allow_inf_nan=False)
    stock: Optional[int] = Field(default=None, ge=0)
    availability_status: Optional[str] = Field(default=None, max_length=50)
    image_url: Optional[str] = Field(default=None, min_length=1, max_length=500)

class ProductResponse(ProductBase):
    id: int
    product_id: str
    vendor_id: int
    vendor_name: Optional[str] = None
    created_at: datetime
    updated_at: Optional[datetime] = None

    class Config:
        from_attributes = True

# Cart Schemas
class CartItemCreate(BaseModel):
    product_id: int
    quantity: int = Field(default=1, ge=1)

class CartItemUpdate(BaseModel):
    quantity: int

class CartItemResponse(BaseModel):
    id: int
    farmer_id: Optional[int] = None
    product_id: int
    quantity: int
    product: ProductResponse
    created_at: Optional[datetime] = None

    class Config:
        from_attributes = True

# Order Schemas
class OrderItemCreate(BaseModel):
    product_id: int
    quantity: int = Field(..., ge=1)
    price_at_purchase: Optional[float] = None

class OrderItemResponse(BaseModel):
    id: int
    order_id: Optional[int] = None
    product_id: int
    quantity: int
    price_at_purchase: float
    product: Optional[ProductResponse] = None

    class Config:
        from_attributes = True

class OrderCreate(BaseModel):
    delivery_address: Optional[str] = Field(default="Registered Farm Address", max_length=500)
    razorpay_order_id: Optional[str] = Field(default=None, max_length=255)
    razorpay_payment_id: Optional[str] = Field(default=None, max_length=255)
    items: Optional[List[OrderItemCreate]] = None

class OrderUpdateStatus(BaseModel):
    status: OrderStatus

class OrderResponse(BaseModel):
    id: int
    farmer_id: int
    farmer_name: Optional[str] = None
    total_amount: float
    status: OrderStatus
    delivery_address: str
    razorpay_order_id: Optional[str] = None
    razorpay_payment_id: Optional[str] = None
    items: List[OrderItemResponse] = []
    created_at: datetime
    updated_at: Optional[datetime] = None

    class Config:
        from_attributes = True

# Equipment Schemas
class EquipmentBase(BaseModel):
    name: str = Field(..., min_length=2, max_length=255)
    type: EquipmentType
    description: str = Field(..., min_length=1, max_length=5000)
    specifications: str = Field(..., min_length=1, max_length=5000)
    rate: float = Field(..., gt=0, allow_inf_nan=False)
    rate_unit: RateUnit
    location: str = Field(..., min_length=2, max_length=255)
    stock_quantity: Optional[int] = Field(default=1, ge=0)
    availability_status: Optional[str] = Field(default="AVAILABLE", max_length=50)
    image_url: str = Field(..., min_length=1, max_length=500)

class EquipmentCreate(EquipmentBase):
    rental_id: Optional[str] = Field(default=None, max_length=20)
    product_id: Optional[str] = Field(default=None, max_length=20)

class EquipmentUpdate(BaseModel):
    name: Optional[str] = Field(default=None, min_length=2, max_length=255)
    type: Optional[EquipmentType] = None
    description: Optional[str] = Field(default=None, min_length=1, max_length=5000)
    specifications: Optional[str] = Field(default=None, min_length=1, max_length=5000)
    rate: Optional[float] = Field(default=None, gt=0, allow_inf_nan=False)
    rate_unit: Optional[RateUnit] = None
    location: Optional[str] = Field(default=None, min_length=2, max_length=255)
    stock_quantity: Optional[int] = Field(default=None, ge=0)
    availability_status: Optional[str] = Field(default=None, max_length=50)
    image_url: Optional[str] = Field(default=None, min_length=1, max_length=500)

class EquipmentResponse(EquipmentBase):
    id: int
    rental_id: str
    product_id: Optional[str] = None
    owner_id: int
    owner_name: Optional[str] = None
    owner_phone: Optional[str] = None
    created_at: datetime
    updated_at: Optional[datetime] = None

    class Config:
        from_attributes = True

# Booking Schemas
class BookingCreate(BaseModel):
    equipment_id: int
    start_date: datetime
    end_date: datetime

    @model_validator(mode="after")
    def validate_dates(self):
        # Database uses naive UTC timestamps; normalize offset-bearing clients.
        self.start_date = self.start_date.astimezone(timezone.utc).replace(tzinfo=None) if self.start_date.tzinfo else self.start_date
        self.end_date = self.end_date.astimezone(timezone.utc).replace(tzinfo=None) if self.end_date.tzinfo else self.end_date
        if self.start_date >= self.end_date:
            raise ValueError("start_date must be strictly before end_date.")
        return self

class BookingResponse(BaseModel):
    id: int
    farmer_id: int
    farmer_name: Optional[str] = None
    farmer_phone: Optional[str] = None
    equipment_id: int
    equipment_name: Optional[str] = None
    equipment_type: Optional[EquipmentType] = None
    equipment_rate: Optional[float] = None
    equipment_rate_unit: Optional[RateUnit] = None
    equipment_location: Optional[str] = None
    start_date: datetime
    end_date: datetime
    status: BookingStatus
    queue_position: Optional[int] = None
    confirmation_deadline: Optional[datetime] = None
    created_at: datetime
    updated_at: Optional[datetime] = None

    class Config:
        from_attributes = True

# Payment Verification Schema
class PaymentVerifyRequest(BaseModel):
    order_id: int
    razorpay_order_id: str
    razorpay_payment_id: str
    razorpay_signature: str

class AdminStatsResponse(BaseModel):
    total_users: int
    total_farmers: int
    total_vendors: int
    total_equipment_owners: int
    total_equipment: int
    total_products: int
    total_orders: int
    total_bookings: int
    pending_rental_requests: int
    active_queue_entries: int
    completed_rentals: int
    total_revenue: float


# ====================================================================
# SEMESTER PROJECT: 4-TABLE RENTAL MODULE SCHEMAS
# ====================================================================

# 1. Equipment Listings Schemas
class EquipmentListingBase(BaseModel):
    equipment_name: str = Field(..., min_length=2, max_length=255)
    category: str = Field(..., min_length=1, max_length=100)
    description: Optional[str] = Field(default=None, max_length=5000)
    specifications: Optional[str] = Field(default=None, max_length=5000)
    rate_unit: Literal["DAY", "HOUR"] = "DAY"
    price_per_day: float = Field(..., gt=0, le=99999999.99, allow_inf_nan=False)
    total_quantity: int = Field(..., ge=1)
    location: Optional[str] = Field(default=None, max_length=255)
    listing_status: Optional[str] = Field(default="active", max_length=50)
    image_url: Optional[str] = Field(default=None, max_length=500)
    rental_id: Optional[str] = Field(default=None, max_length=20)

class EquipmentListingCreate(EquipmentListingBase):
    pass

class EquipmentListingUpdate(BaseModel):
    equipment_name: Optional[str] = Field(default=None, min_length=2, max_length=255)
    category: Optional[str] = Field(default=None, min_length=1, max_length=100)
    description: Optional[str] = Field(default=None, max_length=5000)
    specifications: Optional[str] = Field(default=None, max_length=5000)
    rate_unit: Optional[Literal["DAY", "HOUR"]] = None
    price_per_day: Optional[float] = Field(default=None, gt=0, le=99999999.99, allow_inf_nan=False)
    total_quantity: Optional[int] = Field(default=None, ge=1)
    location: Optional[str] = Field(default=None, max_length=255)
    listing_status: Optional[str] = Field(default=None, max_length=50)
    image_url: Optional[str] = Field(default=None, max_length=500)
    rental_id: Optional[str] = Field(default=None, max_length=20)

class EquipmentListingResponse(EquipmentListingBase):
    listing_id: int
    owner_id: int
    owner_name: Optional[str] = None
    owner_phone: Optional[str] = None
    available_quantity: Optional[int] = None
    created_at: datetime
    updated_at: Optional[datetime] = None

    class Config:
        from_attributes = True

# 2. Rental Records Schemas
class RentalRecordCreate(BaseModel):
    listing_id: int
    quantity_rented: int = Field(default=1, ge=1)
    rental_start_date: date
    rental_end_date: date
    rental_start_time: Optional[time] = None
    rental_end_time: Optional[time] = None

    @model_validator(mode="after")
    def validate_dates(self):
        if self.rental_start_date > self.rental_end_date:
            raise ValueError("rental_start_date must be on or before rental_end_date.")
        return self

class RentalRecordUpdateStatus(BaseModel):
    rental_status: str  # approved, rejected, active, completed, cancelled

class RentalRecordResponse(BaseModel):
    rate_unit: Literal["DAY", "HOUR"] = "DAY"
    rental_id: int
    listing_id: int
    farmer_id: int
    farmer_name: Optional[str] = None
    farmer_phone: Optional[str] = None
    equipment_name: Optional[str] = None
    location: Optional[str] = None
    quantity_rented: int
    rental_start_date: date
    rental_end_date: date
    rental_start_time: Optional[time] = None
    rental_end_time: Optional[time] = None
    rental_status: str
    total_amount: float
    created_at: datetime
    updated_at: Optional[datetime] = None

    class Config:
        from_attributes = True

# 3. Rental Payments Schemas
class RentalPaymentCreate(BaseModel):
    rental_id: int
    amount: float = Field(..., gt=0, le=99999999.99, allow_inf_nan=False)
    payment_method: str = Field(default="CASH", max_length=50)
    payment_status: Optional[str] = "successful"
    transaction_reference: Optional[str] = Field(default=None, max_length=255)

class RentalPaymentResponse(BaseModel):
    payment_id: int
    rental_id: int
    amount: float
    payment_method: str
    payment_status: str
    transaction_reference: Optional[str] = None
    payment_date: Optional[datetime] = None
    created_at: datetime

    class Config:
        from_attributes = True

# 4. Rental Queue Schemas
class RentalQueueCreate(BaseModel):
    listing_id: int
    requested_quantity: int = Field(default=1, ge=1)
    requested_start_date: date
    requested_end_date: date
    requested_start_time: Optional[time] = None
    requested_end_time: Optional[time] = None

    @model_validator(mode="after")
    def validate_dates(self):
        if self.requested_start_date > self.requested_end_date:
            raise ValueError("requested_start_date must be on or before requested_end_date.")
        return self

class RentalQueueResponse(BaseModel):
    rate_unit: Literal["DAY", "HOUR"] = "DAY"
    queue_id: int
    listing_id: int
    farmer_id: int
    farmer_name: Optional[str] = None
    equipment_name: Optional[str] = None
    requested_quantity: int
    requested_start_date: date
    requested_end_date: date
    requested_start_time: Optional[time] = None
    requested_end_time: Optional[time] = None
    queue_position: int
    queue_status: str
    created_at: datetime

    class Config:
        from_attributes = True

# Admin-only view of the current rental module. Keep contact and payment
# information out of the public and ordinary farmer/owner response models.
class AdminRentalRecordResponse(RentalRecordResponse):
    owner_id: int
    owner_name: str
    owner_phone: Optional[str] = None
    equipment_reference: Optional[str] = None
    paid_amount: float
    can_cancel: bool


class AdminRentalQueueResponse(RentalQueueResponse):
    owner_id: int
    owner_name: str
    owner_phone: Optional[str] = None
    equipment_reference: Optional[str] = None
    farmer_phone: Optional[str] = None
    location: Optional[str] = None


class AdminRentalActivityResponse(BaseModel):
    rentals: List[AdminRentalRecordResponse]
    queue: List[AdminRentalQueueResponse]
    legacy_bookings: List[BookingResponse]


class AvailabilityCheckResponse(BaseModel):
    listing_id: int
    total_quantity: int
    booked_quantity: int
    available_quantity: int
    start_date: date
    end_date: date

# 5. Notification Schemas
class NotificationResponse(BaseModel):
    id: int
    user_id: int
    title: str
    message: str
    type: str
    link: Optional[str] = None
    is_read: bool
    created_at: datetime

    class Config:
        from_attributes = True

class NotificationMarkReadRequest(BaseModel):
    notification_ids: Optional[List[int]] = None

class FarmerDashboardStatsResponse(BaseModel):
    active_rentals_count: int
    completed_rentals_count: int
    waiting_queue_count: int
    notified_queue_count: int
    total_orders_count: int
    total_rental_spent: float
    total_marketplace_spent: float

class OwnerDashboardStatsResponse(BaseModel):
    total_listings_count: int
    pending_requests_count: int
    active_rentals_count: int
    completed_rentals_count: int
    total_rental_earnings: float
    waiting_queue_count: int
