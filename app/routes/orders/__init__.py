"""Authenticated, store-scoped order management API."""
import csv
import hashlib
from html import escape
import io
import json
import re
import secrets
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal, InvalidOperation
from email_validator import EmailNotValidError, validate_email
from flask import Blueprint, current_app, jsonify, make_response, request
from flask_jwt_extended import get_jwt_identity, jwt_required
from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import selectinload
from app.extensions import db
from app.models import (
    Category,
    Customer,
    CustomerAddress,
    CustomerCommunication,
    Order,
    OrderActivity,
    OrderItem,
    OrderPackingTask,
    OrderPayment,
    OrderReturn,
    OrderStatusHistory,
    Product,
    ProductVariation,
    Seller,
    Shipment,
    ShipmentTrackingEvent,
    StockMovement,
    Store,
    WhatsAppMessage,
)

order_bp = Blueprint("order", __name__, url_prefix="/order")

ORDER_STATUSES = (
    "draft", "new", "confirmed", "processing", "ready_to_pack", "packed",
    "shipped", "out_for_delivery", "delivered", "failed", "cancelled",
    "returned", "delivery_issue",
)
PAYMENT_METHODS = ("cash", "upi", "bank_transfer", "online", "cod", "other")
PAYMENT_STATUSES = (
    "unpaid", "partially_paid", "paid", "cod_not_collected",
    "refund_pending", "partially_refunded", "refunded",
)
DELIVERY_METHODS = ("delivery", "local_handover", "customer_pickup")
STATUS_TRANSITIONS = {
    "draft": {"new", "confirmed", "ready_to_pack", "cancelled"},
    "new": {"confirmed", "ready_to_pack", "cancelled"},
    "confirmed": {"processing", "cancelled", "failed"},
    "processing": {"ready_to_pack", "cancelled", "failed"},
    "ready_to_pack": {"packed", "cancelled", "failed"},
    "packed": {"shipped", "cancelled", "failed"},
    "shipped": {"out_for_delivery", "delivered", "delivery_issue", "returned", "failed"},
    "out_for_delivery": {"delivered", "delivery_issue", "returned", "failed"},
    "delivery_issue": {"shipped", "out_for_delivery", "delivered", "returned", "failed"},
    "delivered": {"returned"},
}
PACKING_TASKS = (
    ("check_product", "Check selected product"),
    ("verify_variation", "Verify size, colour or variation"),
    ("verify_quantity", "Verify quantity"),
    ("check_condition", "Check product condition"),
    ("include_invoice", "Include invoice if required"),
    ("include_thank_you", "Include thank-you card if required"),
    ("pack_parcel", "Pack the parcel"),
)
STOCK_AVAILABLE_STATUSES = ("confirmed", "processing", "ready_to_pack", "packed", "shipped", "out_for_delivery")
TERMINAL_STATUSES = ("cancelled", "returned", "failed")


def _store():
    try:
        seller_id = int(get_jwt_identity())
    except (TypeError, ValueError):
        return None
    if not db.session.get(Seller, seller_id):
        return None
    from app.routes.auth import resolve_current_store
    return resolve_current_store(seller_id)


def _error(message, status=400, **extra):
    return jsonify(error=message, **extra), status


def _body():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        raise ValueError("A JSON object is required")
    return data


def _text(value, field, limit, required=False):
    if value is None:
        value = ""
    if not isinstance(value, str):
        raise ValueError(f"{field} must be text")
    value = value.strip()
    if required and not value:
        raise ValueError(f"{field} is required")
    if len(value) > limit:
        raise ValueError(f"{field} must be at most {limit} characters")
    return value or None


def _money(value, field, default=Decimal("0")):
    if value in (None, ""):
        return default
    try:
        amount = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        raise ValueError(f"{field} must be a valid amount") from None
    if not amount.is_finite() or amount < 0 or amount > Decimal("9999999999.99"):
        raise ValueError(f"{field} must be between 0 and 9999999999.99")
    return amount.quantize(Decimal("0.01"))


def _integer(value, field, minimum=1, maximum=1_000_000):
    if isinstance(value, bool):
        raise ValueError(f"{field} must be an integer")
    try:
        result = int(value)
    except (TypeError, ValueError, OverflowError):
        raise ValueError(f"{field} must be an integer") from None
    if str(value).strip() != str(result):
        raise ValueError(f"{field} must be an integer")
    if result < minimum or result > maximum:
        raise ValueError(f"{field} must be between {minimum} and {maximum}")
    return result


def _phone(value, required=False):
    if value in (None, ""):
        if required:
            raise ValueError("customer phone is required")
        return None
    if not isinstance(value, str):
        raise ValueError("phone must be text")
    digits = re.sub(r"[\s().-]", "", value.strip())
    if re.fullmatch(r"[6-9]\d{9}", digits):
        return "+91" + digits
    if re.fullmatch(r"\+[1-9]\d{7,14}", digits):
        return digits
    raise ValueError("Enter a valid phone number with country code")


def _email(value):
    if value in (None, ""):
        return None
    try:
        return validate_email(str(value).strip(), check_deliverability=False).normalized.lower()
    except EmailNotValidError:
        raise ValueError("Enter a valid email address") from None


def _available(stock):
    return max(
        0,
        stock.stock_quantity - stock.reserved_quantity - stock.damaged_quantity
        - stock.missing_quantity - stock.pending_inspection_quantity,
    )


def _active_customer(store_id, customer_id):
    if customer_id in (None, ""):
        return None
    try:
        customer_id = _integer(customer_id, "customer_id")
    except ValueError:
        raise
    customer = Customer.query.filter_by(
        id=customer_id, store_id=store_id, is_active=True
    ).first()
    if not customer:
        raise ValueError("Customer not found in your store")
    return customer


def _resolve_customer(store, payload, customer_id=None):
    customer = _active_customer(store.id, customer_id)
    if customer:
        return customer
    customer_payload = payload.get("customer")
    if not isinstance(customer_payload, dict):
        raise ValueError("Select an existing customer or provide customer details")
    name = _text(customer_payload.get("name"), "customer name", 150, required=True)
    phone = _phone(customer_payload.get("phone"), required=True)
    email = _email(customer_payload.get("email"))
    customer = Customer.query.filter_by(store_id=store.id, phone=phone, is_active=True).first()
    if customer:
        return customer
    customer = Customer(
        store_id=store.id,
        name=name,
        phone=phone,
        email=email,
        alternative_phone=_phone(customer_payload.get("alternative_phone")),
    )
    db.session.add(customer)
    db.session.flush()
    return customer


def _address_snapshot(order, customer, payload, delivery_method):
    address_id = payload.get("address_id")
    address_payload = payload.get("delivery_address")
    if address_id:
        try:
            address_id = _integer(address_id, "address_id")
        except ValueError:
            raise
        address = CustomerAddress.query.join(Customer).filter(
            CustomerAddress.id == address_id,
            CustomerAddress.customer_id == customer.id,
            Customer.store_id == order.store_id,
            Customer.is_active.is_(True),
        ).first()
        if not address:
            raise ValueError("Select a saved address belonging to this customer")
        fields = {
            "shipping_name": address.recipient_name,
            "shipping_phone": address.phone,
            "shipping_email": customer.email,
            "shipping_address": ", ".join(filter(None, [
                address.address_line, address.locality, address.district,
            ])),
            "shipping_city": address.city,
            "shipping_state": address.state,
            "shipping_pincode": address.pincode,
            "shipping_country": address.country,
        }
    elif delivery_method == "delivery":
        if not isinstance(address_payload, dict):
            raise ValueError("Delivery address is required for delivery orders")
        recipient = _text(address_payload.get("recipient_name") or customer.name, "recipient name", 150, required=True)
        phone = _phone(address_payload.get("phone") or customer.phone, required=True)
        address_line = _text(address_payload.get("address_line"), "address", 255, required=True)
        city = _text(address_payload.get("city"), "city", 100)
        state = _text(address_payload.get("state"), "state", 100)
        pincode = _text(address_payload.get("pincode"), "pincode", 10, required=True)
        if not re.fullmatch(r"\d{6}", pincode):
            raise ValueError("pincode must contain exactly 6 digits")
        district = _text(address_payload.get("district"), "district", 100)
        landmark = _text(address_payload.get("landmark"), "landmark", 255)
        fields = {
            "shipping_name": recipient,
            "shipping_phone": phone,
            "shipping_email": customer.email,
            "shipping_address": ", ".join(filter(None, [
                address_line,
                landmark,
                district,
                _text(address_payload.get("locality"), "locality", 255),
            ])),
            "shipping_city": city or None,
            "shipping_state": state or None,
            "shipping_pincode": pincode,
            "shipping_country": _text(address_payload.get("country"), "country", 100) or "India",
        }
        if address_payload.get("save_address") is True and city and state:
            saved = CustomerAddress(
                customer_id=customer.id,
                label=_text(address_payload.get("label"), "address label", 50) or "Home",
                recipient_name=recipient,
                phone=phone,
                address_line=address_line,
                locality=landmark or _text(address_payload.get("locality"), "locality", 255),
                city=city,
                district=_text(address_payload.get("district"), "district", 100),
                state=state,
                pincode=pincode,
                country=fields["shipping_country"],
                is_default=not bool(customer.address),
            )
            db.session.add(saved)
        customer.address = fields["shipping_address"]
        customer.city, customer.state, customer.pincode = city, state, pincode
    else:
        fields = {
            "shipping_name": customer.name,
            "shipping_phone": customer.phone,
            "shipping_email": customer.email,
            "shipping_address": None,
            "shipping_city": None,
            "shipping_state": None,
            "shipping_pincode": None,
            "shipping_country": "India",
        }
    for key, value in fields.items():
        setattr(order, key, value)


def _shipping_label_snapshot(order, store, payload, item_data):
    parcel = payload.get("parcel") or {}
    if not isinstance(parcel, dict):
        raise ValueError("parcel must be an object")

    def measurement(key, maximum):
        value = parcel.get(key)
        if value in (None, ""):
            return None
        try:
            number = Decimal(str(value))
        except (InvalidOperation, TypeError, ValueError):
            raise ValueError(f"Parcel {key} must be a positive number") from None
        if not number.is_finite() or number <= 0 or number > maximum:
            raise ValueError(f"Parcel {key} must be greater than 0 and no more than {maximum}")
        return str(number.normalize())

    weight = measurement("weight", Decimal("500")) or "0.5"
    provider = _text(payload.get("shipping_provider"), "shipping provider", 50)
    service_code = _text(payload.get("shipping_service"), "shipping service", 50)
    service_names = {
        "SP": "Speed Post", "BP": "Business Parcel",
        "RL": "Registered Letter", "RP": "Registered Parcel",
    }
    provider_names = {"indiapost": "India Post", "dtdc": "DTDC"}
    if provider and provider != "indiapost":
        service_name = provider_names.get(provider, provider.upper()) + " parcel service"
    else:
        service_name = service_names.get(service_code, "Demo shipping service")
    shipment_barcode = f"DEMO-AWB-{order.id:010d}"
    return {
        "version": 1,
        "label_type": "demo",
        "created_at": order.created_at.isoformat() if order.created_at else datetime.now(timezone.utc).isoformat(),
        "order": {"number": order.order_number, "barcode": order.order_number},
        "carrier": {
            "mode": "demo",
            "provider": provider,
            "courier_name": provider_names.get(provider),
            "service_code": service_code,
            "service_name": service_name,
            "tracking_number": shipment_barcode,
            "label_id": None,
            "label_url": None,
        },
        "barcodes": {
            "order": {"symbology": "CODE39", "value": order.order_number},
            "shipment": {"symbology": "CODE39", "value": shipment_barcode},
        },
        "sender": {
            "name": store.name,
            "contact_name": store.owner_name,
            "phone": store.contact_number,
            "email": store.seller.email if store.seller else None,
            "address": store.address,
        },
        "recipient": {
            "name": order.shipping_name,
            "phone": order.shipping_phone,
            "email": order.shipping_email,
            "address": order.shipping_address,
            "city": order.shipping_city,
            "state": order.shipping_state,
            "pincode": order.shipping_pincode,
            "country": order.shipping_country,
        },
        "parcel": {
            "weight": weight,
            "weight_unit": "kg",
            "length": measurement("length", Decimal("500")),
            "width": measurement("width", Decimal("500")),
            "height": measurement("height", Decimal("500")),
            "dimension_unit": "cm",
        },
        "items": [{
            "name": row.get("product_name") or row["product"].name,
            "sku": row.get("sku"),
            "variation": row["variation_snapshot"],
            "quantity": row["quantity"],
        } for row in item_data],
    }


