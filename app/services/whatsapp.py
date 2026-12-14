"""Verified-seller WhatsApp intake and database-backed message processing."""
import re
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation

import requests
from flask import current_app
from sqlalchemy import or_
from sqlalchemy.exc import IntegrityError

from app.extensions import db
from app.models import (
    CustomerCommunication,
    Category,
    Customer,
    Order,
    OrderActivity,
    OrderItem,
    OrderPackingTask,
    OrderStatusHistory,
    Product,
    ProductVariation,
    Seller,
    Shipment,
    ShipmentParcel,
    Store,
    WhatsAppConversation,
    WhatsAppDraft,
    WhatsAppMessage,
)

DRAFT_LIFETIME = timedelta(days=7)
CONVERSATION_LIFETIME = timedelta(days=1)


def normalize_phone(value):
    digits = re.sub(r"\D", "", str(value or ""))
    if len(digits) == 10 and digits[0] in "6789":
        digits = "91" + digits
    if digits.startswith("00"):
        digits = digits[2:]
    if not re.fullmatch(r"[1-9]\d{7,14}", digits):
        return None
    return "+" + digits


def _verified_seller(phone):
    normalized = normalize_phone(phone)
    if not normalized:
        return None
    for seller in Seller.query.filter_by(phone_verified=True).all():
        if normalize_phone(seller.number) == normalized:
            return seller
    return None


def _new_outbound(store_id, seller, phone, message):
    row = WhatsAppMessage(
        store_id=store_id,
        seller_id=seller.id,
        phone_number=phone,
        direction="outbound",
        message_type="text",
        message_content=message[:4000],
        processing_status="queued",
    )
    db.session.add(row)


def _create_draft(conversation, kind):
    now = datetime.now(timezone.utc)
    draft = WhatsAppDraft(
        conversation_id=conversation.id,
        store_id=conversation.store_id,
        seller_id=conversation.seller_id,
        draft_type=kind,
        payload={},
        status="pending",
        expires_at=now + DRAFT_LIFETIME,
    )
    db.session.add(draft)
    db.session.flush()
    conversation.active_draft_id = draft.id
    return draft


def _field_map(kind):
    common = {
        "name": "name",
        "description": "description",
        "price": "selling_price",
        "selling price": "selling_price",
        "selling_price": "selling_price",
        "stock": "initial_quantity",
        "quantity": "initial_quantity",
        "category": "category",
        "type": "product_type",
        "product type": "product_type",
        "sku": "sku",
        "image url": "image_url",
        "image_url": "image_url",
        "variation": "variation",
        "variations": "variation",
    }
    if kind == "product":
        return common
    if kind == "customer":
        return {
            "name": "name",
            "phone": "phone",
            "email": "email",
            "alternative phone": "alternative_phone",
            "address": "address",
            "city": "city",
            "state": "state",
            "pincode": "pincode",
            "notes": "notes",
        }
    if kind == "order":
        return {
            "customer phone": "customer_phone",
            "customer_phone": "customer_phone",
            "customer name": "customer_name",
            "customer_name": "customer_name",
            "item": "item",
            "items": "item",
            "delivery method": "delivery_method",
            "delivery_method": "delivery_method",
            "address": "address",
            "city": "city",
            "state": "state",
            "pincode": "pincode",
            "payment method": "payment_method",
            "payment_method": "payment_method",
            "shipping charge": "shipping_charge",
        }
    return {
        "order": "order",
        "order number": "order",
        "provider": "provider",
        "weight": "weight",
        "length": "length",
        "width": "width",
        "height": "height",
        "package": "package_type",
    }


def _parse_fields(kind, message, payload):
    field_map = _field_map(kind)
    parsed_any = False
    for line in message.splitlines():
        match = re.match(r"\s*([A-Za-z _-]{2,30})\s*:\s*(.*?)\s*$", line)
        if not match:
            continue
        label = re.sub(r"[-_]+", " ", match.group(1).strip().lower())
        key = field_map.get(label)
        value = match.group(2).strip()
        if not key or not value:
            continue
        parsed_any = True
        if key == "item":
            payload.setdefault("items", []).append(value)
        elif key == "variation":
            payload.setdefault("variations", []).append(value)
        else:
            payload[key] = value
    return parsed_any


