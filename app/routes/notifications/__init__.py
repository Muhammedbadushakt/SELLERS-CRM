"""Hybrid store notifications: aggregate live signals + per-seller read markers."""
from datetime import datetime, timezone

from flask import Blueprint, jsonify, request
from flask_jwt_extended import get_jwt_identity, jwt_required
from sqlalchemy.orm import joinedload

from app.extensions import db
from app.models import (
    CustomerCommunication,
    NotificationRead,
    Order,
    Product,
    Seller,
    WhatsAppDraft,
)

notifications_bp = Blueprint("notifications", __name__, url_prefix="/notifications")

CATEGORIES = ("inventory", "order", "whatsapp", "communication")
INVENTORY_CAP = 100
ORDER_CAP = 100
COMMUNICATION_CAP = 100
WHATSAPP_CAP = 100


def _store_for_seller():
    try:
        seller_id = int(get_jwt_identity())
    except (TypeError, ValueError):
        return None, None
    seller = db.session.get(Seller, seller_id)
    if not seller:
        return None, None
    from app.routes.auth import resolve_current_store
    return seller, resolve_current_store(seller.id)


def _aware(value):
    if value is None:
        return datetime.now(timezone.utc)
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value


def _iso(value):
    if value is None:
        return None
    return _aware(value).isoformat()


def _available(item):
    return max(
        0,
        item.stock_quantity - item.reserved_quantity - item.damaged_quantity
        - item.missing_quantity - item.pending_inspection_quantity,
    )


def _stock_status(product):
    items = [v for v in product.variations if v.is_active] if product.variations else [product]
    available = sum(_available(item) for item in items)
    if available == 0:
        return "out_of_stock", "Out of Stock"
    if any(0 < _available(item) < (item.low_stock_alert or 0) for item in items):
        return "low_stock", "Low Stock"
    return "in_stock", "In Stock"


def _collect_notifications(store_id):
    items = []

    products = (
        Product.query.options(joinedload(Product.variations))
        .filter_by(store_id=store_id, is_active=True)
        .order_by(Product.updated_at.desc())
        .limit(500)
        .all()
    )
    inventory_count = 0
    for product in products:
        if inventory_count >= INVENTORY_CAP:
            break
        status_key, status_label = _stock_status(product)
        if status_key not in ("low_stock", "out_of_stock"):
            continue
        severity = "warning" if status_key == "low_stock" else "action_required"
        items.append({
            "id": f"inventory:product:{product.id}:{status_key}",
            "category": "inventory",
            "type": f"inventory.{status_key}",
            "severity": severity,
            "title": f"{product.name} is {status_label.lower()}",
            "body": f"SKU {product.sku} needs inventory attention.",
            "entity_type": "product",
            "entity_id": product.id,
            "href": f"/products?product_id={product.id}",
            "occurred_at": _aware(product.updated_at or product.created_at),
        })
        inventory_count += 1

    orders = (
        Order.query.filter(
            Order.store_id == store_id,
            Order.status.in_(("failed", "delivery_issue")),
        )
        .order_by(Order.updated_at.desc())
        .limit(ORDER_CAP)
        .all()
    )
    for order in orders:
        label = "failed" if order.status == "failed" else "has a delivery issue"
        items.append({
            "id": f"order:attention:{order.id}",
            "category": "order",
            "type": f"order.{order.status}",
            "severity": "action_required",
            "title": f"Order {order.order_number} {label}",
            "body": "Open the order to review status and next steps.",
            "entity_type": "order",
            "entity_id": order.id,
            "href": f"/orders?id={order.id}",
            "occurred_at": _aware(order.updated_at or order.created_at),
        })

    drafts = (
        WhatsAppDraft.query.filter_by(store_id=store_id, status="pending")
        .order_by(WhatsAppDraft.created_at.desc())
        .limit(WHATSAPP_CAP)
        .all()
    )
    for draft in drafts:
        items.append({
            "id": f"whatsapp:draft:{draft.id}",
            "category": "whatsapp",
            "type": "whatsapp.pending_draft",
            "severity": "info",
            "title": f"WhatsApp {draft.draft_type} draft awaiting confirm",
            "body": "Reply CONFIRM on WhatsApp or review drafts in WhatsApp setup.",
            "entity_type": "whatsapp_draft",
            "entity_id": draft.id,
            "href": "/whatsapp",
            "occurred_at": _aware(draft.created_at),
        })

    communications = (
        CustomerCommunication.query.filter_by(store_id=store_id, sending_status="failed")
        .order_by(CustomerCommunication.initiated_at.desc())
        .limit(COMMUNICATION_CAP)
        .all()
    )
    for row in communications:
        items.append({
            "id": f"communication:failed:{row.id}",
            "category": "communication",
            "type": "communication.failed",
            "severity": "warning",
            "title": f"Customer {row.channel} update failed",
            "body": row.failure_reason or f"Could not send update for order stage {row.order_stage}.",
            "entity_type": "order",
            "entity_id": row.order_id,
            "href": f"/orders?id={row.order_id}",
            "occurred_at": _aware(row.initiated_at),
        })

    items.sort(key=lambda row: row["occurred_at"], reverse=True)
    return items