def _item_data(store_id, raw):
    if not isinstance(raw, dict):
        raise ValueError("Each item must be an object")
    product_id = _integer(raw.get("product_id"), "product_id")
    product = Product.query.filter_by(
        id=product_id, store_id=store_id, is_active=True
    ).with_for_update().first()
    if not product:
        raise ValueError("Product not found in your store")
    variation_id = raw.get("variation_id")
    variation = None
    if product.variations:
        if not variation_id:
            raise ValueError(f"Select a variation for {product.name}")
        variation_id = _integer(variation_id, "variation_id")
        variation = ProductVariation.query.filter_by(
            id=variation_id, product_id=product.id, store_id=store_id, is_active=True
        ).with_for_update().first()
        if not variation:
            raise ValueError(f"Variation not found for {product.name}")
    elif variation_id:
        raise ValueError(f"{product.name} does not have variations")
    stock = variation or product
    quantity = _integer(raw.get("quantity"), "quantity")
    if quantity > _available(stock):
        raise ValueError(
            f"Only {_available(stock)} available for {product.name}"
            + (f" ({variation.name}: {variation.value})" if variation else "")
        )
    default_price = variation.selling_price if variation and variation.selling_price is not None else product.selling_price
    unit_price = _money(raw.get("unit_price", default_price), "unit_price")
    discount = _money(raw.get("discount_amount"), "item discount")
    line_total = unit_price * quantity - discount
    if line_total < 0:
        raise ValueError("Item discount cannot exceed the item subtotal")
    return {
        "product": product,
        "variation": variation,
        "quantity": quantity,
        "unit_price": unit_price,
        "discount": discount,
        "line_total": line_total.quantize(Decimal("0.01")),
        "variation_snapshot": f"{variation.name}: {variation.value}" if variation else None,
        "sku": variation.sku if variation else product.sku,
        "barcode": variation.barcode if variation else product.barcode,
    }


def _item_stock(order_item):
    product = Product.query.filter_by(
        id=order_item.product_id, store_id=order_item.order.store_id
    ).with_for_update().first()
    if not product:
        return None
    if order_item.variation_id:
        variation = ProductVariation.query.filter_by(
            id=order_item.variation_id,
            product_id=product.id,
            store_id=order_item.order.store_id,
        ).with_for_update().first()
        return variation
    return product


def _record_movement(order, item, stock, action):
    key = f"order:{order.id}:{action}:item:{item.id}"
    if StockMovement.query.filter_by(store_id=order.store_id, idempotency_key=key).first():
        return
    previous = stock.stock_quantity
    if action == "reserve":
        stock.reserved_quantity += item.quantity
        movement_type = "order_reserved"
    elif action == "release":
        stock.reserved_quantity = max(0, stock.reserved_quantity - item.quantity)
        movement_type = "order_reservation_released"
    elif action == "sale":
        if item.quantity > stock.stock_quantity:
            raise ValueError("Insufficient physical stock to ship this order")
        stock.stock_quantity -= item.quantity
        stock.reserved_quantity = max(0, stock.reserved_quantity - item.quantity)
        movement_type = "order_sale"
    else:
        raise ValueError("Unsupported stock action")
    db.session.add(StockMovement(
        store_id=order.store_id,
        product_id=item.product_id,
        variation_id=item.variation_id,
        movement_type=movement_type,
        quantity=item.quantity,
        previous_quantity=previous,
        updated_quantity=stock.stock_quantity,
        reason=f"Order {order.order_number}",
        related_order_id=order.id,
        idempotency_key=key,
    ))


def _reserve_order(order):
    if order.stock_reserved:
        return
    for item in order.items:
        stock = _item_stock(item)
        if not stock or item.quantity > _available(stock):
            raise ValueError(f"Insufficient stock to confirm order {order.order_number}")
    for item in order.items:
        _record_movement(order, item, _item_stock(item), "reserve")
    order.stock_reserved = True


def _release_order(order):
    if not order.stock_reserved:
        return
    for item in order.items:
        stock = _item_stock(item)
        if stock:
            _record_movement(order, item, stock, "release")
    order.stock_reserved = False


def _ship_order(order):
    sale_movements = StockMovement.query.filter_by(
        store_id=order.store_id,
        related_order_id=order.id,
        movement_type="order_sale",
    ).count()
    if sale_movements == len(order.items):
        order.stock_reserved = False
        return
    if sale_movements:
        raise ValueError("Order inventory history is incomplete; shipping requires review")
    if not order.stock_reserved:
        _reserve_order(order)
    for item in order.items:
        stock = _item_stock(item)
        if not stock:
            raise ValueError("A product in this order is no longer available")
        if item.quantity > stock.stock_quantity:
            raise ValueError("Insufficient physical stock to ship this order")
    for item in order.items:
        _record_movement(order, item, _item_stock(item), "sale")
    order.stock_reserved = False


def _payment_totals(order):
    payments = OrderPayment.query.filter_by(order_id=order.id).all()
    paid = sum(
        (Decimal(row.amount) for row in payments if row.kind == "payment" and row.status == "completed"),
        Decimal("0"),
    )
    refunded = sum(
        (Decimal(row.amount) for row in payments if row.kind == "refund" and row.status == "completed"),
        Decimal("0"),
    )
    pending_refunds = any(row.kind == "refund" and row.status == "pending" for row in payments)
    net = max(Decimal("0"), paid - refunded)
    total = Decimal(order.total_amount or 0)
    if pending_refunds:
        status = "refund_pending"
    elif paid > 0 and refunded >= paid:
        status = "refunded"
    elif refunded > 0:
        status = "partially_refunded"
    elif total > 0 and net >= total:
        status = "paid"
    elif net > 0:
        status = "partially_paid"
    elif order.payment_method == "cod":
        status = "cod_not_collected"
    else:
        status = "unpaid"
    order.payment_status = status
    return {"amount_paid": net, "amount_due": max(Decimal("0"), total - net), "refunded_amount": refunded, "payment_status": status}


def _activity(order, seller_id, activity_type, description, details=None):
    db.session.add(OrderActivity(
        order_id=order.id,
        activity_type=activity_type,
        description=description,
        details=details,
        created_by=seller_id,
    ))


def _status(order, new_status, seller_id, notes=None):
    if new_status not in ORDER_STATUSES:
        raise ValueError("Unsupported order status")
    current = "new" if order.status == "pending" else order.status
    if current == new_status:
        return False
    if new_status not in STATUS_TRANSITIONS.get(current, set()):
        raise ValueError(f"Order cannot move from {current} to {new_status}")
    if new_status in ("confirmed", "ready_to_pack"):
        _reserve_order(order)
    elif new_status in ("cancelled", "failed"):
        _release_order(order)
    elif new_status == "shipped":
        _ship_order(order)
    order.status = new_status
    db.session.add(OrderStatusHistory(
        order_id=order.id,
        previous_status=current,
        new_status=new_status,
        changed_by=seller_id,
        notes=notes,
    ))
    _activity(order, seller_id, "status_changed", f"Order status changed from {current} to {new_status}.", {
        "previous_status": current, "new_status": new_status, "notes": notes,
    })
    _queue_status_customer_update(order, seller_id)
    return True


def _json_order(order, include_history=False):
    payment = _payment_totals(order)
    result = {
        "id": order.id,
        "order_number": order.order_number,
        "order_source": order.order_source,
        "status": "new" if order.status == "pending" else order.status,
        "payment_status": payment["payment_status"],
        "payment_method": order.payment_method,
        "delivery_method": order.delivery_method,
        "customer": {
            "id": order.customer.id if order.customer else None,
            "customer_id": f"CUS-{order.customer.id:06d}" if order.customer else None,
            "name": order.customer.name if order.customer else order.shipping_name,
            "phone": order.customer.phone if order.customer else order.shipping_phone,
            "email": order.customer.email if order.customer else order.shipping_email,
        },
        "items": [{
            "id": item.id,
            "product_id": item.product_id,
            "variation_id": item.variation_id,
            "product_name": item.product_name,
            "sku": item.sku,
            "barcode": item.barcode_snapshot,
            "variation": item.variation_snapshot,
            "quantity": item.quantity,
            "returned_quantity": item.returned_quantity or 0,
            "returnable_quantity": max(0, item.quantity - (item.returned_quantity or 0)),
            "unit_price": str(item.unit_price),
            "discount_amount": str(item.discount_amount or 0),
            "line_total": str(item.line_total),
            "image_url": item.product.image_url if item.product else None,
        } for item in order.items],
        "subtotal": str(order.subtotal or 0),
        "discount_amount": str(order.discount_amount or 0),
        "shipping_charge": str(order.shipping_charge or 0),
        "additional_charge": str(order.additional_charge or 0),
        "total_amount": str(order.total_amount or 0),
        "amount_paid": str(payment["amount_paid"]),
        "amount_due": str(payment["amount_due"]),
        "refunded_amount": str(payment["refunded_amount"]),
        "currency": order.currency or "INR",
        "shipping": {
            "name": order.shipping_name, "phone": order.shipping_phone,
            "email": order.shipping_email, "address": order.shipping_address,
            "city": order.shipping_city, "state": order.shipping_state,
            "pincode": order.shipping_pincode, "country": order.shipping_country,
        },
        "shipping_label": order.shipping_label_data,
        "notes": order.notes,
        "stock_reserved": order.stock_reserved,
        "created_at": order.created_at.isoformat() if order.created_at else None,
        "updated_at": order.updated_at.isoformat() if order.updated_at else None,
        "shipments": [_json_shipment(row) for row in order.shipments],
        "packing_checklist": [{
            "task_key": task.task_key, "label": task.label,
            "completed": task.completed,
            "completed_at": task.completed_at.isoformat() if task.completed_at else None,
        } for task in order.packing_tasks],
    }
    if include_history:
        result["payments"] = [{
            "id": row.id, "kind": row.kind, "amount": str(row.amount),
            "payment_method": row.payment_method, "status": row.status,
            "transaction_reference": row.transaction_reference, "notes": row.notes,
            "payment_date": row.payment_date.isoformat() if row.payment_date else None,
            "created_at": row.created_at.isoformat() if row.created_at else None,
        } for row in order.payments]
        result["status_history"] = [{
            "previous_status": row.previous_status, "new_status": row.new_status,
            "notes": row.notes, "changed_at": row.changed_at.isoformat(),
        } for row in order.status_history]
        result["activities"] = [{
            "id": row.id, "activity_type": row.activity_type,
            "description": row.description, "details": row.details,
            "created_at": row.created_at.isoformat(),
        } for row in order.activities]
        result["packing_checklist"] = [{
            "task_key": task.task_key, "label": task.label,
            "completed": task.completed,
            "completed_at": task.completed_at.isoformat() if task.completed_at else None,
        } for task in order.packing_tasks]
        result["communications"] = [_json_communication(row) for row in order.communications]
        result["returns"] = [{
            "id": row.id,
            "items": row.items,
            "notes": row.notes,
            "created_at": row.created_at.isoformat(),
        } for row in order.returns]
    return result


def _json_shipment(shipment):
    return {
        "id": shipment.id, "provider": shipment.provider,
        "courier_name": shipment.courier_name, "service_name": shipment.service_name,
        "booking_status": shipment.booking_status,
        "external_shipment_id": shipment.external_shipment_id,
        "shipment_reference": shipment.shipment_reference,
        "tracking_number": shipment.tracking_number,
        "tracking_url": shipment.tracking_url,
        "tracking_status": shipment.tracking_status,
        "label_id": shipment.label_id, "label_url": shipment.label_url,
        "shipping_charge": str(shipment.shipping_charge) if shipment.shipping_charge is not None else None,
        "booked_at": shipment.booked_at.isoformat() if shipment.booked_at else None,
        "last_tracking_update": shipment.last_tracking_update.isoformat() if shipment.last_tracking_update else None,
        "tracking_events": [{
            "id": event.id, "status": event.status, "description": event.description,
            "location": event.location, "source": event.source,
            "occurred_at": event.occurred_at.isoformat(),
        } for event in shipment.tracking_events],
    }


def _json_communication(row):
    return {
        "id": row.id, "channel": row.channel, "recipient": row.recipient,
        "message": row.message_content, "order_stage": row.order_stage,
        "order_id": row.order_id, "order_number": row.order.order_number if row.order else "",
        "customer_name": row.customer.name if row.customer else (row.order.shipping_name if row.order else "Customer"),
        "sending_status": row.sending_status, "delivery_status": row.delivery_status,
        "provider_message_id": row.provider_message_id, "failure_reason": row.failure_reason,
        "initiated_at": row.initiated_at.isoformat(),
    }


def _queue_status_customer_update(order, seller_id):
    """Store a per-channel draft whenever an order changes status."""
    store = order.store
    customer = order.customer
    if customer and customer.order_updates_opt_out:
        return
    # Prefer the saved customer profile, but fall back to the order's address
    # snapshot when that profile is missing a contact method.
    email = (customer.email if customer else None) or order.shipping_email
    phone = (customer.phone if customer else None) or order.shipping_phone
    message = _message_for(order, store, order.status)
    for channel, recipient in (("email", email), ("whatsapp", phone)):
        if not recipient:
            continue
        key = f"auto:{order.id}:{order.status}:{channel}"
        if CustomerCommunication.query.filter_by(store_id=store.id, idempotency_key=key).first():
            continue
        record = CustomerCommunication(
            store_id=store.id,
            order_id=order.id,
            customer_id=order.customer_id,
            channel=channel,
            recipient=recipient,
            message_content=message,
            order_stage=order.status,
            sending_status="pending",
            delivery_status="unknown",
            idempotency_key=key,
            initiated_by=seller_id,
        )
        order.communications.append(record)