def _draft_prompt(draft):
    kind, payload = draft.draft_type, draft.payload or {}
    required = {
        "product": [("name", "product name"), ("category", "an existing category"),
                    ("selling_price", "selling price"), ("initial_quantity", "stock quantity")],
        "customer": [("name", "customer name"), ("phone", "customer phone")],
        "order": [("customer_phone", "customer phone"), ("customer_name", "customer name"),
                  ("items", "at least one item (SKU x quantity)")],
        "shipment": [("order", "order number"), ("provider", "provider (India Post or DTDC)"),
                     ("weight", "packed parcel weight in kg")],
    }[kind]
    missing = [label for key, label in required if not payload.get(key)]
    if kind == "product" and payload.get("variations") and payload.get("initial_quantity") in (None, ""):
        missing = [label for key, label in required if key != "initial_quantity" and not payload.get(key)]
    if kind == "order" and payload.get("customer_phone"):
        from app.routes.customer import _phone
        try:
            phone = _phone(payload["customer_phone"], required=True)
        except ValueError:
            phone = None
        if phone and Customer.query.filter_by(
            store_id=draft.store_id, phone=phone, is_active=True,
        ).first():
            missing = [label for key, label in required if key != "customer_name" and not payload.get(key)]
    if kind == "order":
        delivery = payload.get("delivery_method", "delivery").lower()
        if delivery == "delivery":
            missing.extend(label for key, label in (
                ("address", "delivery address"), ("city", "delivery city"),
                ("state", "delivery state"), ("pincode", "delivery PIN code"),
            ) if not payload.get(key))
    if missing:
        return "Please send " + missing[0] + ". You can include more fields as `Field: value`."
    return (
        "Draft is ready. Review the details in your messages, then reply CONFIRM to save it "
        "or CANCEL to discard it."
    )


def _parse_variations(values, stock):
    parsed = []
    for raw in values:
        if "=" not in raw:
            raise ValueError("Use variations like `Variation: Size=S:5, M:5` with a stock quantity for each value.")
        name, entries = raw.split("=", 1)
        name = name.strip()
        if not name or len(name) > 100:
            raise ValueError("Variation name must be between 1 and 100 characters")
        for entry in entries.split(","):
            value, sep, quantity = entry.strip().rpartition(":")
            if not sep or not value:
                raise ValueError("Each variation value needs a quantity, for example `Size=S:5, M:5`.")
            if not re.fullmatch(r"\d{1,9}", quantity.strip()):
                raise ValueError("Variation quantities must be whole non-negative numbers")
            parsed.append({"name": name, "value": value.strip(), "initial_quantity": int(quantity.strip())})
    if parsed and stock not in (None, ""):
        raise ValueError("When variations are provided, set stock per variation and omit the parent stock field.")
    return parsed


def _confirm_product(draft):
    from app.routes.product import _create_product

    payload = draft.payload or {}
    category = Category.query.filter(
        Category.store_id == draft.store_id,
        Category.is_active.is_(True),
        Category.name.ilike(payload["category"].strip()),
    ).first()
    if not category:
        raise ValueError("That category is not in your store. Add it in Products first, then update this draft with `Category: ...`.")
    variations = _parse_variations(payload.get("variations", []), payload.get("initial_quantity"))
    image_url = payload.get("image_url")
    if image_url and not re.fullmatch(r"https?://\S+", image_url, re.IGNORECASE):
        raise ValueError("Image URL must start with http:// or https://.")
    product_data = {
        "name": payload["name"],
        "category_id": category.id,
        "selling_price": payload["selling_price"],
        "initial_quantity": 0 if variations else payload["initial_quantity"],
        "description": payload.get("description"),
        "product_type": payload.get("product_type"),
        "sku": payload.get("sku"),
        "image_url": image_url,
        "variations": variations,
    }
    product = _create_product(draft.store_id, product_data)
    draft.product_id = product.id
    return f"Product {product.name} was created (SKU {product.sku})."


