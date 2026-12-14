"""Demo catalogue / CRM / order data for a seller store (safe to re-run)."""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

from .extensions import db
from .models import (
    Category,
    Customer,
    CustomerAddress,
    CustomerNote,
    Expense,
    Order,
    OrderActivity,
    OrderItem,
    OrderPackingTask,
    OrderPayment,
    OrderStatusHistory,
    Product,
    Seller,
    Shipment,
    ShipmentParcel,
    ShipmentTrackingEvent,
    Store,
)

DEMO_EMAIL = "fasalmuhammed386@gmail.com"
DEMO_MARKER_SKU = "DEMO-PARA-500"

PACKING_TASKS = (
    ("check_product", "Check selected product"),
    ("verify_variation", "Verify size, colour or variation"),
    ("verify_quantity", "Verify quantity"),
    ("check_condition", "Check product condition"),
    ("include_invoice", "Include invoice if required"),
    ("include_thank_you", "Include thank-you card if required"),
    ("pack_parcel", "Pack the parcel"),
)

CATEGORIES = [
    ("Medicines", "OTC tablets, syrups and capsules"),
    ("Personal Care", "Hygiene and daily care"),
    ("Wellness", "Vitamins and health drinks"),
    ("Baby Care", "Infant and maternity essentials"),
]

PRODUCTS = [
    # name, sku, category, cost, sell, stock, low_alert, barcode, type, supplier
    ("Paracetamol 500mg (10 tabs)", "DEMO-PARA-500", "Medicines", "18.00", "35.00", 240, 40, "8901001100011", "otc", "MedSupply Co"),
    ("Amoxicillin 250mg (10 caps)", "DEMO-AMOX-250", "Medicines", "42.00", "85.00", 90, 15, "8901001100028", "prescription", "MedSupply Co"),
    ("Cough Syrup 100ml", "DEMO-COUGH-100", "Medicines", "55.00", "110.00", 65, 12, "8901001100035", "otc", "AyurCare Distributors"),
    ("ORS Sachet (Box of 20)", "DEMO-ORS-20", "Medicines", "80.00", "140.00", 48, 10, "8901001100042", "otc", "MedSupply Co"),
    ("Hand Sanitizer 200ml", "DEMO-SANI-200", "Personal Care", "45.00", "89.00", 120, 25, "8901001100059", "hygiene", "CleanLife Pvt Ltd"),
    ("Antiseptic Liquid 100ml", "DEMO-ANTI-100", "Personal Care", "38.00", "75.00", 80, 15, "8901001100066", "hygiene", "CleanLife Pvt Ltd"),
    ("Vitamin C 500mg (60 tabs)", "DEMO-VITC-60", "Wellness", "95.00", "199.00", 55, 10, "8901001100073", "supplement", "NutriPlus India"),
    ("Multivitamin Syrup 200ml", "DEMO-MULTI-200", "Wellness", "110.00", "220.00", 40, 8, "8901001100080", "supplement", "NutriPlus India"),
    ("Baby Diaper Pack (M, 42)", "DEMO-DIAP-M42", "Baby Care", "320.00", "499.00", 28, 6, "8901001100097", "baby", "BabyFirst Traders"),
    ("Infant Formula 400g", "DEMO-FORM-400", "Baby Care", "380.00", "575.00", 22, 5, "8901001100103", "baby", "BabyFirst Traders"),
]

# Package measurements used by the demo catalogue and parcel calculator.
# Values are weight in kg, then length / width / height in cm.
PRODUCT_MEASUREMENTS = {
    "DEMO-PARA-500": ("0.025", "10", "6", "2"),
    "DEMO-AMOX-250": ("0.030", "10", "6", "2"),
    "DEMO-COUGH-100": ("0.145", "12", "5", "5"),
    "DEMO-ORS-20": ("0.220", "14", "10", "8"),
    "DEMO-SANI-200": ("0.235", "16", "6", "6"),
    "DEMO-ANTI-100": ("0.125", "12", "5", "5"),
    "DEMO-VITC-60": ("0.090", "9", "6", "6"),
    "DEMO-MULTI-200": ("0.245", "15", "6", "6"),
    "DEMO-DIAP-M42": ("1.200", "36", "26", "16"),
    "DEMO-FORM-400": ("0.520", "14", "14", "13"),
}