@order_bp.route("/communications", methods=["GET"])
@jwt_required()
def list_customer_updates():
    store = _store()
    if not store:
        return _error("Store not found", 404)
    status = request.args.get("status", "all").strip().lower()
    if status not in {"all", "history", "pending", "queued", "sent", "failed"}:
        return _error("Unsupported message status")
    query = CustomerCommunication.query.filter_by(store_id=store.id).options(
        selectinload(CustomerCommunication.order).selectinload(Order.customer),
    )
    if status == "history":
        query = query.filter(CustomerCommunication.sending_status.in_(("sent", "queued")))
    elif status != "all":
        query = query.filter(CustomerCommunication.sending_status == status)
    rows = query.order_by(CustomerCommunication.initiated_at.desc()).limit(10000 if status == "history" else 500).all()
    return jsonify(messages=[_json_communication(row) for row in rows], count=len(rows))


@order_bp.route("/communications/export", methods=["GET"])
@jwt_required()
def export_customer_communication_history():
    store = _store()
    if not store:
        return _error("Store not found", 404)
    rows = CustomerCommunication.query.filter(
        CustomerCommunication.store_id == store.id,
        CustomerCommunication.sending_status.in_(("sent", "queued")),
    ).options(
        selectinload(CustomerCommunication.order),
        selectinload(CustomerCommunication.customer),
    ).order_by(CustomerCommunication.initiated_at.desc()).limit(10000).all()
    try:
        from openpyxl import Workbook
    except ImportError:
        return _error("XLSX support is unavailable; install openpyxl", 503)
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Sent Customer Messages"
    sheet.append([
        "Message ID", "Order ID", "Customer", "Channel", "Recipient", "Order Stage",
        "Message", "Send Status", "Delivery Status", "Provider Reference", "Sent At",
    ])
    for row in rows:
        sheet.append([_spreadsheet_safe(value) for value in (
            row.id,
            row.order.order_number if row.order else row.order_id,
            row.customer.name if row.customer else (row.order.shipping_name if row.order else "Customer"),
            row.channel,
            row.recipient,
            row.order_stage,
            row.message_content,
            row.sending_status,
            row.delivery_status,
            row.provider_message_id or "",
            row.initiated_at.isoformat() if row.initiated_at else "",
        )])
    sheet.freeze_panes = "A2"
    sheet.auto_filter.ref = sheet.dimensions
    output = io.BytesIO()
    workbook.save(output)
    response = make_response(output.getvalue())
    response.headers["Content-Type"] = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    response.headers["Content-Disposition"] = 'attachment; filename="customer-messages.xlsx"'
    return response


@order_bp.route("/invoices/queue", methods=["GET"])
@jwt_required()
def invoice_queue():
    store = _store()
    if not store:
        return _error("Store not found", 404)
    orders = Order.query.filter_by(store_id=store.id, status="ready_to_pack").options(
        selectinload(Order.customer), selectinload(Order.items),
    ).order_by(Order.created_at.asc()).limit(1000).all()
    order_ids = [order.id for order in orders]
    sent_ids = set()
    if order_ids:
        sent_ids = {
            row.order_id for row in CustomerCommunication.query.filter(
                CustomerCommunication.store_id == store.id,
                CustomerCommunication.order_id.in_(order_ids),
                CustomerCommunication.idempotency_key.like("invoice:%:email"),
                CustomerCommunication.sending_status == "sent",
            ).all()
        }
    queued = [order for order in orders if order.id not in sent_ids]
    return jsonify(orders=[{
        "id": order.id,
        "order_number": order.order_number,
        "customer_name": order.customer.name if order.customer else order.shipping_name,
        "email": (order.customer.email if order.customer else None) or order.shipping_email,
        "total_amount": str(order.total_amount or 0),
        "created_at": order.created_at.isoformat() if order.created_at else None,
        "item_count": sum(item.quantity for item in order.items),
        "invoice_status": next((
            row.sending_status for row in reversed(order.communications)
            if row.idempotency_key == f"invoice:{order.id}:email"
        ), "not_sent"),
    } for order in queued], count=len(queued))


@order_bp.route("/invoices/<int:order_id>/send", methods=["POST"])
@jwt_required()
def send_order_invoice(order_id):
    store = _store()
    order = _load_order(store.id, order_id) if store else None
    if not order:
        return _error("Order not found", 404)
    if order.status != "ready_to_pack":
        return _error("Invoices can be sent from the Ready to pack queue only", 409)
    customer = order.customer
    recipient = (customer.email if customer else None) or order.shipping_email
    if not recipient:
        return _error("This order has no customer email address", 409)
    if not all(current_app.config.get(key) for key in (
        "ORDER_MAIL_USERNAME", "ORDER_MAIL_PASSWORD", "ORDER_MAIL_DEFAULT_SENDER",
    )):
        return _error("Order email is not configured. Set up email delivery before sending invoices.", 503)

    key = f"invoice:{order.id}:email"
    record = CustomerCommunication.query.filter_by(store_id=store.id, idempotency_key=key).first()
    if record and record.sending_status == "sent":
        return _error("This invoice has already been sent", 409)
    if record:
        record.sending_status = "pending"
        record.failure_reason = None
        record.recipient = recipient
    else:
        record = CustomerCommunication(
            store_id=store.id, order_id=order.id, customer_id=order.customer_id,
            channel="email", recipient=recipient, message_content=f"Invoice for order {order.order_number}",
            order_stage=order.status, sending_status="pending", delivery_status="unknown",
            idempotency_key=key, initiated_by=int(get_jwt_identity()),
        )
        db.session.add(record)
        db.session.flush()

    invoice_rows = "".join(
        "<tr><td>{}</td><td>{}</td><td>{}</td><td>{}</td></tr>".format(
            escape(item.product_name), item.quantity, escape(str(item.unit_price)), escape(str(item.line_total)),
        ) for item in order.items
    )
    invoice_html = (
        "<!doctype html><html><head><meta charset='utf-8'><title>Invoice {}</title>"
        "<style>body{{font:14px Arial,sans-serif;color:#222;padding:28px}}table{{width:100%;border-collapse:collapse}}"
        "th,td{{padding:10px;border-bottom:1px solid #ddd;text-align:left}}.total{{text-align:right;font-size:18px;margin-top:20px}}"
        "</style></head><body><h1>{}</h1><p>{}</p><h2>Bill to: {}</h2><p>{}</p>"
        "<table><thead><tr><th>Product</th><th>Qty</th><th>Unit price</th><th>Total</th></tr></thead>"
        "<tbody>{}</tbody></table><p class='total'>Invoice total: {} {}</p></body></html>"
    ).format(
        escape(order.order_number), escape(store.name), escape(order.order_number),
        escape(customer.name if customer else order.shipping_name or "Customer"),
        escape(order.shipping_address or ""), invoice_rows,
        escape(order.currency or "INR"), escape(str(order.total_amount or 0)),
    )
    from app.services.order_email import send_order_update_email
    ok, reason = send_order_update_email(
        recipient,
        f"Invoice {order.order_number} from {store.name}",
        f"Your invoice for order {order.order_number} is attached.",
        store.name,
        attachment=(invoice_html.encode("utf-8"), f"invoice-{order.order_number}.html", "text", "html"),
    )
    record.sending_status = "sent" if ok else "failed"
    record.delivery_status = "unknown" if ok else "failed"
    record.failure_reason = None if ok else reason
    record.initiated_by = int(get_jwt_identity())
    _activity(order, int(get_jwt_identity()), "invoice_sent" if ok else "invoice_send_failed",
              "Invoice emailed to customer." if ok else "Invoice email failed.", {"communication_id": record.id})
    db.session.commit()
    return jsonify(message=_json_communication(record)), 200 if ok else 502


def _dispatch_queued_update(row, seller_id):
    if row.sending_status != "pending":
        raise ValueError(f"Message {row.id} is not waiting to send")
    if row.customer and row.customer.order_updates_opt_out:
        row.sending_status = "failed"
        row.failure_reason = "Customer has opted out of order updates"
    elif row.channel == "email":
        ok, reason = _send_email(
            row.recipient,
            f"{row.store.name} order update · {row.order.order_number}",
            row.message_content,
            row.store.name,
        )
        row.sending_status = "sent" if ok else "failed"
        row.delivery_status = "unknown" if ok else "failed"
        row.failure_reason = None if ok else reason
    elif row.channel == "whatsapp":
        from app.services.whatsapp import normalize_phone
        phone = normalize_phone(row.recipient)
        if not phone:
            row.sending_status = "failed"
            row.failure_reason = "Customer phone number is not valid for WhatsApp"
        else:
            queued = WhatsAppMessage(
                store_id=row.store_id,
                seller_id=seller_id,
                phone_number=phone,
                direction="outbound",
                message_type="text",
                message_content=row.message_content,
                processing_status="queued",
            )
            db.session.add(queued)
            db.session.flush()
            row.provider_message_id = f"queued:{queued.id}"
            row.sending_status = "queued"
            row.failure_reason = None
    else:
        row.sending_status = "failed"
        row.failure_reason = "Unsupported communication channel"
    state = "sent" if row.sending_status == "sent" else "queued" if row.sending_status == "queued" else "failed"
    _activity(
        row.order, seller_id,
        "customer_message_sent" if state == "sent" else "customer_message_queued" if state == "queued" else "customer_message_failed",
        f"{row.channel.capitalize()} update {row.sending_status}.",
        {"communication_id": row.id, "channel": row.channel},
    )
    return row


@order_bp.route("/communications/send", methods=["POST"])
@jwt_required()
def send_queued_customer_updates():
    store = _store()
    if not store:
        return _error("Store not found", 404)
    try:
        raw_ids = _body().get("message_ids")
        if not isinstance(raw_ids, list) or not raw_ids:
            raise ValueError("Select at least one queued message")
        ids = list(dict.fromkeys(int(value) for value in raw_ids))
        if len(ids) > 100:
            raise ValueError("Send no more than 100 messages at once")
        rows = CustomerCommunication.query.filter(
            CustomerCommunication.store_id == store.id,
            CustomerCommunication.id.in_(ids),
        ).options(selectinload(CustomerCommunication.order).selectinload(Order.customer)).all()
        if len(rows) != len(ids):
            raise ValueError("One or more messages could not be found")
        if any(row.sending_status != "pending" for row in rows):
            raise ValueError("One or more messages are no longer waiting to send. Refresh the queue.")
        seller_id = int(get_jwt_identity())
        result = [_json_communication(_dispatch_queued_update(row, seller_id)) for row in rows]
        db.session.commit()
    except (ValueError, TypeError) as exc:
        db.session.rollback()
        return _error(str(exc))
    except Exception:
        db.session.rollback()
        current_app.logger.exception("Unable to send queued customer updates")
        return _error("One or more messages could not be sent", 500)
    return jsonify(messages=result, summary={
        "sent": sum(row["sending_status"] == "sent" for row in result),
        "queued": sum(row["sending_status"] == "queued" for row in result),
        "failed": sum(row["sending_status"] == "failed" for row in result),
    })


def _load_order(store_id, order_id, lock=False):
    query = Order.query.options(
        selectinload(Order.items).selectinload(OrderItem.product),
        selectinload(Order.payments),
        selectinload(Order.status_history),
        selectinload(Order.activities),
        selectinload(Order.packing_tasks),
        selectinload(Order.communications),
        selectinload(Order.shipments).selectinload(Shipment.tracking_events),
        selectinload(Order.returns),
    ).filter_by(id=order_id, store_id=store_id)
    if lock:
        query = query.with_for_update()
    return query.first()


def _apply_order_search(query, store_id, search):
    term = f"%{search.strip()}%"
    customer_ids = select(Customer.id).filter(
        Customer.store_id == store_id,
        or_(Customer.name.ilike(term), Customer.phone.ilike(term), Customer.email.ilike(term)),
    )
    item_orders = select(OrderItem.order_id).filter(or_(
        OrderItem.product_name.ilike(term),
        OrderItem.sku.ilike(term),
        OrderItem.barcode_snapshot.ilike(term),
    ))
    product_orders = select(OrderItem.order_id).join(
        Product, Product.id == OrderItem.product_id
    ).outerjoin(
        ProductVariation, ProductVariation.id == OrderItem.variation_id
    ).where(or_(
        Product.sku.ilike(term),
        Product.barcode.ilike(term),
        ProductVariation.sku.ilike(term),
        ProductVariation.barcode.ilike(term),
    ))
    shipment_orders = select(Shipment.order_id).filter(or_(
        Shipment.tracking_number.ilike(term),
        Shipment.shipment_reference.ilike(term),
        Shipment.external_shipment_id.ilike(term),
    ))
    return query.outerjoin(Customer, Order.customer_id == Customer.id).filter(or_(
        Order.order_number.ilike(term),
        func.cast(Order.id, db.String).ilike(term),
        Order.status.ilike(term),
        Order.payment_status.ilike(term),
        Customer.id.in_(customer_ids),
        Order.id.in_(item_orders),
        Order.id.in_(product_orders),
        Order.id.in_(shipment_orders),
        func.cast(Order.shipping_label_data, db.String).ilike(term),
    ))