def _confirm_customer(draft):
    from app.routes.customer import _email, _phone

    payload = draft.payload or {}
    phone = _phone(payload.get("phone"), required=True)
    if Customer.query.filter_by(store_id=draft.store_id, phone=phone, is_active=True).first():
        raise ValueError("A customer with this phone already exists in your store. Update that customer from the Customers page instead.")
    customer = Customer(
        store_id=draft.store_id,
        name=payload["name"].strip()[:150],
        phone=phone,
        email=_email(payload.get("email")),
        alternative_phone=_phone(payload.get("alternative_phone")),
        address=(payload.get("address") or "")[:2000] or None,
        city=(payload.get("city") or "")[:100] or None,
        state=(payload.get("state") or "")[:100] or None,
        pincode=(payload.get("pincode") or "")[:10] or None,
        notes=(payload.get("notes") or "")[:10000] or None,
    )
    db.session.add(customer)
    db.session.flush()
    draft.customer_id = customer.id
    return f"Customer {customer.name} was added."


def _order_items(store_id, raw_items):
    from app.routes.orders import _item_data

    result = []
    for raw in raw_items:
        match = re.fullmatch(r"\s*(\S+)\s*(?:x|:)\s*(\d+)\s*", raw, flags=re.IGNORECASE)
        if not match:
            raise ValueError("Order items must use `Item: SKU x quantity`, for example `Item: SKU-123 x 2`.")
        sku, quantity = match.group(1), int(match.group(2))
        product = Product.query.filter_by(store_id=store_id, sku=sku, is_active=True).first()
        variation = None
        if not product:
            variation = ProductVariation.query.join(Product).filter(
                Product.store_id == store_id,
                ProductVariation.sku == sku,
                ProductVariation.is_active.is_(True),
                Product.is_active.is_(True),
            ).first()
            product = variation.product if variation else None
        if not product:
            raise ValueError(f"SKU {sku} was not found in your store.")
        result.append(_item_data(store_id, {
            "product_id": product.id,
            "variation_id": variation.id if variation else None,
            "quantity": quantity,
        }))
    return result