CUSTOMERS = [
    {
        "name": "Aisha Rahman",
        "phone": "+919876500101",
        "email": "aisha.rahman@example.com",
        "address": "12 MG Road, Near City Hospital",
        "city": "Kozhikode",
        "state": "Kerala",
        "pincode": "673001",
        "notes": "Prefers evening delivery",
        "note": "Regular for fever meds; confirm stock of syrups.",
    },
    {
        "name": "Rahul Menon",
        "phone": "+919876500102",
        "email": "rahul.menon@example.com",
        "address": "45 Beach Road",
        "city": "Kozhikode",
        "state": "Kerala",
        "pincode": "673032",
        "notes": None,
        "note": "Pays via UPI; asks for invoice PDF.",
    },
    {
        "name": "Fatima Beevi",
        "phone": "+919876500103",
        "email": "fatima.beevi@example.com",
        "address": "88 Bypass Junction",
        "city": "Malappuram",
        "state": "Kerala",
        "pincode": "676505",
        "notes": "Senior citizen — pack carefully",
        "note": "Often needs home delivery to Malappuram.",
    },
    {
        "name": "Vivek Nair",
        "phone": "+919876500104",
        "email": "vivek.nair@example.com",
        "address": "7 Cyberpark Lane",
        "city": "Kozhikode",
        "state": "Kerala",
        "pincode": "673016",
        "notes": None,
        "note": "Pickup customer; works nearby.",
    },
    {
        "name": "Sneha Das",
        "phone": "+919876500105",
        "email": "sneha.das@example.com",
        "address": "21 Lake View Colony",
        "city": "Kannur",
        "state": "Kerala",
        "pincode": "670001",
        "notes": "WhatsApp updates OK",
        "note": "Baby-care buyer; remind about formula expiry dates.",
    },
]

EXPENSES = [
    ("product_purchase", None, "4500.00", 12, "Weekly medicine stock refill"),
    ("packaging", None, "320.00", 8, "Medicine bags and labels"),
    ("shipping", None, "780.00", 5, "India Post parcel batch"),
    ("marketing", None, "500.00", 3, "Local WhatsApp promotion"),
    ("other", "Shop rent share", "2500.00", 1, "November rent contribution"),
]


def _utc(days_ago: int = 0, hour: int = 10) -> datetime:
    base = datetime.now(timezone.utc).replace(minute=15, second=0, microsecond=0) - timedelta(days=days_ago)
    return base.replace(hour=hour)


def _money(value) -> Decimal:
    return Decimal(str(value))


def _ensure_categories(store_id: int) -> dict[str, Category]:
    by_name: dict[str, Category] = {}
    for name, description in CATEGORIES:
        row = Category.query.filter_by(store_id=store_id, name=name).first()
        if not row:
            row = Category(store_id=store_id, name=name, description=description, is_active=True)
            db.session.add(row)
            db.session.flush()
        by_name[name] = row
    return by_name


def _ensure_products(store_id: int, categories: dict[str, Category]) -> dict[str, Product]:
    by_sku: dict[str, Product] = {}
    for name, sku, cat, cost, sell, stock, low, barcode, ptype, supplier in PRODUCTS:
        row = Product.query.filter_by(store_id=store_id, sku=sku).first()
        if not row:
            row = Product(
                store_id=store_id,
                name=name,
                sku=sku,
                description=f"Demo pharmacy item — {name}",
                category_id=categories[cat].id,
                barcode=barcode,
                product_type=ptype,
                supplier_name=supplier,
                cost_price=_money(cost),
                selling_price=_money(sell),
                currency="INR",
                stock_quantity=stock,
                reserved_quantity=0,
                damaged_quantity=0,
                missing_quantity=0,
                pending_inspection_quantity=0,
                low_stock_alert=low,
                is_active=True,
            )
            db.session.add(row)
            db.session.flush()
        measurements = PRODUCT_MEASUREMENTS.get(sku)
        if measurements:
            for field, value in zip(
                ("shipping_weight", "shipping_length", "shipping_width", "shipping_height"),
                measurements,
            ):
                if getattr(row, field) is None:
                    setattr(row, field, _money(value))
        by_sku[sku] = row
    return by_sku


