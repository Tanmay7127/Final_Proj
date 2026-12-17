import re
from typing import List, Optional
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from sqlalchemy import or_
from backend.database import get_db
from backend.locking import lock_row
from backend.models import OrderItem, Product, User, UserRole
from backend.schemas import ProductCreate, ProductUpdate, ProductResponse
from backend.auth import get_current_user, require_roles

router = APIRouter(prefix="/api/products", tags=["Marketplace Products"])

def format_product_response(p: Product) -> ProductResponse:
    availability = getattr(p, "availability_status", None) or (
        "OUT_OF_STOCK" if p.stock <= 0 else "LOW_STOCK" if p.stock <= 15 else "IN_STOCK"
    )
    return ProductResponse(
        id=p.id,
        product_id=getattr(p, "product_id", None) or f"PROD-{p.id:04d}",
        vendor_id=p.vendor_id,
        vendor_name=p.vendor.name if p.vendor else "Verified Agro Vendor",
        name=p.name,
        category=p.category,
        description=p.description,
        price=p.price,
        stock=p.stock,
        availability_status=availability,
        image_url=p.image_url,
        created_at=p.created_at,
        updated_at=getattr(p, "updated_at", None),
    )

@router.get("", response_model=List[ProductResponse])
def get_products(
    category: Optional[str] = None,
    search: Optional[str] = None,
    db: Session = Depends(get_db),
):
    query = db.query(Product).outerjoin(User, Product.vendor_id == User.id)
    if category and category != "ALL":
        query = query.filter(Product.category == category)
    if search:
        q = f"%{search.strip()}%"
        query = query.filter(
            or_(
                Product.name.ilike(q),
                Product.description.ilike(q),
                User.name.ilike(q),
            )
        )
    products = query.order_by(Product.created_at.desc()).all()
    # Populate vendor name
    result = []
    for p in products:
        p_dict = ProductResponse.model_validate(p)
        if p.vendor:
            p_dict.vendor_name = p.vendor.name
        result.append(p_dict)
    return result

@router.get("/my", response_model=List[ProductResponse])
def get_my_products(
    current_user: User = Depends(require_roles([UserRole.VENDOR, UserRole.ADMIN])),
    db: Session = Depends(get_db),
):
    products = db.query(Product).filter(Product.vendor_id == current_user.id).all()
    return [ProductResponse.model_validate(p) for p in products]

@router.get("/{id}", response_model=ProductResponse)
def get_product_by_id(id: int, db: Session = Depends(get_db)):
    product = db.query(Product).filter(Product.id == id).first()
    if not product:
        raise HTTPException(status_code=404, detail="Product not found")
    resp = ProductResponse.model_validate(product)
    if product.vendor:
        resp.vendor_name = product.vendor.name
    return resp

def _generate_candidate_product_id(db: Session, offset: int = 0) -> str:
    max_num = 0
    for (pid,) in db.query(Product.product_id).all():
        if pid and pid.startswith("P"):
            digits = re.findall(r"\d+", pid)
            if digits:
                max_num = max(max_num, int(digits[0]))
    return f"P{max_num + 1 + offset:03d}"


@router.post("", response_model=ProductResponse, status_code=status.HTTP_201_CREATED)
def create_product(
    prod_in: ProductCreate,
    current_user: User = Depends(require_roles([UserRole.VENDOR, UserRole.ADMIN])),
    db: Session = Depends(get_db),
):
    availability = (
        "OUT_OF_STOCK" if prod_in.stock <= 0 else "LOW_STOCK" if prod_in.stock <= 15 else "IN_STOCK"
    )
    max_attempts = 1 if prod_in.product_id else 5
    for attempt in range(max_attempts):
        prod_id = prod_in.product_id or _generate_candidate_product_id(db, offset=attempt)
        product = Product(
            product_id=prod_id,
            vendor_id=current_user.id,
            name=prod_in.name,
            category=prod_in.category,
            description=prod_in.description,
            price=prod_in.price,
            stock=prod_in.stock,
            availability_status=availability,
            image_url=prod_in.image_url,
        )
        db.add(product)
        try:
            db.commit()
            db.refresh(product)
            resp = ProductResponse.model_validate(product)
            resp.vendor_name = current_user.name
            return resp
        except IntegrityError:
            db.rollback()
            if prod_in.product_id or attempt == max_attempts - 1:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="Product ID conflict. Please retry.",
                )

@router.put("/{id}", response_model=ProductResponse)
def update_product(
    id: int,
    prod_update: ProductUpdate,
    current_user: User = Depends(require_roles([UserRole.VENDOR, UserRole.ADMIN])),
    db: Session = Depends(get_db),
):
    product = lock_row(db, Product, Product.id, id)
    if not product:
        raise HTTPException(status_code=404, detail="Product not found")
    if product.vendor_id != current_user.id and current_user.role != UserRole.ADMIN:
        raise HTTPException(status_code=403, detail="Not authorized to edit this product")

    update_data = prod_update.model_dump(exclude_unset=True) if hasattr(prod_update, "model_dump") else prod_update.dict(exclude_unset=True)
    update_data = {key: value for key, value in update_data.items() if value is not None}
    for field, val in update_data.items():
        setattr(product, field, val)

    if "stock" in update_data or "availability_status" in update_data:
        product.availability_status = (
            "OUT_OF_STOCK" if product.stock <= 0 else "LOW_STOCK" if product.stock <= 15 else "IN_STOCK"
        )

    db.commit()
    db.refresh(product)
    resp = ProductResponse.model_validate(product)
    resp.vendor_name = current_user.name
    return resp

@router.delete("/{id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_product(
    id: int,
    current_user: User = Depends(require_roles([UserRole.VENDOR, UserRole.ADMIN])),
    db: Session = Depends(get_db),
):
    product = lock_row(db, Product, Product.id, id)
    if not product:
        raise HTTPException(status_code=404, detail="Product not found")
    if product.vendor_id != current_user.id and current_user.role != UserRole.ADMIN:
        raise HTTPException(status_code=403, detail="Not authorized to delete this product")

    in_orders = db.query(OrderItem).filter(OrderItem.product_id == product.id).first()
    if in_orders:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Cannot delete product because it is referenced by existing orders.",
        )

    db.delete(product)
    db.commit()
    return None

