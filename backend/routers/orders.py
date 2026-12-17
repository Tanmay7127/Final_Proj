from typing import List
from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy.orm import Session
from backend.database import get_db
from backend.models import Order, OrderItem, CartItem, Product, User, UserRole, OrderStatus
from backend.schemas import (
    OrderCreate,
    OrderResponse,
    OrderItemResponse,
    OrderUpdateStatus,
    CartItemCreate,
    CartItemUpdate,
    CartItemResponse,
)
from backend.auth import get_current_user, require_roles
from backend.routers.products import format_product_response
from backend.locking import lock_row
from decimal import Decimal

router = APIRouter(prefix="/api", tags=["Cart & Orders"])

ALLOWED_ORDER_TRANSITIONS = {
    OrderStatus.PLACED: {OrderStatus.CANCELLED},
    OrderStatus.CONFIRMED: {OrderStatus.SHIPPED},
    OrderStatus.SHIPPED: {OrderStatus.DELIVERED},
    OrderStatus.DELIVERED: set(),
    OrderStatus.CANCELLED: set(),
}


def _availability_for_stock(stock: int) -> str:
    if stock <= 0:
        return "OUT_OF_STOCK"
    if stock <= 15:
        return "LOW_STOCK"
    return "IN_STOCK"


def _vendor_owns_item_in_order(order: Order, vendor_id: int) -> bool:
    return any(oi.product is not None and oi.product.vendor_id == vendor_id for oi in order.items)

def format_cart_item(item: CartItem) -> CartItemResponse:
    return CartItemResponse(
        id=item.id,
        farmer_id=item.farmer_id,
        product_id=item.product_id,
        quantity=item.quantity,
        product=format_product_response(item.product),
        created_at=item.created_at,
    )

def format_order_response(o: Order) -> OrderResponse:
    items_resp = []
    for oi in o.items:
        items_resp.append(
            OrderItemResponse(
                id=oi.id,
                order_id=oi.order_id,
                product_id=oi.product_id,
                quantity=oi.quantity,
                price_at_purchase=oi.price_at_purchase,
                product=format_product_response(oi.product) if oi.product else None,
            )
        )
    return OrderResponse(
        id=o.id,
        farmer_id=o.farmer_id,
        farmer_name=o.farmer.name if o.farmer else "Farmer",
        total_amount=o.total_amount,
        status=o.status,
        delivery_address=o.delivery_address or "Registered Farm Address",
        razorpay_order_id=o.razorpay_order_id,
        razorpay_payment_id=o.razorpay_payment_id,
        items=items_resp,
        created_at=o.created_at,
        updated_at=getattr(o, "updated_at", None),
    )

# Cart Endpoints
@router.get("/cart", response_model=List[CartItemResponse])
def get_cart(current_user: User = Depends(require_roles([UserRole.FARMER])), db: Session = Depends(get_db)):
    items = db.query(CartItem).filter(CartItem.farmer_id == current_user.id).all()
    return [format_cart_item(i) for i in items if i.product]

@router.post("/cart", response_model=CartItemResponse, status_code=status.HTTP_201_CREATED)
def add_to_cart(
    item_in: CartItemCreate,
    current_user: User = Depends(require_roles([UserRole.FARMER])),
    db: Session = Depends(get_db),
):
    lock_row(db, User, User.id, current_user.id)
    product = db.query(Product).filter(Product.id == item_in.product_id).first()
    if not product:
        raise HTTPException(status_code=404, detail="Product not found")
    if product.stock < item_in.quantity:
        raise HTTPException(status_code=400, detail="Requested quantity exceeds available stock")

    existing_item = (
        db.query(CartItem)
        .filter(CartItem.farmer_id == current_user.id, CartItem.product_id == item_in.product_id)
        .first()
    )
    if existing_item:
        existing_item.quantity = min(product.stock, existing_item.quantity + item_in.quantity)
        db.commit()
        db.refresh(existing_item)
        return format_cart_item(existing_item)

    new_item = CartItem(
        farmer_id=current_user.id,
        product_id=item_in.product_id,
        quantity=item_in.quantity,
    )
    db.add(new_item)
    db.commit()
    db.refresh(new_item)
    return format_cart_item(new_item)