def _confirm_order(draft):
    import secrets
    from app.routes.orders import (
        DELIVERY_METHODS,
        PACKING_TASKS,
        _activity,
        _address_snapshot,
        _money,
        _payment_totals,
        _resolve_customer,
        _status,
    )

    payload = draft.payload or {}
    store = db.session.get(Store, draft.store_id)
    phone = payload["customer_phone"]
    existing_customer = Customer.query.filter_by(
        store_id=store.id, phone=phone, is_active=True,
    ).first()
    customer_id = existing_customer.id if existing_customer else None
    customer_payload = {
        "name": payload.get("customer_name") or "",
        "phone": phone,
    }
    customer = _resolve_customer(store, {"customer": customer_payload}, customer_id=customer_id)
    item_data = _order_items(store.id, payload["items"])
    delivery_method = payload.get("delivery_method", "delivery").strip().lower()
    if delivery_method not in DELIVERY_METHODS:
        raise ValueError("Delivery method must be delivery, local_handover, or customer_pickup.")
    subtotal = sum((item["unit_price"] * item["quantity"] for item in item_data), Decimal("0"))
    shipping = _money(payload.get("shipping_charge"), "Shipping charge")
    total = subtotal + shipping
    seller_id = draft.seller_id
    payment_method = (payload.get("payment_method") or "cod").strip().lower()
    if payment_method not in ("cash", "upi", "bank_transfer", "online", "cod", "other"):
        raise ValueError("Payment method must be cash, UPI, bank transfer, online, COD, or other.")
    order = Order(
        store_id=store.id,
        customer_id=customer.id,
        order_number=f"ORD-{store.id:04d}-{secrets.token_hex(4).upper()}",
        order_source="whatsapp",
        status="new",
        payment_method=payment_method,
        delivery_method=delivery_method,
        subtotal=subtotal,
        discount_amount=Decimal("0"),
        shipping_charge=shipping,
        additional_charge=Decimal("0"),
        total_amount=total,
        currency="INR",
    )
    _address_snapshot(order, customer, {
        "delivery_address": {
            "recipient_name": customer.name,
            "phone": customer.phone,
            "address_line": payload.get("address"),
            "city": payload.get("city"),
            "state": payload.get("state"),
            "pincode": payload.get("pincode"),
        },
    }, delivery_method)
    db.session.add(order)
    db.session.flush()
    for item in item_data:
        order.items.append(OrderItem(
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
    for task_key, label in PACKING_TASKS:
        db.session.add(OrderPackingTask(order_id=order.id, task_key=task_key, label=label))
    db.session.add(OrderStatusHistory(
        order_id=order.id, previous_status=None, new_status="new",
        changed_by=seller_id, notes="Created from WhatsApp seller workflow",
    ))
    _activity(order, seller_id, "order_created", "Order created from WhatsApp seller workflow.")
    _status(order, "confirmed", seller_id, "Confirmed by seller on WhatsApp")
    _payment_totals(order)
    draft.order_id = order.id
    return f"Order {order.order_number} was created and stock reserved. Next, start a shipment draft with `Add shipment`."


def _confirm_shipment(draft):
    payload = draft.payload or {}
    order_number = payload["order"].strip()
    order = Order.query.filter_by(store_id=draft.store_id, order_number=order_number).first()
    if not order:
        raise ValueError("Order number was not found in your store.")
    if order.delivery_method != "delivery":
        raise ValueError("Courier shipments are only available for delivery orders.")
    if not all((order.shipping_name, order.shipping_phone, order.shipping_address,
                order.shipping_city, order.shipping_state, order.shipping_pincode)):
        raise ValueError("The order needs a complete delivery address before a shipment can be prepared.")
    existing_active = Shipment.query.filter(
        Shipment.order_id == order.id,
        Shipment.booking_status.in_(("booking_requested", "pickup_requested", "booked", "manual_confirmed")),
    ).first()
    if existing_active:
        raise ValueError("An active shipment already exists for this order.")
    provider = re.sub(r"[\s_-]+", "", payload["provider"].strip().lower())
    if provider not in ("dtdc", "indiapost"):
        raise ValueError("Provider must be DTDC or India Post.")
    try:
        weight = Decimal(payload["weight"])
    except (InvalidOperation, TypeError, ValueError):
        raise ValueError("Parcel weight must be a positive number in kg.") from None
    if not weight.is_finite() or weight <= 0 or weight > Decimal("500"):
        raise ValueError("Parcel weight must be greater than 0 and no more than 500 kg.")
    shipment = Shipment(
        order_id=order.id,
        provider=provider,
        courier_name="India Post" if provider == "indiapost" else "DTDC",
        booking_status="not_booked",
        tracking_status="pending",
    )
    db.session.add(shipment)
    db.session.flush()
    dimensions = {}
    for key in ("length", "width", "height"):
        raw = payload.get(key)
        if not raw:
            dimensions[key] = None
            continue
        try:
            value = Decimal(raw)
        except (InvalidOperation, TypeError, ValueError):
            raise ValueError(f"Parcel {key} must be a positive number.") from None
        if not value.is_finite() or value <= 0 or value > 500:
            raise ValueError(f"Parcel {key} must be greater than 0 and no more than 500.")
        dimensions[key] = value
    db.session.add(ShipmentParcel(
        shipment_id=shipment.id,
        parcel_number=1,
        weight=weight,
        weight_unit="kg",
        length=dimensions["length"],
        width=dimensions["width"],
        height=dimensions["height"],
        dimension_unit="cm",
        package_type=(payload.get("package_type") or "")[:50] or None,
    ))
    db.session.add(OrderActivity(
        order_id=order.id,
        activity_type="shipment_draft_created",
        description=f"{provider.upper()} shipment draft prepared from WhatsApp; not booked.",
        details={"shipment_id": shipment.id},
        created_by=draft.seller_id,
    ))
    draft.shipment_id = shipment.id
    return (
        f"Shipment draft {shipment.id} was saved. No label or carrier booking was created. "
        "Use the Shipping page to continue; label generation is not currently supported by the configured carrier APIs."
    )


def _confirm(draft):
    if draft.status != "pending":
        return "This draft is no longer pending; it was not created again."
    expires_at = draft.expires_at
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=timezone.utc)
    if expires_at <= datetime.now(timezone.utc):
        draft.status = "cancelled"
        return "This draft expired and was cancelled. Start a new draft to continue."
    if draft.draft_type == "product":
        result = _confirm_product(draft)
    elif draft.draft_type == "customer":
        result = _confirm_customer(draft)
    elif draft.draft_type == "order":
        result = _confirm_order(draft)
    else:
        result = _confirm_shipment(draft)
    draft.status = "created"
    return result


def _handle_message(conversation, message):
    now = datetime.now(timezone.utc)
    conversation_expiry = conversation.expires_at
    if conversation_expiry.tzinfo is None:
        conversation_expiry = conversation_expiry.replace(tzinfo=timezone.utc)
    if conversation_expiry <= now:
        conversation.active_draft_id = None
    content = (message.message_content or "").strip()
    lower = content.casefold()
    if message.message_type != "text":
        return (
            "I received media, but WhatsApp image processing is not enabled because this project "
            "does not yet have durable image storage. Send an image URL as `Image URL: https://...` instead."
        )
    if lower in ("help", "menu", "hi", "hello"):
        return (
            "Seller tools: reply `Add product`, `Add customer`, `Add order`, or `Add shipment`. "
            "Send draft details as `Field: value`, then reply CONFIRM or CANCEL. "
            "Use LIST to see pending drafts, USE <id> to switch drafts, or CANCEL to stop."
        )
    if lower == "list":
        now = datetime.now(timezone.utc)
        drafts = WhatsAppDraft.query.filter_by(
            conversation_id=conversation.id, status="pending",
        ).order_by(WhatsAppDraft.created_at.desc()).limit(20).all()
        drafts = [row for row in drafts if (
            row.expires_at.replace(tzinfo=timezone.utc) if row.expires_at.tzinfo is None
            else row.expires_at
        ) > now]
        if not drafts:
            return "There are no pending drafts. Reply ADD PRODUCT, ADD CUSTOMER, ADD ORDER, or ADD SHIPMENT to begin."
        return "Pending drafts: " + "; ".join(
            f"#{row.id} {row.draft_type}" for row in drafts
        ) + ". Reply USE <id> to continue one."
    use_match = re.fullmatch(r"use\s+(\d+)", lower)
    if use_match:
        draft = WhatsAppDraft.query.filter_by(
            id=int(use_match.group(1)), conversation_id=conversation.id, status="pending",
        ).first()
        if not draft:
            return "That pending draft was not found."
        expires_at = draft.expires_at
        if expires_at.tzinfo is None:
            expires_at = expires_at.replace(tzinfo=timezone.utc)
        if expires_at <= now:
            draft.status = "cancelled"
            if conversation.active_draft_id == draft.id:
                conversation.active_draft_id = None
            return "That draft expired and was cancelled. Start a new draft to continue."
        conversation.active_draft_id = draft.id
        return _draft_prompt(draft)
    if lower == "cancel":
        draft = db.session.get(WhatsAppDraft, conversation.active_draft_id) if conversation.active_draft_id else None
        if not draft or draft.conversation_id != conversation.id or draft.status != "pending":
            return "There is no active pending draft to cancel."
        draft.status = "cancelled"
        conversation.active_draft_id = None
        return f"Draft #{draft.id} cancelled."
    kind = None
    for name in ("product", "customer", "order", "shipment"):
        if re.match(rf"^(?:add|new|create)\s+{name}\b", lower):
            kind = name
            break
    if kind:
        draft = _create_draft(conversation, kind)
        initial = re.sub(r"^(?:add|new|create)\s+" + kind + r"\b[^\n]*", "", content, count=1, flags=re.IGNORECASE).strip()
        if initial:
            payload = dict(draft.payload or {})
            _parse_fields(kind, initial, payload)
            draft.payload = payload
        return f"Started {kind} draft #{draft.id}. {_draft_prompt(draft)}"

    draft = db.session.get(WhatsAppDraft, conversation.active_draft_id) if conversation.active_draft_id else None
    if not draft or draft.conversation_id != conversation.id or draft.status != "pending":
        return "I couldn't tell what to do. Reply HELP for supported actions."
    expires_at = draft.expires_at
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=timezone.utc)
    if expires_at <= datetime.now(timezone.utc):
        draft.status = "cancelled"
        conversation.active_draft_id = None
        return "That draft expired. Start again with ADD PRODUCT, ADD CUSTOMER, ADD ORDER, or ADD SHIPMENT."
    if lower in ("confirm", "yes", "publish", "save"):
        prompt = _draft_prompt(draft)
        if prompt.startswith("Please send "):
            return prompt
        try:
            response = _confirm(draft)
        except (ValueError, IntegrityError) as exc:
            db.session.rollback()
            current_app.logger.info("WhatsApp draft validation failed (draft_id=%s)", draft.id)
            return str(exc) if isinstance(exc, ValueError) else "A related record conflicts with this draft; review it in the dashboard."
        if draft.status != "pending":
            conversation.active_draft_id = None
        return response
    payload = dict(draft.payload or {})
    if not _parse_fields(draft.draft_type, content, payload):
        return "Use `Field: value` lines, or reply CONFIRM/CANCEL. Reply HELP for the field guide."
    draft.payload = payload
    draft.expires_at = datetime.now(timezone.utc) + DRAFT_LIFETIME
    return _draft_prompt(draft)