@order_bp.route("/", methods=["GET", "POST"])
@jwt_required()
def order_dashboard():
    store = _store()
    if not store:
        return _error("Store not found", 404)
    if request.method == "POST":
        try:
            data = _body()
            delivery_method = data.get("delivery_method", "delivery")
            if delivery_method not in DELIVERY_METHODS:
                raise ValueError("Unsupported delivery method")
            customer = _resolve_customer(store, data, data.get("customer_id"))
            raw_items = data.get("items")
            if not isinstance(raw_items, list) or not raw_items:
                raise ValueError("Add at least one product to the order")
            # A variation/product can appear only once; quantity belongs on that line.
            item_data = [_item_data(store.id, raw) for raw in raw_items]
            keys = [(item["product"].id, item["variation"].id if item["variation"] else None) for item in item_data]
            if len(keys) != len(set(keys)):
                raise ValueError("A product variation can appear only once per order")
            subtotal = sum((item["unit_price"] * item["quantity"] for item in item_data), Decimal("0"))
            item_discounts = sum((item["discount"] for item in item_data), Decimal("0"))
            discount = _money(data.get("discount_amount"), "discount") + item_discounts
            delivery = _money(data.get("shipping_charge"), "delivery charge")
            additional = _money(data.get("additional_charge"), "additional charge")
            if discount > subtotal:
                raise ValueError("Discount cannot exceed product subtotal")
            total = subtotal - discount + delivery + additional
            if total < 0:
                raise ValueError("Order total cannot be negative")
            payment_method = data.get("payment_method") or "cash"
            if payment_method not in PAYMENT_METHODS:
                raise ValueError("Unsupported payment method")
            initial_status = "draft" if data.get("save_as_draft") is True else "new"
            order = Order(
                store_id=store.id,
                customer_id=customer.id,
                order_number=f"ORD-{store.id:04d}-{secrets.token_hex(4).upper()}",
                order_source="manual",
                status=initial_status,
                payment_method=payment_method,
                delivery_method=delivery_method,
                subtotal=subtotal,
                discount_amount=discount,
                shipping_charge=delivery,
                additional_charge=additional,
                total_amount=total,
                currency="INR",
                notes=_text(data.get("notes"), "notes", 5000),
            )
            _address_snapshot(order, customer, data, delivery_method)
            db.session.add(order)
            db.session.flush()
            for item in item_data:
                db.session.add(OrderItem(
                    order_id=order.id,
                    product_id=item["product"].id,
                    variation_id=item["variation"].id if item["variation"] else None,
                    product_name=item["product"].name,
                    sku=item["sku"],
                    barcode_snapshot=item["barcode"],
                    variation_snapshot=item["variation_snapshot"],
                    quantity=item["quantity"],
                    unit_price=item["unit_price"],
                    discount_amount=item["discount"],
                    line_total=item["line_total"],
                ))
            db.session.flush()
            if initial_status != "draft" and delivery_method == "delivery":
                order.shipping_label_data = _shipping_label_snapshot(order, store, data, item_data)
            seller_id = int(get_jwt_identity())
            for task_key, label in PACKING_TASKS:
                db.session.add(OrderPackingTask(order_id=order.id, task_key=task_key, label=label))
            db.session.add(OrderStatusHistory(
                order_id=order.id, previous_status=None, new_status=initial_status,
                changed_by=seller_id, notes="Order created",
            ))
            _activity(order, seller_id, "order_created", f"Order {order.order_number} created.")
            if initial_status == "new":
                _status(order, "ready_to_pack", seller_id, "Order details completed; ready for packing")
            initial_payment = _money(data.get("initial_payment"), "initial payment")
            if initial_payment > 0:
                if initial_payment > total:
                    raise ValueError("Initial payment cannot exceed order total")
                db.session.add(OrderPayment(
                    order_id=order.id, kind="payment", amount=initial_payment,
                    payment_method=payment_method, status="completed",
                    transaction_reference=_text(data.get("transaction_reference"), "transaction reference", 150),
                    notes="Payment recorded during order creation",
                    recorded_by=seller_id,
                ))
                _activity(order, seller_id, "payment_recorded", f"Payment of {initial_payment} recorded.")
            _payment_totals(order)
            db.session.commit()
        except ValueError as exc:
            db.session.rollback()
            return _error(str(exc))
        except IntegrityError:
            db.session.rollback()
            return _error("Order could not be saved because a related record conflicts", 409)
        return jsonify(order=_json_order(order, include_history=True)), 201
    try:
        page = _integer(request.args.get("page", 1), "page", 1, 1_000_000)
        per_page = _integer(request.args.get("per_page", 25), "per_page", 1, 100)
        start, end = _date_range()
    except ValueError as exc:
        return _error(str(exc))
    query = Order.query.filter_by(store_id=store.id)
    if start:
        query = query.filter(Order.created_at >= datetime.combine(start, time.min, timezone.utc))
    if end:
        query = query.filter(Order.created_at < datetime.combine(end + timedelta(days=1), time.min, timezone.utc))
    status = (request.args.get("status") or "").lower()
    if status:
        if status == "needs_attention":
            query = query.filter(Order.status.in_(("failed", "delivery_issue")))
        elif status == "cancelled_returned":
            query = query.filter(Order.status.in_(("cancelled", "returned")))
        elif status == "processed":
            query = query.filter(Order.status.in_(("processing", "ready_to_pack", "packed")))
        elif status == "new":
            query = query.filter(Order.status.in_(("new", "pending")))
        elif status in ORDER_STATUSES or status == "pending":
            query = query.filter(Order.status == status)
        else:
            return _error("Unsupported order status")
    payment_status = request.args.get("payment_status")
    if payment_status:
        if payment_status not in PAYMENT_STATUSES:
            return _error("Unsupported payment status")
        # Recompute after loading since payment status is derived from ledger entries.
        ids_with_status = [
            order.id for order in query.options(selectinload(Order.payments)).all()
            if _payment_totals(order)["payment_status"] == payment_status
        ]
        query = query.filter(Order.id.in_(ids_with_status or [-1]))
    search = (request.args.get("search") or "").strip()
    if search:
        query = _apply_order_search(query, store.id, search)
    # Avoid DISTINCT across every Order column: PostgreSQL's JSON type has no
    # equality operator, so adding JSON label data makes that query fail.
    total = query.count()
    orders = query.options(
        selectinload(Order.customer),
        selectinload(Order.items).selectinload(OrderItem.product),
        selectinload(Order.payments),
        selectinload(Order.shipments).selectinload(Shipment.tracking_events),
    ).order_by(Order.created_at.desc(), Order.id.desc()).offset(
        (page - 1) * per_page
    ).limit(per_page).all()
    response_rows = [_json_order(order) for order in orders]
    summary_query = Order.query.filter_by(store_id=store.id)
    if start:
        summary_query = summary_query.filter(Order.created_at >= datetime.combine(start, time.min, timezone.utc))
    if end:
        summary_query = summary_query.filter(Order.created_at < datetime.combine(end + timedelta(days=1), time.min, timezone.utc))
    status_counts = {
        status_name: summary_query.filter(Order.status == status_name).count()
        for status_name in ORDER_STATUSES
    }
    status_counts["new"] += summary_query.filter(Order.status == "pending").count()
    summaries = {
        "total_orders": summary_query.count(),
        **status_counts,
        "processed": status_counts["processing"] + status_counts["ready_to_pack"] + status_counts["packed"],
        "needs_attention": status_counts["failed"] + status_counts["delivery_issue"],
        "cancelled_returned": status_counts["cancelled"] + status_counts["returned"],
    }
    return jsonify(
        orders=response_rows,
        pagination={"page": page, "per_page": per_page, "total": total, "pages": (total + per_page - 1) // per_page},
        summary=summaries,
    )


@order_bp.route("/<int:order_id>/packing-checklist", methods=["PATCH"])
@jwt_required()
def update_packing_checklist(order_id):
    store = _store()
    order = _load_order(store.id, order_id, lock=True) if store else None
    if not order:
        return _error("Order not found", 404)
    if order.status not in ("ready_to_pack", "packed"):
        return _error("Packing checklist is available when an order is ready to pack or packed", 409)
    try:
        data = _body()
        task_key = _text(data.get("task_key"), "task_key", 40, required=True)
        if not isinstance(data.get("completed"), bool):
            raise ValueError("completed must be true or false")
        task = OrderPackingTask.query.filter_by(order_id=order.id, task_key=task_key).first()
        if not task:
            raise ValueError("Packing task not found")
        task.completed = data["completed"]
        task.completed_by = int(get_jwt_identity()) if task.completed else None
        task.completed_at = datetime.now(timezone.utc) if task.completed else None
        _activity(order, int(get_jwt_identity()), "packing_checklist_updated",
                  f"Packing checklist task {task.label} {'completed' if task.completed else 'reopened'}.",
                  {"task_key": task.task_key, "completed": task.completed})
        db.session.commit()
    except ValueError as exc:
        db.session.rollback()
        return _error(str(exc))
    return jsonify(order=_json_order(order, include_history=True))


@order_bp.route("/<int:order_id>/packing-details", methods=["PATCH"])
@jwt_required()
def update_packing_details(order_id):
    store = _store()
    order = _load_order(store.id, order_id, lock=True) if store else None
    if not order:
        return _error("Order not found", 404)
    if order.status not in ("ready_to_pack", "packed"):
        return _error("Package details can be edited when an order is ready to pack or packed", 409)
    try:
        data = _body()
        parcel = data.get("parcel")
        if not isinstance(parcel, dict):
            raise ValueError("parcel must be an object")
        snapshot = order.shipping_label_data or _shipping_label_snapshot(order, store, {"parcel": {}}, [{
            "product_name": item.product_name,
            "variation_snapshot": item.variation_snapshot,
            "quantity": item.quantity,
        } for item in order.items])
        snapshot = dict(snapshot)
        saved_parcel = dict(snapshot.get("parcel") or {})
        for key, maximum in (("weight", Decimal("500")), ("length", Decimal("500")), ("width", Decimal("500")), ("height", Decimal("500"))):
            if key not in parcel:
                continue
            value = parcel[key]
            if value in (None, ""):
                saved_parcel[key] = None if key != "weight" else "0.5"
                continue
            try:
                number = Decimal(str(value))
            except (InvalidOperation, TypeError, ValueError):
                raise ValueError(f"Parcel {key} must be a positive number") from None
            if not number.is_finite() or number <= 0 or number > maximum:
                raise ValueError(f"Parcel {key} must be greater than 0 and no more than {maximum}")
            saved_parcel[key] = str(number.normalize())
        saved_parcel["weight_unit"] = parcel.get("weight_unit", saved_parcel.get("weight_unit", "kg"))
        saved_parcel["dimension_unit"] = parcel.get("dimension_unit", saved_parcel.get("dimension_unit", "cm"))
        if saved_parcel["weight_unit"] not in ("kg", "g") or saved_parcel["dimension_unit"] not in ("cm", "in"):
            raise ValueError("Use kg or g for weight and cm or in for dimensions")
        snapshot["parcel"] = saved_parcel
        snapshot["package_type"] = _text(data.get("package_type"), "package type", 60)
        snapshot["packing_material"] = _text(data.get("packing_material"), "packing material", 100)
        snapshot["packing_notes"] = _text(data.get("packing_notes"), "packing notes", 1000)
        order.shipping_label_data = snapshot
        _activity(order, int(get_jwt_identity()), "packing_details_updated", "Package details updated.", {
            "package_type": snapshot["package_type"],
        })
        db.session.commit()
    except ValueError as exc:
        db.session.rollback()
        return _error(str(exc))
    return jsonify(order=_json_order(order, include_history=True), message="Package details saved.")


@order_bp.route("/<int:order_id>/packing-complete", methods=["POST"])
@jwt_required()
def complete_order_packing(order_id):
    store = _store()
    order = _load_order(store.id, order_id, lock=True) if store else None
    if not order:
        return _error("Order not found", 404)
    if order.status not in ("ready_to_pack", "packed"):
        return _error("Only orders ready to pack can be marked packed", 409)
    try:
        data = _body()
        channels = data.get("channels", [])
        if not isinstance(channels, list) or any(channel not in ("email", "whatsapp") for channel in channels):
            raise ValueError("Select email, WhatsApp, or both")
        channels = list(dict.fromkeys(channels))
        key = None
        if channels:
            key = _text(data.get("idempotency_key"), "idempotency_key", 80, required=True)
            if not re.fullmatch(r"[A-Za-z0-9._:-]+", key):
                raise ValueError("idempotency_key contains unsupported characters")
        message = _text(data.get("message"), "message", 5000)
        parcel = data.get("parcel")
        if not isinstance(parcel, dict):
            raise ValueError("parcel must be an object")
        snapshot = order.shipping_label_data or _shipping_label_snapshot(order, store, {"parcel": {}}, [{
            "product_name": item.product_name,
            "variation_snapshot": item.variation_snapshot,
            "quantity": item.quantity,
        } for item in order.items])
        snapshot = dict(snapshot)
        saved_parcel = dict(snapshot.get("parcel") or {})
        for key in ("weight", "length", "width", "height"):
            if key in parcel:
                value = parcel[key]
                if value in (None, ""):
                    saved_parcel[key] = None if key != "weight" else "0.5"
                else:
                    try:
                        number = Decimal(str(value))
                    except (InvalidOperation, TypeError, ValueError):
                        raise ValueError(f"Parcel {key} must be a positive number") from None
                    if not number.is_finite() or number <= 0 or number > Decimal("500"):
                        raise ValueError(f"Parcel {key} must be greater than 0 and no more than 500")
                    saved_parcel[key] = str(number.normalize())
        saved_parcel["weight_unit"] = parcel.get("weight_unit", saved_parcel.get("weight_unit", "kg"))
        saved_parcel["dimension_unit"] = parcel.get("dimension_unit", saved_parcel.get("dimension_unit", "cm"))
        if saved_parcel["weight_unit"] not in ("kg", "g") or saved_parcel["dimension_unit"] not in ("cm", "in"):
            raise ValueError("Use kg or g for weight and cm or in for dimensions")
        snapshot["parcel"] = saved_parcel
        snapshot["package_type"] = _text(data.get("package_type"), "package type", 60)
        snapshot["packing_material"] = _text(data.get("packing_material"), "packing material", 100)
        snapshot["packing_notes"] = _text(data.get("packing_notes"), "packing notes", 1000)
        order.shipping_label_data = snapshot
        if order.status == "ready_to_pack":
            _status(order, "packed", int(get_jwt_identity()), "Packed from the packing workspace.")
        db.session.commit()
        communications = []
        if channels:
            communications = _send_updates(order, store, channels, message or _message_for(order, store, "packed"), key, int(get_jwt_identity()))
    except ValueError as exc:
        db.session.rollback()
        return _error(str(exc))
    return jsonify(order=_json_order(order, include_history=True), communications=communications,
                   message="Order marked packed. Customer update results are shown below.")


@order_bp.route("/<int:order_id>", methods=["GET", "PATCH"])
@jwt_required()
def order_detail(order_id):
    store = _store()
    if not store:
        return _error("Store not found", 404)
    order = _load_order(store.id, order_id, lock=request.method == "PATCH")
    if not order:
        return _error("Order not found", 404)
    if request.method == "GET":
        return jsonify(order=_json_order(order, include_history=True))
    if order.status not in ("draft", "new", "pending"):
        return _error("Only draft or new orders can be edited. Use a status or payment action for confirmed orders.", 409)
    try:
        data = _body()
        if "notes" in data:
            order.notes = _text(data["notes"], "notes", 5000)
        if "delivery_method" in data:
            if data["delivery_method"] not in DELIVERY_METHODS:
                raise ValueError("Unsupported delivery method")
            order.delivery_method = data["delivery_method"]
            _address_snapshot(order, order.customer, data, order.delivery_method)
        seller_id = int(get_jwt_identity())
        _activity(order, seller_id, "order_updated", "Order details updated.")
        db.session.commit()
    except ValueError as exc:
        db.session.rollback()
        return _error(str(exc))
    return jsonify(order=_json_order(order, include_history=True))


@order_bp.route("/<int:order_id>/status", methods=["POST", "PATCH"])
@jwt_required()
def update_order_status(order_id):
    store = _store()
    order = _load_order(store.id, order_id, lock=True) if store else None
    if not order:
        return _error("Order not found", 404)
    try:
        data = _body()
        status = _text(data.get("status"), "status", 30, required=True).lower()
        changed = _status(order, status, int(get_jwt_identity()), _text(data.get("notes"), "notes", 1000))
        if changed and status == "confirmed" and order.delivery_method == "delivery" and not order.shipping_label_data:
            order.shipping_label_data = _shipping_label_snapshot(order, store, {"parcel": {}}, [{
                "product_name": item.product_name,
                "variation_snapshot": item.variation_snapshot,
                "quantity": item.quantity,
            } for item in order.items])
        db.session.commit()
    except ValueError as exc:
        db.session.rollback()
        return _error(str(exc))
    return jsonify(order=_json_order(order, include_history=True), changed=changed)


@order_bp.route("/<int:order_id>/payments", methods=["POST"])
@jwt_required()
def add_order_payment(order_id):
    store = _store()
    order = _load_order(store.id, order_id, lock=True) if store else None
    if not order:
        return _error("Order not found", 404)
    try:
        data = _body()
        kind = data.get("kind", "payment")
        if kind not in ("payment", "refund"):
            raise ValueError("kind must be payment or refund")
        amount = _money(data.get("amount"), "amount", default=None)
        if amount is None or amount <= 0:
            raise ValueError("amount must be greater than zero")
        method = data.get("payment_method") or order.payment_method or "other"
        if method not in PAYMENT_METHODS:
            raise ValueError("Unsupported payment method")
        status = data.get("status", "completed")
        if status not in ("completed", "pending", "failed"):
            raise ValueError("Payment record status must be completed, pending or failed")
        totals = _payment_totals(order)
        if kind == "payment" and status == "completed" and amount > totals["amount_due"]:
            raise ValueError("Payment cannot exceed the remaining order amount")
        if kind == "refund" and status == "completed" and amount > totals["amount_paid"]:
            raise ValueError("Refund cannot exceed the amount paid")
        payment = OrderPayment(
            order_id=order.id, kind=kind, amount=amount, payment_method=method,
            status=status,
            transaction_reference=_text(data.get("transaction_reference"), "transaction reference", 150),
            notes=_text(data.get("notes"), "notes", 1000),
            recorded_by=int(get_jwt_identity()),
        )
        db.session.add(payment)
        db.session.flush()
        _payment_totals(order)
        _activity(order, int(get_jwt_identity()), "payment_recorded" if kind == "payment" else "refund_recorded",
                  f"{kind.capitalize()} record of {amount} {status}.", {"payment_id": payment.id, "amount": str(amount), "status": status})
        db.session.commit()
    except ValueError as exc:
        db.session.rollback()
        return _error(str(exc))
    return jsonify(order=_json_order(order, include_history=True)), 201


@order_bp.route("/<int:order_id>/returns", methods=["POST"])
@jwt_required()
def record_order_return(order_id):
    store = _store()
    order = _load_order(store.id, order_id, lock=True) if store else None
    if not order:
        return _error("Order not found", 404)
    try:
        data = _body()
        idempotency_key = _text(data.get("idempotency_key"), "idempotency_key", 100, required=True)
        notes = _text(data.get("notes"), "notes", 1000)
        raw_items = data.get("items")
        if not isinstance(raw_items, list) or not raw_items:
            raise ValueError("Select at least one returned item")
        items = []
        seen_ids = set()
        for raw in raw_items:
            if not isinstance(raw, dict):
                raise ValueError("Each returned item must be an object")
            item_id = _integer(raw.get("order_item_id"), "order_item_id")
            if item_id in seen_ids:
                raise ValueError("An order item can appear only once per return")
            seen_ids.add(item_id)
            disposition = raw.get("disposition")
            if disposition not in ("resellable", "damaged", "inspection_pending"):
                raise ValueError("Disposition must be resellable, damaged or inspection_pending")
            items.append({
                "order_item_id": item_id,
                "quantity": _integer(raw.get("quantity"), "quantity"),
                "disposition": disposition,
            })
        items.sort(key=lambda item: item["order_item_id"])
        request_hash = hashlib.sha256(json.dumps(
            {"items": items, "notes": notes},
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")).hexdigest()
        existing = OrderReturn.query.filter_by(
            store_id=store.id, idempotency_key=idempotency_key
        ).first()
        if existing:
            if existing.order_id != order.id:
                return _error("This idempotency key was already used for a different order", 409)
            if existing.request_hash != request_hash:
                return _error("This idempotency key was already used for a different return", 409)
            return jsonify(
                order=_json_order(order, include_history=True),
                return_record={
                    "id": existing.id, "items": existing.items, "notes": existing.notes,
                    "created_at": existing.created_at.isoformat(),
                },
                replayed=True,
            )
        if order.status not in ("delivered", "returned"):
            return _error("Items can only be returned after delivery", 409)
        seller_id = int(get_jwt_identity())
        return_record = OrderReturn(
            store_id=store.id,
            order_id=order.id,
            idempotency_key=idempotency_key,
            request_hash=request_hash,
            items=[],
            notes=notes,
            recorded_by=seller_id,
        )
        db.session.add(return_record)
        db.session.flush()
        recorded_items = []
        for returned_item in items:
            item = OrderItem.query.filter_by(
                id=returned_item["order_item_id"], order_id=order.id
            ).with_for_update().first()
            if not item:
                raise ValueError("A returned item does not belong to this order")
            quantity = returned_item["quantity"]
            if quantity > item.quantity - item.returned_quantity:
                raise ValueError(f"Return quantity exceeds the remaining quantity for {item.product_name}")
            sale_movement = StockMovement.query.filter_by(
                store_id=store.id,
                related_order_id=order.id,
                product_id=item.product_id,
                variation_id=item.variation_id,
                movement_type="order_sale",
                idempotency_key=f"order:{order.id}:sale:item:{item.id}",
            ).first()
            if not sale_movement:
                raise ValueError(
                    f"Inventory history for {item.product_name} is unavailable; update stock manually"
                )
            stock = _item_stock(item)
            if not stock:
                raise ValueError(f"Inventory for {item.product_name} is no longer available")
            previous = stock.stock_quantity
            stock.stock_quantity += quantity
            if returned_item["disposition"] == "damaged":
                stock.damaged_quantity += quantity
                movement_type = "return_damaged"
            elif returned_item["disposition"] == "inspection_pending":
                stock.pending_inspection_quantity += quantity
                movement_type = "return_inspection"
            else:
                movement_type = "return_good"
            item.returned_quantity += quantity
            db.session.add(StockMovement(
                store_id=store.id,
                product_id=item.product_id,
                variation_id=item.variation_id,
                movement_type=movement_type,
                quantity=quantity,
                previous_quantity=previous,
                updated_quantity=stock.stock_quantity,
                reason=f"Return for order {order.order_number}",
                related_order_id=order.id,
                idempotency_key=f"order-return:{return_record.id}:item:{item.id}",
            ))
            recorded_items.append({
                **returned_item,
                "product_name": item.product_name,
                "variation": item.variation_snapshot,
            })
        return_record.items = recorded_items
        _activity(
            order, seller_id, "return_recorded",
            f"Return recorded for {len(recorded_items)} order item(s).",
            {"return_id": return_record.id, "items": recorded_items, "notes": notes},
        )
        if order.status == "delivered" and all(
            item.returned_quantity >= item.quantity for item in order.items
        ):
            _status(order, "returned", seller_id, "All order items returned")
        db.session.commit()
    except ValueError as exc:
        db.session.rollback()
        return _error(str(exc))
    except IntegrityError:
        db.session.rollback()
        return _error("Return conflicts with an existing request", 409)
    return jsonify(
        order=_json_order(order, include_history=True),
        return_record={
            "id": return_record.id,
            "items": return_record.items,
            "notes": return_record.notes,
            "created_at": return_record.created_at.isoformat(),
        },
        replayed=False,
    ), 201


@order_bp.route("/<int:order_id>/repeat", methods=["POST"])
@jwt_required()
def repeat_order(order_id):
    store = _store()
    source = _load_order(store.id, order_id) if store else None
    if not source:
        return _error("Order not found", 404)
    try:
        items = []
        for item in source.items:
            product = Product.query.filter_by(id=item.product_id, store_id=store.id, is_active=True).first()
            if not product:
                raise ValueError(f"{item.product_name} is no longer active")
            variation_id = item.variation_id
            price = None
            if variation_id:
                variation = ProductVariation.query.filter_by(
                    id=variation_id, product_id=product.id, store_id=store.id, is_active=True
                ).first()
                if not variation:
                    raise ValueError(f"Variation for {product.name} is no longer available")
                price = variation.selling_price or product.selling_price
            else:
                price = product.selling_price
            items.append({
                "product_id": product.id, "variation_id": variation_id,
                "quantity": item.quantity, "unit_price": str(price),
            })
    except ValueError as exc:
        return _error(str(exc))
    return jsonify(repeat_from=source.id, order={
        "customer_id": source.customer_id,
        "delivery_method": source.delivery_method,
        "delivery_address": {
            "recipient_name": source.shipping_name, "phone": source.shipping_phone,
            "address_line": source.shipping_address, "city": source.shipping_city,
            "state": source.shipping_state, "pincode": source.shipping_pincode,
            "country": source.shipping_country,
        },
        "items": items,
    })


def _message_for(order, store, stage):
    stage = stage or order.status
    labels = {
        "new": "Order received", "confirmed": "Order confirmed",
        "processing": "Your order is being processed",
        "ready_to_pack": "Your order is ready to pack", "packed": "Your order has been packed",
        "shipped": "Your order has been shipped", "out_for_delivery": "Your order is out for delivery",
        "delivered": "Your order has been delivered", "cancelled": "Your order was cancelled",
        "returned": "Your order return was recorded", "failed": "There is an issue with your order",
        "delivery_issue": "There is a delivery issue with your order",
    }
    items = ", ".join(f"{item.product_name} × {item.quantity}" for item in order.items)
    message = f"Hello {order.customer.name if order.customer else order.shipping_name or 'there'},\n\n{labels.get(stage, 'An update for your order')} ({order.order_number}) from {store.name}."
    if items and stage in ("confirmed", "processing", "ready_to_pack"):
        message += f"\nItems: {items}."
    shipment = next((row for row in reversed(order.shipments) if row.tracking_number), None)
    if shipment and stage in ("shipped", "out_for_delivery", "delivered"):
        message += f"\nCourier: {shipment.courier_name or shipment.provider}. Tracking number: {shipment.tracking_number}."
        if shipment.tracking_url:
            message += f"\nTrack: {shipment.tracking_url}"
    message += "\n\nThank you."
    return message


@order_bp.route("/<int:order_id>/message-preview", methods=["GET"])
@jwt_required()
def message_preview(order_id):
    store = _store()
    order = _load_order(store.id, order_id) if store else None
    if not order:
        return _error("Order not found", 404)
    stage = request.args.get("stage", order.status).lower()
    if stage not in ORDER_STATUSES:
        return _error("Unsupported customer update stage")
    return jsonify(
        message=_message_for(order, store, stage),
        stage=stage,
        contacts={
            "email": order.customer.email if order.customer else order.shipping_email,
            "phone": order.customer.phone if order.customer else order.shipping_phone,
        },
        channels={
            "email_available": bool((order.customer.email if order.customer else order.shipping_email) and current_app.config.get("ORDER_MAIL_USERNAME") and current_app.config.get("ORDER_MAIL_PASSWORD") and not (order.customer and order.customer.order_updates_opt_out)),
            "whatsapp_connected": False,
            "whatsapp_setup_required": True,
            "whatsapp_setup_url": "/whatsapp",
            "customer_opted_out": bool(order.customer and order.customer.order_updates_opt_out),
        },
    )


def _send_email(recipient, subject, body, store_name, attachment=None):
    from app.services.order_email import send_order_update_email
    return send_order_update_email(recipient, subject, body, store_name, attachment=attachment)


def _send_updates(order, store, channels, message, idempotency_key, seller_id, retry_of=None, attachment=None, subject_prefix=None):
    output = []
    for channel in channels:
        recipient = ((order.customer.email if order.customer else None) or order.shipping_email) if channel == "email" else (
            (order.customer.phone if order.customer else None) or order.shipping_phone
        )
        channel_key = f"{idempotency_key}:{channel}"
        existing = CustomerCommunication.query.filter_by(
            store_id=store.id, idempotency_key=channel_key
        ).first()
        if existing:
            output.append(_json_communication(existing))
            continue
        record = CustomerCommunication(
            store_id=store.id, order_id=order.id, customer_id=order.customer_id,
            channel=channel, recipient=recipient or "(missing)",
            message_content=message, order_stage=order.status,
            sending_status="pending", delivery_status="unknown",
            idempotency_key=channel_key, retry_of_id=retry_of.id if retry_of else None,
            initiated_by=seller_id,
        )
        db.session.add(record)
        db.session.flush()
        if not recipient:
            record.sending_status = "failed"
            record.failure_reason = f"Customer {channel} contact is missing"
        elif order.customer and order.customer.order_updates_opt_out:
            record.sending_status = "failed"
            record.failure_reason = "Customer has opted out of order updates"
        elif channel == "whatsapp":
            from app.services.whatsapp import normalize_phone
            phone = normalize_phone(recipient)
            if not phone:
                record.sending_status = "failed"
                record.failure_reason = "Customer phone number is not valid for WhatsApp"
            else:
                queued = WhatsAppMessage(
                    store_id=store.id,
                    seller_id=seller_id,
                    phone_number=phone,
                    direction="outbound",
                    message_type="text",
                    message_content=message,
                    processing_status="queued",
                )
                db.session.add(queued)
                db.session.flush()
                record.provider_message_id = f"queued:{queued.id}"
                record.sending_status = "queued"
                record.failure_reason = None
        elif channel == "email":
            ok, reason = _send_email(
                recipient,
                f"{store.name} {subject_prefix or 'order update'} · {order.order_number}",
                message,
                store.name,
                attachment=attachment,
            )
            record.sending_status = "sent" if ok else "failed"
            record.delivery_status = "unknown" if ok else "failed"
            record.failure_reason = None if ok else reason
        else:
            record.sending_status = "failed"
            record.failure_reason = "Unsupported communication channel"
        activity_state = "sent" if record.sending_status == "sent" else "queued" if record.sending_status == "queued" else "failed"
        _activity(order, seller_id, "customer_message_sent" if activity_state == "sent" else "customer_message_queued" if activity_state == "queued" else "customer_message_failed",
                  f"{channel.capitalize()} update {record.sending_status}.", {"communication_id": record.id, "channel": channel})
        output.append(_json_communication(record))
    db.session.commit()
    return output


@order_bp.route("/<int:order_id>/communications", methods=["POST"])
@jwt_required()
def send_customer_update(order_id):
    store = _store()
    order = _load_order(store.id, order_id, lock=True) if store else None
    if not order:
        return _error("Order not found", 404)
    try:
        data = _body()
        channels = data.get("channels")
        if not isinstance(channels, list) or not channels or any(c not in ("email", "whatsapp") for c in channels):
            raise ValueError("Select email, WhatsApp, or both")
        channels = list(dict.fromkeys(channels))
        message = _text(data.get("message"), "message", 5000, required=True)
        key = _text(data.get("idempotency_key"), "idempotency_key", 80, required=True)
        if not re.fullmatch(r"[A-Za-z0-9._:-]+", key):
            raise ValueError("idempotency_key contains unsupported characters")
        channel_keys = [f"{key}:{channel}" for channel in ("email", "whatsapp")]
        existing = CustomerCommunication.query.filter(
            CustomerCommunication.store_id == store.id,
            CustomerCommunication.idempotency_key.in_(channel_keys),
        ).all()
        if existing and (
            {row.channel for row in existing} != set(channels)
            or any(row.order_id != order.id or row.message_content != message for row in existing)
        ):
            raise ValueError("This idempotency key was already used for a different update")
        comms = _send_updates(order, store, channels, message, key, int(get_jwt_identity()))
    except ValueError as exc:
        db.session.rollback()
        return _error(str(exc))
    return jsonify(results=comms), 200


@order_bp.route("/communications/bulk", methods=["POST"])
@jwt_required()
def send_bulk_customer_updates():
    store = _store()
    if not store:
        return _error("Store not found", 404)
    try:
        data = _body()
        raw_ids = data.get("order_ids")
        if not isinstance(raw_ids, list) or not raw_ids:
            raise ValueError("Select at least one order")
        order_ids = []
        for value in raw_ids:
            try:
                order_id = int(value)
            except (TypeError, ValueError) as exc:
                raise ValueError("order_ids must be integers") from exc
            if order_id not in order_ids:
                order_ids.append(order_id)
        if len(order_ids) > 100:
            raise ValueError("Select no more than 100 orders for one bulk send")
        channels = data.get("channels")
        if not isinstance(channels, list) or not channels or any(c not in ("email", "whatsapp") for c in channels):
            raise ValueError("Select email, WhatsApp, or both")
        channels = list(dict.fromkeys(channels))
        personalise = bool(data.get("personalise"))
        message = _text(data.get("message"), "message", 5000, required=not personalise)
        key = _text(data.get("idempotency_key"), "idempotency_key", 80, required=True)
        if not re.fullmatch(r"[A-Za-z0-9._:-]+", key):
            raise ValueError("idempotency_key contains unsupported characters")
        seller_id = int(get_jwt_identity())
        orders = (
            Order.query.options(selectinload(Order.customer), selectinload(Order.shipments), selectinload(Order.items))
            .filter(Order.store_id == store.id, Order.id.in_(order_ids))
            .all()
        )
        found = {order.id: order for order in orders}
        missing = [order_id for order_id in order_ids if order_id not in found]
        if missing:
            raise ValueError("Order not found: " + ", ".join(str(order_id) for order_id in missing))
        results = []
        sent = 0
        failed = 0
        for order_id in order_ids:
            order = found[order_id]
            order_message = _message_for(order, store, order.status) if personalise else message
            order_key = f"{key}:order:{order_id}"
            comms = _send_updates(order, store, channels, order_message, order_key, seller_id)
            for row in comms:
                if row.get("sending_status") == "sent":
                    sent += 1
                else:
                    failed += 1
            results.append({"order_id": order_id, "results": comms})
    except ValueError as exc:
        db.session.rollback()
        return _error(str(exc))
    return jsonify(
        results=results,
        summary={"orders": len(order_ids), "sent": sent, "failed": failed},
    ), 200


@order_bp.route("/communications/<int:communication_id>/retry", methods=["POST"])
@jwt_required()
def retry_customer_update(communication_id):
    store = _store()
    if not store:
        return _error("Store not found", 404)
    original = CustomerCommunication.query.filter_by(id=communication_id, store_id=store.id).first()
    if not original:
        return _error("Communication not found", 404)
    if original.sending_status != "failed":
        return _error("Only failed updates can be retried", 409)
    order = _load_order(store.id, original.order_id, lock=True)
    if not order:
        return _error("Order not found", 404)
    key = f"retry:{original.id}:{secrets.token_urlsafe(12)}"
    return jsonify(results=_send_updates(
        order, store, [original.channel], original.message_content,
        key, int(get_jwt_identity()), retry_of=original,
    )), 201


def _spreadsheet_safe(value):
    if isinstance(value, str) and value.lstrip(" \t\r\n")[:1] in ("=", "+", "-", "@"):
        return "'" + value
    return value


def _date_range():
    start_raw, end_raw = request.args.get("start_date"), request.args.get("end_date")
    try:
        start = date.fromisoformat(start_raw) if start_raw else None
        end = date.fromisoformat(end_raw) if end_raw else None
    except ValueError:
        raise ValueError("start_date and end_date must use YYYY-MM-DD") from None
    if start and end and end < start:
        raise ValueError("end_date must be on or after start_date")
    return start, end


def _export_query(store):
    query = Order.query.filter_by(store_id=store.id)
    start, end = _date_range()
    if start:
        query = query.filter(Order.created_at >= datetime.combine(start, time.min, timezone.utc))
    if end:
        query = query.filter(Order.created_at < datetime.combine(end + timedelta(days=1), time.min, timezone.utc))
    status = request.args.get("status")
    if status:
        if status == "needs_attention":
            query = query.filter(Order.status.in_(("failed", "delivery_issue")))
        elif status == "cancelled_returned":
            query = query.filter(Order.status.in_(("cancelled", "returned")))
        elif status == "processed":
            query = query.filter(Order.status.in_(("processing", "ready_to_pack", "packed")))
        elif status == "new":
            query = query.filter(Order.status.in_(("new", "pending")))
        elif status in ORDER_STATUSES or status == "pending":
            query = query.filter(Order.status == status)
        else:
            raise ValueError("Unsupported order status")
    payment_status = request.args.get("payment_status")
    if payment_status:
        if payment_status not in PAYMENT_STATUSES:
            raise ValueError("Unsupported payment status")
        matching_ids = [
            order.id for order in query.options(selectinload(Order.payments)).all()
            if _payment_totals(order)["payment_status"] == payment_status
        ]
        query = query.filter(Order.id.in_(matching_ids or [-1]))
    search = (request.args.get("search") or "").strip()
    if search:
        query = _apply_order_search(query, store.id, search)
    customer_id = request.args.get("customer_id")
    if customer_id:
        query = query.filter(Order.customer_id == _integer(customer_id, "customer_id"))
    product_id = request.args.get("product_id")
    if product_id:
        query = query.filter(Order.id.in_(
            select(OrderItem.order_id).filter(OrderItem.product_id == _integer(product_id, "product_id"))
        ))
    ids = request.args.get("ids")
    if ids:
        try:
            order_ids = [_integer(item, "order_id") for item in ids.split(",") if item.strip()]
        except ValueError:
            raise ValueError("ids must be a comma-separated list of order IDs") from None
        if len(order_ids) > 500:
            raise ValueError("Select at most 500 orders at once")
        query = query.filter(Order.id.in_(order_ids or [-1]))
    return query, start, end


@order_bp.route("/export", methods=["GET"])
@jwt_required()
def export_orders():
    store = _store()
    if not store:
        return _error("Store not found", 404)
    try:
        query, start, end = _export_query(store)
    except ValueError as exc:
        return _error(str(exc))
    orders = query.options(
        selectinload(Order.customer), selectinload(Order.items),
        selectinload(Order.payments), selectinload(Order.shipments),
        selectinload(Order.status_history), selectinload(Order.communications),
    ).order_by(Order.created_at.desc()).limit(10000).all()
    if not orders:
        return _error("No orders match the selected export filters", 404)
    export_format = request.args.get("format", "xlsx").lower()
    if export_format not in ("csv", "xlsx"):
        return _error("format must be csv or xlsx")
    selected_ids = {row.id for row in orders}
    summary_headings = [
        "Order ID", "Order Date", "Customer ID", "Customer Name", "Customer Mobile",
        "Customer Email", "Order Status", "Payment Status", "Delivery Method",
        "Items", "Quantity", "Subtotal", "Discount", "Delivery Charge",
        "Additional Charges", "Total", "Amount Paid", "Amount Due", "Payment Method",
        "Courier", "AWB", "Tracking Link", "Shipment Status", "City", "State",
        "PIN Code", "Notes", "Last Updated",
    ]
    summary_rows = []
    item_rows = []
    payment_rows = []
    shipment_rows = []
    status_rows = []
    communication_rows = []
    customers = {}
    for order in orders:
        totals = _payment_totals(order)
        customer = order.customer
        if customer:
            customers[customer.id] = customer
        shipment = order.shipments[0] if order.shipments else None
        summary_rows.append([
            order.order_number, order.created_at.isoformat() if order.created_at else "",
            f"CUS-{customer.id:06d}" if customer else "", customer.name if customer else order.shipping_name,
            customer.phone if customer else order.shipping_phone, customer.email if customer else order.shipping_email,
            order.status, totals["payment_status"], order.delivery_method, len(order.items),
            sum(item.quantity for item in order.items), str(order.subtotal or 0),
            str(order.discount_amount or 0), str(order.shipping_charge or 0),
            str(order.additional_charge or 0), str(order.total_amount or 0),
            str(totals["amount_paid"]), str(totals["amount_due"]), order.payment_method,
            shipment.courier_name if shipment else "", shipment.tracking_number if shipment else "",
            shipment.tracking_url if shipment else "", shipment.tracking_status if shipment else "",
            order.shipping_city or "", order.shipping_state or "", order.shipping_pincode or "",
            order.notes or "", order.updated_at.isoformat() if order.updated_at else "",
        ])
        for item in order.items:
            category = Category.query.filter_by(id=item.product.category_id).first() if item.product and item.product.category_id else None
            item_rows.append([
                order.order_number, order.created_at.isoformat() if order.created_at else "",
                item.product_id or "", item.product_name, item.sku or "", item.barcode_snapshot or "",
                item.variation_snapshot or "", item.quantity, str(item.unit_price),
                str(item.discount_amount or 0), str(item.line_total),
                category.name if category else "", item.product_id or "",
            ])
        for payment in order.payments:
            payment_rows.append([
                order.order_number, payment.id, payment.payment_date.isoformat(),
                payment.payment_method, payment.transaction_reference or "", str(payment.amount),
                payment.status, payment.kind, totals["amount_due"],
            ])
        for shipping in order.shipments:
            shipment_rows.append([
                order.order_number, shipping.id, shipping.courier_name or shipping.provider,
                shipping.shipment_reference or "", shipping.tracking_number or "",
                shipping.tracking_url or "", shipping.booking_status, shipping.tracking_status or "",
                str(shipping.shipping_charge) if shipping.shipping_charge is not None else "",
                shipping.booked_at.isoformat() if shipping.booked_at else "",
                shipping.last_tracking_update.isoformat() if shipping.last_tracking_update else "",
            ])
        for history in order.status_history:
            status_rows.append([
                order.order_number, history.previous_status or "", history.new_status,
                history.changed_by, history.changed_at.isoformat(), history.notes or "",
            ])
        for communication in order.communications:
            communication_rows.append([
                order.order_number, communication.customer_id or "", communication.channel,
                communication.recipient, communication.order_stage,
                communication.message_content, communication.initiated_at.isoformat(),
                communication.sending_status, communication.delivery_status,
                communication.provider_message_id or "", communication.failure_reason or "",
            ])
    if export_format == "csv":
        output = io.StringIO()
        writer = csv.writer(output)
        writer.writerow([_spreadsheet_safe(v) for v in summary_headings])
        writer.writerows([_spreadsheet_safe(v) for v in row] for row in summary_rows)
        response = make_response("\ufeff" + output.getvalue())
        response.headers["Content-Type"] = "text/csv; charset=utf-8"
        response.headers["Content-Disposition"] = 'attachment; filename="orders.csv"'
        return response
    try:
        from openpyxl import Workbook
    except ImportError:
        return _error("XLSX support is unavailable; install openpyxl", 503)
    sheets = {
        "Order Summary": (summary_headings, summary_rows),
        "Order Items": (["Order ID", "Order Date", "Product ID", "Product Name Snapshot", "SKU Snapshot", "Barcode", "Variation", "Quantity", "Unit Price", "Discount", "Item Total", "Category", "Current Product Reference"], item_rows),
        "Payments": (["Order ID", "Payment ID", "Payment Date", "Method", "Transaction Reference", "Amount", "Status", "Type", "Amount Due"], payment_rows),
        "Shipping": (["Order ID", "Shipment ID", "Courier", "Booking Reference", "AWB", "Tracking Link", "Booking Status", "Shipment Status", "Shipping Charge", "Booked At", "Last Tracking Update"], shipment_rows),
        "Status History": (["Order ID", "Previous Status", "New Status", "Changed By Seller ID", "Changed At", "Notes"], status_rows),
        "Customer Updates": (["Order ID", "Customer ID", "Channel", "Recipient", "Order Stage", "Message Content", "Initiated At", "Sending Status", "Delivery Status", "Provider Reference", "Failure Reason"], communication_rows),
        "Customers": (["Customer ID", "Name", "Mobile", "Email", "Address", "City", "State", "PIN", "Customer Notes"], [[f"CUS-{c.id:06d}", c.name, c.phone, c.email or "", c.address or "", c.city or "", c.state or "", c.pincode or "", c.notes or ""] for c in customers.values()]),
    }
    workbook = Workbook()
    for index, (title, (headings, rows)) in enumerate(sheets.items()):
        sheet = workbook.active if index == 0 else workbook.create_sheet()
        sheet.title = title
        sheet.append([_spreadsheet_safe(v) for v in headings])
        for row in rows:
            sheet.append([_spreadsheet_safe(v) for v in row])
    info = workbook.create_sheet("Export Information")
    info.append(["Store Name", store.name])
    info.append(["Export Date", datetime.now(timezone.utc).isoformat()])
    info.append(["Selected Start Date", start.isoformat() if start else ""])
    info.append(["Selected End Date", end.isoformat() if end else ""])
    info.append(["Orders Exported", len(selected_ids)])
    info.append(["Order Items Exported", len(item_rows)])
    info.append(["Customers Included", len(customers)])
    output = io.BytesIO()
    workbook.save(output)
    response = make_response(output.getvalue())
    response.headers["Content-Type"] = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    response.headers["Content-Disposition"] = 'attachment; filename="orders.xlsx"'
    return response


@order_bp.route("/<int:order_id>/documents/<document_type>", methods=["GET"])
@jwt_required()
def order_document(order_id, document_type):
    store = _store()
    order = _load_order(store.id, order_id) if store else None
    if not order:
        return _error("Order not found", 404)
    if document_type not in ("invoice", "shipping-label"):
        return _error("Document type must be invoice or shipping-label")
    from flask import render_template_string
    detail = _json_order(order, include_history=True)
    customer = detail["customer"]
    shipping = detail["shipping"]
    if document_type == "shipping-label":
        if order.delivery_method != "delivery":
            return _error("Shipping labels are only available for delivery orders", 409)
        label = order.shipping_label_data
        if not label:
            label = _shipping_label_snapshot(order, order.store, {"parcel": {}}, [{
                "product_name": item.product_name,
                "variation_snapshot": item.variation_snapshot,
                "quantity": item.quantity,
            } for item in order.items])
        # Older saved labels may predate some fields used by the print template.
        # Normalize the nested objects so missing values render as blanks instead
        # of raising a Jinja UndefinedError while printing.
        if not isinstance(label, dict):
            label = {}
        label.setdefault("order", {})
        label.setdefault("carrier", {})
        label.setdefault("barcodes", {})
        label.setdefault("sender", {})
        label.setdefault("recipient", {})
        label.setdefault("parcel", {})
        label.setdefault("items", [])
        for section in ("order", "carrier", "barcodes", "sender", "recipient", "parcel"):
            if not isinstance(label[section], dict):
                label[section] = {}
        label.setdefault("created_at", order.created_at.isoformat() if order.created_at else datetime.now(timezone.utc).isoformat())
        label["order"].setdefault("number", order.order_number)
        label["carrier"].setdefault("service_name", "Shipping")
        label["carrier"].setdefault("tracking_number", "")
        label["carrier"].setdefault("label_url", None)
        label["carrier"].setdefault("courier_name", None)
        label["carrier"].setdefault("provider", None)
        label["carrier"].setdefault("mode", "demo")
        label.setdefault("label_type", "demo")
        label["barcodes"].setdefault("order", {"value": label["order"]["number"]})
        label["barcodes"].setdefault("shipment", {"value": label["carrier"]["tracking_number"] or f"DEMO-AWB-{order.id:010d}"})
        for kind in ("order", "shipment"):
            if not isinstance(label["barcodes"].get(kind), dict):
                label["barcodes"][kind] = {"value": ""}
            label["barcodes"][kind].setdefault("value", "")
        label["barcodes"]["order"]["value"] = _code39_text(label["barcodes"]["order"]["value"] or label["order"]["number"])
        label["barcodes"]["shipment"]["value"] = _code39_text(label["barcodes"]["shipment"]["value"] or label["carrier"]["tracking_number"] or f"DEMO-AWB-{order.id:010d}")
        real_shipment = Shipment.query.filter(
            Shipment.order_id == order.id,
            Shipment.booking_status.in_(("booked", "manual_confirmed")),
            Shipment.tracking_number.isnot(None),
        ).order_by(Shipment.id.desc()).first()
        if real_shipment:
            label["label_type"] = "carrier"
            label["carrier"].update({
                "mode": "carrier",
                "provider": real_shipment.provider,
                "courier_name": real_shipment.courier_name,
                "service_name": real_shipment.service_name or label["carrier"].get("service_name"),
                "tracking_number": real_shipment.tracking_number,
                "label_id": real_shipment.label_id,
                "label_url": real_shipment.label_url,
            })
            label["barcodes"]["shipment"]["value"] = real_shipment.tracking_number
        if order.shipping_label_data != label:
            order.shipping_label_data = label
            db.session.commit()
        html = render_template_string(
            """<!doctype html><html lang="en"><head><meta charset="utf-8">
            <meta name="viewport" content="width=device-width, initial-scale=1">
            <title>Package label · {{ label.order.number }}</title>
            <style>
            *{box-sizing:border-box}body{margin:0;background:#eef1f5;color:#17202a;font:10px/1.25 Arial,sans-serif}
            .toolbar{max-width:760px;margin:18px auto;display:flex;justify-content:flex-end;gap:8px}
            button,.carrier-link{border:0;border-radius:6px;background:#152238;color:#fff;padding:10px 16px;font-weight:700;text-decoration:none;cursor:pointer}
            .label{width:4in;height:6in;margin:0 auto 24px;padding:.16in;background:#fff;border:1px solid #c8ced8;box-shadow:0 8px 30px #15223820;overflow:hidden}
            header{display:flex;justify-content:space-between;gap:8px;border-bottom:2px solid #152238;padding-bottom:6px}
            .brand{font-size:16px;font-weight:800;line-height:1.1;overflow-wrap:anywhere}.eyebrow{font-size:8px;letter-spacing:1px;text-transform:uppercase;color:#687386;font-weight:700}
            .order-number{text-align:right;font-weight:800;font-size:11px;overflow-wrap:anywhere}.status{margin:6px 0;padding:4px 6px;border:1px solid #d89924;background:#fff7df;color:#704900;font-weight:800;text-align:center;font-size:8px;letter-spacing:.5px}
            .status.carrier{border-color:#83b99c;background:#eaf7ef;color:#145c36}
            .addresses{display:grid;grid-template-columns:1fr 1fr;gap:6px;margin:7px 0}.address{border:1px solid #d9dee7;padding:6px;min-height:60px;overflow-wrap:anywhere}.address h2,.parcel h2{margin:0 0 3px;font-size:8px;letter-spacing:.6px;text-transform:uppercase;color:#596579}.address strong{font-size:10px}.address p{margin:2px 0}
            .parcel{border:1px solid #d9dee7;padding:6px;margin-bottom:6px}.parcel-grid,.totals{display:grid;grid-template-columns:repeat(2,1fr);gap:2px 8px}.parcel-grid span,.totals span{color:#596579}.parcel-grid strong,.totals strong{text-align:right;overflow-wrap:anywhere}
            .items{margin:5px 0;padding:0;list-style:none;border-top:1px solid #e2e6ec}.items li{display:flex;justify-content:space-between;gap:6px;padding:2px 0;border-bottom:1px solid #e2e6ec}.items li span:first-child{overflow-wrap:anywhere}.items-title{margin:4px 0 2px;font-size:8px;text-transform:uppercase;letter-spacing:.5px;color:#596579}
            .totals{padding:4px 6px;border:1px solid #d9dee7;margin:5px 0}.totals .grand-total{font-size:11px;font-weight:800;color:#17202a}
            .barcode-list{display:grid;grid-template-columns:1fr 1fr;gap:6px;margin-top:6px}.barcode-card{border:1px solid #aeb6c2;padding:4px;text-align:center;min-width:0}.barcode-card h2{font-size:7px;letter-spacing:.5px;margin:0 0 2px;color:#596579}.shipping-label-barcode{display:block;width:100%;height:34px;shape-rendering:crispEdges}.barcode-value{font:700 8px/1.1 monospace;letter-spacing:.3px;overflow-wrap:anywhere;margin-top:2px}
            .packing-notes{margin:4px 0;color:#354154;font-size:8px;overflow-wrap:anywhere}.footer{display:flex;justify-content:space-between;gap:6px;margin-top:5px;padding-top:4px;border-top:1px solid #d9dee7;color:#596579;font-size:7px}
            @page{size:4in 6in;margin:0}@media print{html,body{width:4in;height:6in;margin:0;background:#fff}.toolbar{display:none}.label{width:4in;height:6in;margin:0;border:0;box-shadow:none;page-break-after:avoid;overflow:hidden}}
            </style></head><body><div class="toolbar"><button onclick="window.print()">Print package label</button>
            {% if label.carrier.label_url %}<a class="carrier-link" href="{{ label.carrier.label_url }}" target="_blank" rel="noopener">Open carrier label</a>{% endif %}</div>
            <main class="label"><header><div><div class="eyebrow">Sender</div><div class="brand">{{ label.sender.name }}</div></div>
            <div class="order-number"><div class="eyebrow">Order</div>{{ label.order.number }}<br>{{ label.created_at[:10] }}</div></header>
            <div class="status {{ 'carrier' if label.label_type == 'carrier' else '' }}">
              {{ 'CARRIER LABEL · ' ~ (label.carrier.courier_name or label.carrier.provider or label.carrier.service_name) if label.label_type == 'carrier' else 'DEMO LABEL · COURIER SERVICE NOT BOOKED' }}
            </div>
            <section class="addresses"><article class="address"><h2>From</h2><strong>{{ label.sender.contact_name or label.sender.name }}</strong>
            <p>{{ label.sender.address or 'Store address not set' }}</p><p>{{ label.sender.phone or '' }}{% if label.sender.email %} · {{ label.sender.email }}{% endif %}</p></article>
            <article class="address"><h2>Ship to</h2><strong>{{ label.recipient.name or 'Recipient' }}</strong>
            <p>{{ label.recipient.address or '' }}</p><p>{{ [label.recipient.city,label.recipient.state,label.recipient.pincode,label.recipient.country]|select|join(', ') }}</p>
            <p>{{ label.recipient.phone or '' }}{% if label.recipient.email %} · {{ label.recipient.email }}{% endif %}</p></article></section>
            <section class="parcel"><h2>Parcel details · {{ label.carrier.service_name or 'Shipping' }}</h2><div class="parcel-grid">
            <span>Package</span><strong>{{ label.package_type or 'Parcel' }}</strong>
            <span>Weight</span><strong>{{ label.parcel.weight }} {{ label.parcel.weight_unit }}</strong>
            <span>Dimensions</span><strong>{% if label.parcel.length and label.parcel.width and label.parcel.height %}{{ label.parcel.length }} × {{ label.parcel.width }} × {{ label.parcel.height }} {{ label.parcel.dimension_unit }}{% else %}Not supplied{% endif %}</strong>
            <span>Tracking / AWB</span><strong>{{ label.carrier.tracking_number }}</strong></div></section>
            {% if label.packing_material %}<p class="packing-notes"><strong>Materials:</strong> {{ label.packing_material }}</p>{% endif %}
            {% if label.packing_notes %}<p class="packing-notes"><strong>Packing notes:</strong> {{ label.packing_notes }}</p>{% endif %}
            <h2 class="items-title">Order items</h2><ul class="items">{% for item in label["items"] %}<li><span>{{ item.name }}{% if item.variation %} · {{ item.variation }}{% endif %}{% if item.sku %}<small> · SKU {{ item.sku }}</small>{% endif %}</span><strong>× {{ item.quantity }}</strong></li>{% endfor %}</ul>
            <section class="totals"><span>Subtotal</span><strong>{{ detail.subtotal }} {{ detail.currency }}</strong>
            {% if detail.discount_amount and detail.discount_amount != '0' %}<span>Discount</span><strong>−{{ detail.discount_amount }} {{ detail.currency }}</strong>{% endif %}
            {% if detail.tax_amount and detail.tax_amount != '0' %}<span>Tax</span><strong>{{ detail.tax_amount }} {{ detail.currency }}</strong>{% endif %}
            <span>Shipping</span><strong>{{ detail.shipping_charge }} {{ detail.currency }}</strong>
            <span>Payment</span><strong>{{ detail.payment_method|replace('_',' ')|title }} · {{ detail.payment_status|replace('_',' ')|title }}</strong>
            <span>Paid / Due</span><strong>{{ detail.amount_paid }} / {{ detail.amount_due }} {{ detail.currency }}</strong>
            <span class="grand-total">Order total</span><strong class="grand-total">{{ detail.total_amount }} {{ detail.currency }}</strong></section>
            {% if detail.notes %}<p class="packing-notes"><strong>Order note:</strong> {{ detail.notes }}</p>{% endif %}
            <section class="barcode-list"><article class="barcode-card"><h2>ORDER BARCODE</h2>{{ order_barcode|safe }}<div class="barcode-value">{{ label.barcodes.order.value }}</div></article>
            <article class="barcode-card"><h2>{{ label.carrier.courier_name or 'SHIPMENT SERVICE' }} BARCODE</h2>{{ shipment_barcode|safe }}<div class="barcode-value">{{ label.barcodes.shipment.value }}</div></article></section>
            <footer class="footer"><span>{{ label.sender.name }}{% if label.sender.phone %} · {{ label.sender.phone }}{% endif %}</span><span>Generated {{ label.created_at[:10] }}</span></footer>
            </main></body></html>""",
            label=label,
            detail=detail,
            order_barcode=_code39_svg(label["barcodes"]["order"]["value"]),
            shipment_barcode=_code39_svg(label["barcodes"]["shipment"]["value"]),
        )
        response = make_response(html)
        response.headers["Content-Type"] = "text/html; charset=utf-8"
        response.headers["Content-Disposition"] = f'inline; filename="shipping-label-{order.order_number}.html"'
        return response
    line_rows = "".join(
        "<tr><td>{}</td><td>{}</td><td>{}</td><td>{}</td></tr>".format(
            _html(item["product_name"] + (f" — {item['variation']}" if item["variation"] else "")),
            _html(str(item["quantity"])),
            _html(str(item["unit_price"])),
            _html(str(item["line_total"])),
        )
        for item in detail["items"]
    )
    if document_type == "invoice":
        totals = (
            f"<p>Subtotal: {_html(detail['subtotal'])}</p>"
            f"<p>Discount: {_html(detail['discount_amount'])}</p>"
            f"<p>Delivery: {_html(detail['shipping_charge'])}</p>"
            f"<p>Additional charges: {_html(detail['additional_charge'])}</p>"
            f"<h3>Total: {_html(detail['total_amount'])} INR</h3>"
            f"<p>Paid: {_html(detail['amount_paid'])} · Due: {_html(detail['amount_due'])}"
            f" · { _html(detail['payment_status']) }</p>"
        )
    else:
        totals = ""
    html = render_template_string(
        """<!doctype html><html><head><meta charset="utf-8"><title>{{ title }}</title>
        <style>body{font:15px/1.5 Arial,sans-serif;max-width:850px;margin:32px auto;padding:0 18px;color:#222}
        header,footer{display:flex;justify-content:space-between;align-items:flex-start;gap:20px}
        table{width:100%;border-collapse:collapse;margin:24px 0}th,td{text-align:left;padding:9px;border-bottom:1px solid #ddd}
        @media print{button{display:none}body{margin:0 auto}}</style></head>
        <body><button onclick="window.print()">Print</button><header><div><h1>{{ store.name }}</h1>
        <p>{{ store.address or '' }}</p><p>{{ store.contact_number or '' }}</p></div>
        <div><h2>{{ title }}</h2><p>{{ detail.order_number }}</p><p>{{ detail.created_at }}</p></div></header>
        <hr><h3>Customer</h3><p>{{ customer.name }} · {{ customer.phone }} · {{ customer.email or '' }}</p>
        <p>{{ shipping.name or '' }} · {{ shipping.address or '' }} · {{ shipping.city or '' }},
        {{ shipping.state or '' }} {{ shipping.pincode or '' }} {{ shipping.country or '' }}</p>
        <table><thead><tr><th>Product</th><th>Quantity</th><th>Unit price</th><th>Total</th></tr></thead>
        <tbody>{{ line_rows|safe }}</tbody></table>{{ totals|safe }}
        </body></html>""",
        title="Invoice",
        store=store,
        detail=detail,
        customer=customer,
        shipping=shipping,
        line_rows=line_rows,
        totals=totals,
    )
    response = make_response(html)
    response.headers["Content-Type"] = "text/html; charset=utf-8"
    response.headers["Content-Disposition"] = f'inline; filename="invoice-{order.order_number}.html"'
    return response


def _html(value):
    from html import escape
    return escape(str(value or ""))


_CODE39 = {
    "0": "nnnwwnwnn", "1": "wnnwnnnnw", "2": "nnwwnnnnw", "3": "wnwwnnnnn",
    "4": "nnnwwnnnw", "5": "wnnwwnnnn", "6": "nnwwwnnnn", "7": "nnnwnnwnw",
    "8": "wnnwnnwnn", "9": "nnwwnnwnn", "A": "wnnnnwnnw", "B": "nnwnnwnnw",
    "C": "wnwnnwnnn", "D": "nnnnwwnnw", "E": "wnnnwwnnn", "F": "nnwnwwnnn",
    "G": "nnnnnwwnw", "H": "wnnnnwwnn", "I": "nnwnnwwnn", "J": "nnnnwwwnn",
    "K": "wnnnnnnww", "L": "nnwnnnnww", "M": "wnwnnnnwn", "N": "nnnnwnnww",
    "O": "wnnnwnnwn", "P": "nnwnwnnwn", "Q": "nnnnnnwww", "R": "wnnnnnwwn",
    "S": "nnwnnnwwn", "T": "nnnnwnwwn", "U": "wwnnnnnnw", "V": "nwwnnnnnw",
    "W": "wwwnnnnnn", "X": "nwnnwnnnw", "Y": "wwnnwnnnn", "Z": "nwwnwnnnn",
    "-": "nwnnnnwnw", ".": "wwnnnnwnn", " ": "nwwnnnwnn", "$": "nwnwnwnnn",
    "/": "nwnwnnnwn", "+": "nwnnnwnwn", "%": "nnnwnwnwn", "*": "nwnnwnwnn",
}


def _code39_text(value):
    encoded = str(value or "").upper()
    encoded = "".join(character if character in _CODE39 and character != "*" else "-" for character in encoded)
    return encoded or "0"


def _code39_svg(value):
    # Code 39 supports uppercase letters, digits, spaces and a small set of
    # punctuation. Keep the printed text identical to the scannable payload.
    encoded = _code39_text(value)
    characters = "*" + encoded + "*"
    module = 2
    bar_height = 48
    x = 12
    bars = []
    for character_index, character in enumerate(characters):
        pattern = _CODE39[character]
        for element_index, width in enumerate(pattern):
            element_width = module * (3 if width == "w" else 1)
            if element_index % 2 == 0:
                bars.append(f'<rect x="{x}" y="0" width="{element_width}" height="{bar_height}"/>')
            x += element_width
        if character_index < len(characters) - 1:
            x += module
    return '<svg class="shipping-label-barcode" role="img" aria-label="Scannable Code 39 barcode" viewBox="0 0 {0} 56" preserveAspectRatio="none" xmlns="http://www.w3.org/2000/svg"><g fill="#111">{1}</g></svg>'.format(
        x + 12, "".join(bars)
    )