@router.put("/cart/{id}", response_model=CartItemResponse)
def update_cart_item(
    id: int,
    item_update: CartItemUpdate,
    current_user: User = Depends(require_roles([UserRole.FARMER])),
    db: Session = Depends(get_db),
):
    lock_row(db, User, User.id, current_user.id)
    item = (
        db.query(CartItem)
        .filter(
            CartItem.farmer_id == current_user.id,
            CartItem.id == id,
        )
        .first()
    )
    if not item:
        raise HTTPException(status_code=404, detail="Cart item not found")

    if item_update.quantity <= 0:
        db.delete(item)
        db.commit()
        return Response(status_code=status.HTTP_204_NO_CONTENT)

    if item.product and item_update.quantity > item.product.stock:
        raise HTTPException(status_code=400, detail="Requested quantity exceeds available stock")

    item.quantity = item_update.quantity
    db.commit()
    db.refresh(item)
    return format_cart_item(item)

@router.delete("/cart", status_code=status.HTTP_204_NO_CONTENT)
def clear_cart(
    current_user: User = Depends(require_roles([UserRole.FARMER])),
    db: Session = Depends(get_db),
):
    lock_row(db, User, User.id, current_user.id)
    db.query(CartItem).filter(CartItem.farmer_id == current_user.id).delete()
    db.commit()
    return None

@router.delete("/cart/{id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_cart_item(
    id: int,
    current_user: User = Depends(require_roles([UserRole.FARMER])),
    db: Session = Depends(get_db),
):
    lock_row(db, User, User.id, current_user.id)
    item = db.query(CartItem).filter(CartItem.id == id, CartItem.farmer_id == current_user.id).first()
    if item:
        db.delete(item)
        db.commit()
    return None

# Order Endpoints
@router.post("/orders", response_model=OrderResponse, status_code=status.HTTP_201_CREATED)
def create_order(
    order_in: OrderCreate,
    current_user: User = Depends(require_roles([UserRole.FARMER])),
    db: Session = Depends(get_db),
):
    lock_row(db, User, User.id, current_user.id)
    cart_items = db.query(CartItem).filter(CartItem.farmer_id == current_user.id).all()

    if order_in.items is not None:
        if len(order_in.items) == 0:
            raise HTTPException(status_code=400, detail="Cannot checkout with empty cart.")
        requested_items = [(item.product_id, item.quantity) for item in order_in.items]
    else:
        if not cart_items:
            raise HTTPException(status_code=400, detail="Cannot checkout with empty cart.")
        requested_items = [(item.product_id, item.quantity) for item in cart_items]

    # Aggregate quantities per product_id and validate positive quantities
    qty_by_product: dict[int, int] = {}
    for product_id, qty in requested_items:
        if qty is None or qty <= 0:
            raise HTTPException(status_code=400, detail="Item quantity must be positive.")
        qty_by_product[product_id] = qty_by_product.get(product_id, 0) + qty

    try:
        # Lock product rows in deterministic order to prevent concurrent overselling / deadlocks
        product_ids = sorted(qty_by_product.keys())
        locked_products = (
            db.query(Product)
            .filter(Product.id.in_(product_ids))
            .order_by(Product.id.asc())
            .with_for_update()
            .all()
        )
        products_map = {p.id: p for p in locked_products}

        order_items_data = []
        total_amount = Decimal("0")

        for pid in product_ids:
            product = products_map.get(pid)
            if not product:
                raise HTTPException(status_code=404, detail=f"Product {pid} not found.")
            qty = qty_by_product[pid]
            if product.stock < qty:
                raise HTTPException(
                    status_code=400,
                    detail=f"Insufficient stock for '{product.name}'. Available: {product.stock}, requested: {qty}.",
                )
            unit_price = Decimal(str(product.price)).quantize(Decimal("0.01"))
            total_amount += unit_price * qty
            order_items_data.append((product, qty, unit_price))

        total_amount = float(total_amount)

        db_order = Order(
            farmer_id=current_user.id,
            total_amount=total_amount,
            status=OrderStatus.PLACED,
            delivery_address=order_in.delivery_address or current_user.location or "Registered Farm Address",
            razorpay_order_id=None,
            razorpay_payment_id=None,
        )
        db.add(db_order)
        db.flush()

        for product, qty, price in order_items_data:
            updated_rows = (
                db.query(Product)
                .filter(Product.id == product.id, Product.stock >= qty)
                .update(
                    {
                        Product.stock: Product.stock - qty,
                        Product.availability_status: _availability_for_stock(product.stock - qty),
                    },
                    synchronize_session=False,
                )
            )
            if updated_rows == 0:
                raise HTTPException(
                    status_code=400,
                    detail=f"Insufficient stock for '{product.name}'.",
                )
            oi = OrderItem(
                order_id=db_order.id,
                product_id=product.id,
                quantity=qty,
                price_at_purchase=float(price),
            )
            db.add(oi)

        # Remove purchased quantities only; preserve unrelated cart items.
        for item in cart_items:
            qty = qty_by_product.get(item.product_id, 0)
            if qty >= item.quantity:
                db.delete(item)
            elif qty:
                item.quantity -= qty

        db.commit()
        db.refresh(db_order)
    except HTTPException:
        db.rollback()
        raise
    except Exception:
        db.rollback()
        raise

    return format_order_response(db_order)