def _send_queued_message(row):
    token = str(current_app.config.get("WHATSAPP_ACCESS_TOKEN") or "").strip()
    phone_number_id = str(current_app.config.get("WHATSAPP_PHONE_NUMBER_ID") or "").strip()
    api_version = str(current_app.config.get("WHATSAPP_API_VERSION") or "v22.0").strip()
    if not token or not phone_number_id:
        row.processing_status = "failed"
        row.error_message = "WhatsApp Cloud API credentials are not configured."
        return False
    if not re.fullmatch(r"v\d+\.\d+", api_version):
        row.processing_status = "failed"
        row.error_message = "WhatsApp API version has an invalid format."
        return False
    url = f"https://graph.facebook.com/{api_version}/{phone_number_id}/messages"
    try:
        response = requests.post(
            url,
            headers={"Authorization": f"Bearer {token}"},
            json={
                "messaging_product": "whatsapp",
                "recipient_type": "individual",
                "to": row.phone_number.lstrip("+"),
                "type": "text",
                "text": {"preview_url": False, "body": row.message_content},
            },
            timeout=max(1, min(int(current_app.config.get("WHATSAPP_API_TIMEOUT", 15)), 60)),
        )
        response.raise_for_status()
        response_data = response.json()
    except (requests.RequestException, ValueError) as exc:
        row.processing_status = "failed"
        row.error_message = "Meta WhatsApp delivery failed."
        current_app.logger.warning("WhatsApp message delivery failed (message_id=%s): %s", row.id, type(exc).__name__)
        return False
    messages = response_data.get("messages") if isinstance(response_data, dict) else None
    if not messages or not isinstance(messages[0], dict) or not messages[0].get("id"):
        row.processing_status = "failed"
        row.error_message = "Meta WhatsApp returned an unexpected response."
        current_app.logger.warning("WhatsApp message delivery returned an unexpected response (message_id=%s)", row.id)
        return False
    provider_id = messages[0]["id"]
    row.provider_message_id = provider_id
    row.processing_status = "sent"
    row.error_message = None
    return True