def _ensure_customers(store: Store, seller_id: int) -> dict[str, Customer]:
    by_phone: dict[str, Customer] = {}
    for raw in CUSTOMERS:
        row = Customer.query.filter_by(store_id=store.id, phone=raw["phone"]).first()
        if not row:
            row = Customer(
                store_id=store.id,
                name=raw["name"],
                phone=raw["phone"],
                email=raw["email"],
                address=raw["address"],
                city=raw["city"],
                state=raw["state"],
                pincode=raw["pincode"],
                notes=raw["notes"],
                is_active=True,
            )
            db.session.add(row)
            db.session.flush()
            db.session.add(CustomerAddress(
                customer_id=row.id,
                label="Home",
                recipient_name=raw["name"],
                phone=raw["phone"].replace("+91", ""),
                address_line=raw["address"],
                city=raw["city"],
                district=raw["city"],
                state=raw["state"],
                pincode=raw["pincode"],
                country="India",
                is_default=True,
            ))
            db.session.add(CustomerNote(
                customer_id=row.id,
                note=raw["note"],
                created_by=seller_id,
            ))
        by_phone[raw["phone"]] = row
    return by_phone


def _add_packing_tasks(order_id: int, completed: bool = False, seller_id: int | None = None, at: datetime | None = None):
    for key, label in PACKING_TASKS:
        db.session.add(OrderPackingTask(
            order_id=order_id,
            task_key=key,
            label=label,
            completed=completed,
            completed_by=seller_id if completed else None,
            completed_at=at if completed else None,
        ))


def _create_order(
    *,
    store: Store,
    seller_id: int,
    customer: Customer,
    order_number: str,
    status: str,
    payment_method: str,
    delivery_method: str,
    created_at: datetime,
    lines: list[tuple[Product, int]],
    shipping_charge: str = "0.00",
    discount: str = "0.00",
    paid_amount: str | None = None,
    with_shipment: bool = False,
    shipment_status: str = "in_transit",
):
    if Order.query.filter_by(store_id=store.id, order_number=order_number).first():
        return False

    subtotal = sum((_money(p.selling_price) * qty for p, qty in lines), Decimal("0"))
    ship = _money(shipping_charge)
    disc = _money(discount)
    total = subtotal - disc + ship

    order = Order(
        store_id=store.id,
        customer_id=customer.id,
        order_number=order_number,
        order_source="manual",
        status=status,
        payment_status="unpaid",
        payment_method=payment_method,
        delivery_method=delivery_method,
        subtotal=subtotal,
        discount_amount=disc,
        shipping_charge=ship,
        additional_charge=Decimal("0"),
        total_amount=total,
        currency="INR",
        shipping_name=customer.name,
        shipping_phone=customer.phone,
        shipping_email=customer.email,
        shipping_address=customer.address,
        shipping_city=customer.city,
        shipping_state=customer.state,
        shipping_pincode=customer.pincode,
        shipping_country="India",
        notes="Demo order",
        stock_reserved=status in ("confirmed", "processing", "ready_to_pack", "packed"),
        created_at=created_at,
        updated_at=created_at,
    )
    db.session.add(order)
    db.session.flush()

    for product, qty in lines:
        unit = _money(product.selling_price)
        db.session.add(OrderItem(
            order_id=order.id,
            product_id=product.id,
            product_name=product.name,
            sku=product.sku,
            barcode_snapshot=product.barcode,
            quantity=qty,
            unit_price=unit,
            discount_amount=Decimal("0"),
            line_total=unit * qty,
        ))
        # Adjust live stock for active / fulfilled demo orders
        if status in ("confirmed", "processing", "ready_to_pack", "packed"):
            product.reserved_quantity = (product.reserved_quantity or 0) + qty
        elif status in ("shipped", "out_for_delivery", "delivered"):
            product.stock_quantity = max(0, (product.stock_quantity or 0) - qty)

    _add_packing_tasks(
        order.id,
        completed=status in ("packed", "shipped", "out_for_delivery", "delivered"),
        seller_id=seller_id,
        at=created_at + timedelta(hours=1),
    )

    history = [("new", created_at - timedelta(hours=3))]
    if status != "draft":
        path = {
            "confirmed": ["confirmed"],
            "processing": ["confirmed", "processing"],
            "ready_to_pack": ["confirmed", "processing", "ready_to_pack"],
            "packed": ["confirmed", "processing", "ready_to_pack", "packed"],
            "shipped": ["confirmed", "processing", "ready_to_pack", "packed", "shipped"],
            "out_for_delivery": ["confirmed", "processing", "ready_to_pack", "packed", "shipped", "out_for_delivery"],
            "delivered": ["confirmed", "processing", "ready_to_pack", "packed", "shipped", "out_for_delivery", "delivered"],
            "draft": [],
        }.get(status, [status])
        prev = "new"
        for i, step in enumerate(path):
            at = created_at - timedelta(hours=max(0, len(path) - i - 1))
            db.session.add(OrderStatusHistory(
                order_id=order.id,
                previous_status=prev,
                new_status=step,
                changed_by=seller_id,
                notes=f"Demo: moved to {step}",
                changed_at=at,
            ))
            prev = step
        history.extend(path)

    db.session.add(OrderActivity(
        order_id=order.id,
        activity_type="order_created",
        description=f"Demo order {order_number} created.",
        created_by=seller_id,
        created_at=created_at - timedelta(hours=3),
    ))

    if paid_amount is not None:
        amount = _money(paid_amount)
        if amount > 0:
            db.session.add(OrderPayment(
                order_id=order.id,
                kind="payment",
                amount=amount,
                payment_method=payment_method if payment_method != "cod" else "upi",
                status="completed",
                transaction_reference=f"DEMO-{order_number}",
                notes="Demo payment",
                recorded_by=seller_id,
                payment_date=created_at + timedelta(minutes=20),
            ))
            if amount >= total:
                order.payment_status = "paid"
            else:
                order.payment_status = "partially_paid"
        elif payment_method == "cod":
            order.payment_status = "cod_not_collected"
        else:
            order.payment_status = "unpaid"
    elif payment_method == "cod":
        order.payment_status = "cod_not_collected"

    if with_shipment:
        shipment = Shipment(
            order_id=order.id,
            provider="indiapost",
            courier_name="India Post",
            service_name="Speed Post",
            booking_status="booked",
            shipping_charge=ship,
            booked_at=created_at + timedelta(hours=2),
            tracking_number=f"IPDEMO{order.id:06d}IN",
            tracking_url="https://www.indiapost.gov.in/",
            tracking_status=shipment_status,
            last_tracking_update=created_at + timedelta(hours=6),
            created_at=created_at + timedelta(hours=2),
        )
        db.session.add(shipment)
        db.session.flush()
        db.session.add(ShipmentParcel(
            shipment_id=shipment.id,
            parcel_number=1,
            weight=Decimal("0.450"),
            weight_unit="kg",
            length=Decimal("20"),
            width=Decimal("12"),
            height=Decimal("8"),
            package_type="parcel",
        ))
        db.session.add(ShipmentTrackingEvent(
            shipment_id=shipment.id,
            status="booked",
            description="Shipment booked at origin facility",
            location=store.name or "Origin",
            source="manual",
            occurred_at=created_at + timedelta(hours=2),
            created_by=seller_id,
        ))
        if shipment_status in ("in_transit", "out_for_delivery", "delivered"):
            db.session.add(ShipmentTrackingEvent(
                shipment_id=shipment.id,
                status="in_transit",
                description="Item departed from sorting hub",
                location="Kozhikode NSH",
                source="manual",
                occurred_at=created_at + timedelta(hours=8),
                created_by=seller_id,
            ))
        if shipment_status == "delivered":
            db.session.add(ShipmentTrackingEvent(
                shipment_id=shipment.id,
                status="delivered",
                description="Delivered to recipient",
                location=customer.city or "Destination",
                source="manual",
                occurred_at=created_at + timedelta(days=1),
                created_by=seller_id,
            ))
    return True