@router.get("/orders/my", response_model=List[OrderResponse])
def get_my_orders(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if current_user.role == UserRole.ADMIN:
        orders = db.query(Order).order_by(Order.created_at.desc()).all()
    elif current_user.role == UserRole.VENDOR:
        orders = (
            db.query(Order)
            .join(OrderItem, Order.id == OrderItem.order_id)
            .join(Product, OrderItem.product_id == Product.id)
            .filter(Product.vendor_id == current_user.id)
            .distinct()
            .order_by(Order.created_at.desc())
            .all()
        )
    else:
        orders = (
            db.query(Order)
            .filter(Order.farmer_id == current_user.id)
            .order_by(Order.created_at.desc())
            .all()
        )

    return [format_order_response(o) for o in orders]


@router.get("/orders/{id}", response_model=OrderResponse)
def get_order_by_id(
    id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    order = db.query(Order).filter(Order.id == id).first()
    if not order:
        raise HTTPException(status_code=404, detail="Order not found")

    is_farmer = order.farmer_id == current_user.id
    is_admin = current_user.role == UserRole.ADMIN
    is_order_vendor = current_user.role == UserRole.VENDOR and _vendor_owns_item_in_order(order, current_user.id)

    if not (is_farmer or is_admin or is_order_vendor):
        raise HTTPException(status_code=403, detail="Not authorized to view this order")

    return format_order_response(order)


@router.put("/orders/{id}/status", response_model=OrderResponse)
def update_order_status(
    id: int,
    status_update: OrderUpdateStatus,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    order = lock_row(db, Order, Order.id, id)
    if not order:
        raise HTTPException(status_code=404, detail="Order not found")

    if current_user.role == UserRole.FARMER and (order.farmer_id != current_user.id or status_update.status != OrderStatus.CANCELLED):
        raise HTTPException(status_code=403, detail="Farmers can only cancel their own unpaid orders.")
    if current_user.role == UserRole.VENDOR and not all(oi.product and oi.product.vendor_id == current_user.id for oi in order.items):
        raise HTTPException(status_code=403, detail="Not authorized to update this order")

    new_status = status_update.status
    allowed = ALLOWED_ORDER_TRANSITIONS.get(order.status, set())
    if new_status not in allowed:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid status transition from {order.status.value} to {new_status.value}.",
        )

    if new_status == OrderStatus.CANCELLED:
        if order.razorpay_payment_id or order.razorpay_order_id:
            raise HTTPException(status_code=409, detail="Orders with a payment session require payment reconciliation before cancellation.")
        product_ids = sorted({oi.product_id for oi in order.items})
        if product_ids:
            locked_products = (
                db.query(Product)
                .filter(Product.id.in_(product_ids))
                .order_by(Product.id.asc())
                .with_for_update()
                .all()
            )
            products_map = {p.id: p for p in locked_products}
            for oi in order.items:
                product = products_map.get(oi.product_id)
                if product:
                    product.stock += oi.quantity
                    product.availability_status = _availability_for_stock(product.stock)

    order.status = new_status
    db.commit()
    db.refresh(order)
    return format_order_response(order)