def process_queued_messages(limit=50):
    """Run from the database-backed worker command, not from the webhook request."""
    stale_before = datetime.now(timezone.utc) - timedelta(minutes=5)
    WhatsAppMessage.query.filter(
        WhatsAppMessage.direction == "inbound",
        WhatsAppMessage.processing_status == "processing",
        or_(
            WhatsAppMessage.processing_started_at.is_(None),
            WhatsAppMessage.processing_started_at < stale_before,
        ),
    ).update(
        {
            WhatsAppMessage.processing_status: "queued",
            WhatsAppMessage.processing_started_at: None,
        },
        synchronize_session=False,
    )
    WhatsAppMessage.query.filter(
        WhatsAppMessage.direction == "outbound",
        WhatsAppMessage.processing_status == "processing",
        or_(
            WhatsAppMessage.processing_started_at.is_(None),
            WhatsAppMessage.processing_started_at < stale_before,
        ),
    ).update(
        {
            WhatsAppMessage.processing_status: "failed",
            WhatsAppMessage.processing_started_at: None,
            WhatsAppMessage.error_message: (
                "Delivery outcome is unknown after a worker interruption. "
                "Check WhatsApp before manually retrying to avoid duplicate messages."
            ),
        },
        synchronize_session=False,
    )
    db.session.commit()
    incoming = WhatsAppMessage.query.filter_by(
        direction="inbound", processing_status="queued",
    ).order_by(WhatsAppMessage.created_at, WhatsAppMessage.id).with_for_update(
        skip_locked=True,
    ).limit(limit).all()
    claim_time = datetime.now(timezone.utc)
    for message in incoming:
        message.processing_status = "processing"
        message.processing_started_at = claim_time
    db.session.commit()

    processed = 0
    for message in incoming:
        message_id = message.id
        phone = normalize_phone(message.phone_number)
        seller = _verified_seller(phone)
        if seller:
            seller = Seller.query.filter_by(id=seller.id).with_for_update().first()
        store = Store.query.filter_by(seller_id=seller.id).order_by(Store.id).first() if seller else None
        if not seller or not store:
            message.processing_status = "rejected"
            message.error_message = "Sender is not a registered verified seller."
            message.processed_at = datetime.now(timezone.utc)
            message.processing_started_at = None
            db.session.commit()
            processed += 1
            continue
        message.seller_id = seller.id
        message.store_id = store.id
        conversation = WhatsAppConversation.query.filter_by(phone_number=phone).with_for_update().first()
        if not conversation:
            now = datetime.now(timezone.utc)
            conversation = WhatsAppConversation(
                store_id=store.id,
                seller_id=seller.id,
                phone_number=phone,
                expires_at=now + CONVERSATION_LIFETIME,
            )
            db.session.add(conversation)
            db.session.flush()
        if conversation.store_id != store.id or conversation.seller_id != seller.id:
            message.processing_status = "rejected"
            message.error_message = "Conversation ownership changed."
            message.processed_at = datetime.now(timezone.utc)
            message.processing_started_at = None
            db.session.commit()
            processed += 1
            continue
        conversation.last_message_at = datetime.now(timezone.utc)
        conversation.expires_at = conversation.last_message_at + CONVERSATION_LIFETIME
        try:
            reply = _handle_message(conversation, message)
            _new_outbound(store.id, seller, phone, reply)
            message.processing_status = "processed"
            message.error_message = None
        except Exception:
            db.session.rollback()
            current_app.logger.exception("WhatsApp message processing failed (message_id=%s)", message_id)
            message = db.session.get(WhatsAppMessage, message_id)
            if message:
                message.processing_status = "failed"
                message.error_message = "Message processing failed."
                message.processed_at = datetime.now(timezone.utc)
                message.processing_started_at = None
                db.session.commit()
        else:
            message.processed_at = datetime.now(timezone.utc)
            message.processing_started_at = None
            db.session.commit()
        processed += 1

    outbound = WhatsAppMessage.query.filter_by(
        direction="outbound", processing_status="queued",
    ).order_by(WhatsAppMessage.created_at, WhatsAppMessage.id).with_for_update(
        skip_locked=True,
    ).limit(limit).all()
    claim_time = datetime.now(timezone.utc)
    for row in outbound:
        row.processing_status = "processing"
        row.processing_started_at = claim_time
    db.session.commit()
    for row in outbound:
        _send_queued_message(row)
        communication = CustomerCommunication.query.filter_by(
            provider_message_id=f"queued:{row.id}",
        ).first()
        if communication:
            communication.sending_status = "sent" if row.processing_status == "sent" else "failed"
            communication.delivery_status = "unknown" if row.processing_status == "sent" else "failed"
            communication.provider_message_id = row.provider_message_id
            communication.failure_reason = row.error_message
        row.processing_started_at = None
        db.session.commit()
    return processed


def enqueue_webhook_message(message_id, phone, message_type, content=None, media_id=None):
    normalized = normalize_phone(phone)
    if not normalized or not message_id:
        return False
    content = content if isinstance(content, str) else None
    row = WhatsAppMessage(
        provider_message_id=str(message_id)[:255],
        phone_number=normalized,
        direction="inbound",
        message_type=message_type[:20],
        message_content=(content or "")[:4000] or None,
        media_id=str(media_id)[:255] if isinstance(media_id, (str, int)) and media_id else None,
        processing_status="queued",
    )
    try:
        with db.session.begin_nested():
            db.session.add(row)
            db.session.flush()
    except IntegrityError:
        return False
    return True