def _read_keys(store_id, seller_id):
    rows = NotificationRead.query.filter_by(store_id=store_id, seller_id=seller_id).all()
    return {row.notification_key for row in rows}


def _serialize(item, read_keys):
    return {
        "id": item["id"],
        "category": item["category"],
        "type": item["type"],
        "severity": item["severity"],
        "title": item["title"],
        "body": item["body"],
        "entity_type": item["entity_type"],
        "entity_id": item["entity_id"],
        "href": item["href"],
        "occurred_at": _iso(item["occurred_at"]),
        "read": item["id"] in read_keys,
    }


def _summary(items, read_keys):
    by_category = {name: 0 for name in CATEGORIES}
    unread = 0
    for item in items:
        if item["id"] in read_keys:
            continue
        unread += 1
        by_category[item["category"]] = by_category.get(item["category"], 0) + 1
    return {"unread_count": unread, "total": len(items), "by_category": by_category}


def _mark_keys(store_id, seller_id, keys):
    existing = {
        row.notification_key: row
        for row in NotificationRead.query.filter(
            NotificationRead.store_id == store_id,
            NotificationRead.seller_id == seller_id,
            NotificationRead.notification_key.in_(keys),
        ).all()
    }
    now = datetime.now(timezone.utc)
    created = 0
    for key in keys:
        if key in existing:
            existing[key].read_at = now
            continue
        db.session.add(NotificationRead(
            store_id=store_id,
            seller_id=seller_id,
            notification_key=key,
            read_at=now,
        ))
        created += 1
    db.session.commit()
    return created


@notifications_bp.route("/", methods=["GET"])
@jwt_required()
def list_notifications():
    seller, store = _store_for_seller()
    if not seller or not store:
        return jsonify(error="Store not found"), 404

    try:
        page = max(1, int(request.args.get("page", 1)))
    except (TypeError, ValueError):
        page = 1
    try:
        per_page = min(100, max(1, int(request.args.get("per_page", 25))))
    except (TypeError, ValueError):
        per_page = 25

    category = (request.args.get("category") or "").strip().lower()
    if category and category not in CATEGORIES:
        return jsonify(error="Invalid category", allowed=list(CATEGORIES)), 400
    unread_only = str(request.args.get("unread_only", "")).lower() in ("1", "true", "yes")

    all_items = _collect_notifications(store.id)
    read_keys = _read_keys(store.id, seller.id)
    items = all_items
    if category:
        items = [item for item in items if item["category"] == category]
    if unread_only:
        items = [item for item in items if item["id"] not in read_keys]

    total = len(items)
    pages = max(1, (total + per_page - 1) // per_page) if total else 1
    if page > pages:
        page = pages
    start = (page - 1) * per_page
    page_items = items[start:start + per_page]

    return jsonify(
        notifications=[_serialize(item, read_keys) for item in page_items],
        pagination={"page": page, "per_page": per_page, "total": total, "pages": pages},
        summary=_summary(all_items, read_keys),
    )


@notifications_bp.route("/summary", methods=["GET"])
@jwt_required()
def notifications_summary():
    seller, store = _store_for_seller()
    if not seller or not store:
        return jsonify(error="Store not found"), 404
    items = _collect_notifications(store.id)
    read_keys = _read_keys(store.id, seller.id)
    return jsonify(summary=_summary(items, read_keys))


@notifications_bp.route("/mark-read", methods=["POST"])
@jwt_required()
def mark_read():
    seller, store = _store_for_seller()
    if not seller or not store:
        return jsonify(error="Store not found"), 404

    data = request.get_json(silent=True) or {}
    keys = data.get("keys")
    if keys is None and data.get("id"):
        keys = [data["id"]]
    if not isinstance(keys, list) or not keys:
        return jsonify(error="Provide keys as a non-empty list, or id"), 400

    cleaned = []
    for key in keys:
        if not isinstance(key, str):
            return jsonify(error="Each notification key must be a string"), 400
        key = key.strip()
        if not key or len(key) > 120:
            return jsonify(error="Invalid notification key"), 400
        cleaned.append(key)

    valid_ids = {item["id"] for item in _collect_notifications(store.id)}
    cleaned = [key for key in cleaned if key in valid_ids]
    created = _mark_keys(store.id, seller.id, cleaned) if cleaned else 0
    items = _collect_notifications(store.id)
    read_keys = _read_keys(store.id, seller.id)
    return jsonify(
        marked=len(cleaned),
        created=created,
        summary=_summary(items, read_keys),
    )


@notifications_bp.route("/mark-all-read", methods=["POST"])
@jwt_required()
def mark_all_read():
    seller, store = _store_for_seller()
    if not seller or not store:
        return jsonify(error="Store not found"), 404

    data = request.get_json(silent=True) or {}
    category = (data.get("category") or "").strip().lower()
    if category and category not in CATEGORIES:
        return jsonify(error="Invalid category", allowed=list(CATEGORIES)), 400

    items = _collect_notifications(store.id)
    if category:
        items = [item for item in items if item["category"] == category]
    keys = [item["id"] for item in items]
    created = _mark_keys(store.id, seller.id, keys) if keys else 0
    read_keys = _read_keys(store.id, seller.id)
    return jsonify(
        marked=len(keys),
        created=created,
        summary=_summary(_collect_notifications(store.id), read_keys),
    )