def _ensure_expenses(store_id: int, seller_id: int) -> int:
    added = 0
    today = date.today()
    for category, custom, amount, days_ago, note in EXPENSES:
        expense_date = today - timedelta(days=days_ago)
        exists = Expense.query.filter_by(
            store_id=store_id,
            category=category,
            expense_date=expense_date,
            note=note,
        ).first()
        if exists:
            continue
        db.session.add(Expense(
            store_id=store_id,
            category=category,
            custom_category=custom,
            amount=_money(amount),
            currency="INR",
            expense_date=expense_date,
            note=note,
            created_by=seller_id,
        ))
        added += 1
    return added


def seed_demo_for_email(email: str = DEMO_EMAIL) -> dict:
    """Populate demo business data for the given seller email. Idempotent."""
    seller = Seller.query.filter_by(email=email).first()
    if not seller:
        raise ValueError(f"No seller found for {email}")

    store = Store.query.filter_by(seller_id=seller.id).order_by(Store.id.asc()).first()
    if not store:
        raise ValueError(f"Seller {email} has no store")

    # Fill sparse store profile for a nicer demo UI
    if not store.owner_name:
        store.owner_name = seller.name
    if not store.contact_number:
        store.contact_number = seller.number
    if not (store.address or "").strip():
        store.address = "Sulaikka Pharmacy, Near Medical College, Kozhikode, Kerala 673008"

    already = Product.query.filter_by(store_id=store.id, sku=DEMO_MARKER_SKU).first() is not None

    categories = _ensure_categories(store.id)
    products = _ensure_products(store.id, categories)
    customers = _ensure_customers(store, seller.id)
    expense_added = _ensure_expenses(store.id, seller.id)

    orders_added = 0
    demo_orders = [
        dict(
            order_number="ORD-0001-DEMO0001",
            customer=customers["+919876500101"],
            status="delivered",
            payment_method="upi",
            delivery_method="delivery",
            created_at=_utc(10, 11),
            lines=[(products["DEMO-PARA-500"], 2), (products["DEMO-COUGH-100"], 1)],
            shipping_charge="40.00",
            paid_amount="full",
            with_shipment=True,
            shipment_status="delivered",
        ),
        dict(
            order_number="ORD-0001-DEMO0002",
            customer=customers["+919876500102"],
            status="delivered",
            payment_method="cash",
            delivery_method="customer_pickup",
            created_at=_utc(7, 16),
            lines=[(products["DEMO-VITC-60"], 1), (products["DEMO-SANI-200"], 2)],
            shipping_charge="0.00",
            paid_amount="full",
            with_shipment=False,
        ),
        dict(
            order_number="ORD-0001-DEMO0003",
            customer=customers["+919876500103"],
            status="out_for_delivery",
            payment_method="cod",
            delivery_method="delivery",
            created_at=_utc(2, 9),
            lines=[(products["DEMO-MULTI-200"], 1), (products["DEMO-ORS-20"], 1)],
            shipping_charge="55.00",
            paid_amount="0",
            with_shipment=True,
            shipment_status="out_for_delivery",
        ),
        dict(
            order_number="ORD-0001-DEMO0004",
            customer=customers["+919876500105"],
            status="shipped",
            payment_method="upi",
            delivery_method="delivery",
            created_at=_utc(1, 14),
            lines=[(products["DEMO-DIAP-M42"], 1), (products["DEMO-FORM-400"], 1)],
            shipping_charge="70.00",
            paid_amount="full",
            with_shipment=True,
            shipment_status="in_transit",
        ),
        dict(
            order_number="ORD-0001-DEMO0005",
            customer=customers["+919876500104"],
            status="processing",
            payment_method="upi",
            delivery_method="local_handover",
            created_at=_utc(0, 10),
            lines=[(products["DEMO-AMOX-250"], 1), (products["DEMO-ANTI-100"], 1)],
            shipping_charge="0.00",
            paid_amount="full",
            with_shipment=False,
        ),
        dict(
            order_number="ORD-0001-DEMO0006",
            customer=customers["+919876500101"],
            status="confirmed",
            payment_method="cod",
            delivery_method="delivery",
            created_at=_utc(0, 13),
            lines=[(products["DEMO-PARA-500"], 4), (products["DEMO-SANI-200"], 1)],
            shipping_charge="35.00",
            paid_amount="0",
            with_shipment=False,
        ),
        dict(
            order_number="ORD-0001-DEMO0007",
            customer=customers["+919876500102"],
            status="draft",
            payment_method="upi",
            delivery_method="delivery",
            created_at=_utc(0, 15),
            lines=[(products["DEMO-VITC-60"], 2)],
            shipping_charge="40.00",
            paid_amount=None,
            with_shipment=False,
        ),
    ]

    for spec in demo_orders:
        paid = spec.pop("paid_amount")
        lines = spec["lines"]
        total = sum((_money(p.selling_price) * qty for p, qty in lines), Decimal("0"))
        total = total - _money(spec.get("discount", "0")) + _money(spec.get("shipping_charge", "0"))
        if paid == "full":
            paid_amount = str(total)
        elif paid is None:
            paid_amount = None
        else:
            paid_amount = paid
        if _create_order(store=store, seller_id=seller.id, paid_amount=paid_amount, **spec):
            orders_added += 1

    db.session.commit()
    return {
        "seller_id": seller.id,
        "store_id": store.id,
        "store_name": store.name,
        "email": email,
        "already_had_marker": already,
        "categories": len(categories),
        "products": len(products),
        "customers": len(customers),
        "orders_added": orders_added,
        "expenses_added": expense_added,
        "product_count": Product.query.filter_by(store_id=store.id).count(),
        "customer_count": Customer.query.filter_by(store_id=store.id).count(),
        "order_count": Order.query.filter_by(store_id=store.id).count(),
        "expense_count": Expense.query.filter_by(store_id=store.id).count(),
    }
