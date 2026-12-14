"""Authenticated seller and store settings."""
import re
from datetime import datetime, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from flask import Blueprint, jsonify, request
from flask_jwt_extended import get_jwt_identity, jwt_required
from werkzeug.security import check_password_hash, generate_password_hash

from app.extensions import db, limiter
from app.models import Seller, Store, StoreType, Subscription, User
from app.utils.payment_setup import validate_payment_setup

settings_bp = Blueprint("settings", __name__, url_prefix="/settings")


def _seller_and_store():
    try:
        seller_id = int(get_jwt_identity())
    except (TypeError, ValueError):
        return None, None
    seller = db.session.get(Seller, seller_id)
    if not seller:
        return None, None
    from app.routes.auth import resolve_current_store
    return seller, resolve_current_store(seller.id)


def _settings_payload(seller, store):
    subscription = (
        Subscription.query.filter(
            Subscription.seller_id == seller.id,
            Subscription.status == "active",
            Subscription.end_date > datetime.now(timezone.utc),
        )
        .order_by(Subscription.end_date.desc())
        .first()
    )
    return {
        "seller": {
            "id": seller.id,
            "name": seller.name,
            "email": seller.email,
            "number": seller.number,
            "phone_verified": seller.phone_verified,
        },
        "store": {
            "id": store.id,
            "name": store.name,
            "type_id": store.type_id,
            "type": store.store_type.name if store.store_type else None,
            "address": store.address or "",
            "timezone": store.timezone or "Asia/Kolkata",
            "owner_name": store.owner_name or "",
            "contact_number": store.contact_number or "",
            "payment_account_details": store.payment_account_details or "",
            "payment_qr_image": store.payment_qr_image,
            "payment_request_message": store.payment_request_message or "",
        },
        "store_types": [
            {"id": row.id, "name": row.name}
            for row in StoreType.query.order_by(StoreType.name)
        ],
        "subscription": {
            "plan": subscription.plan.name if subscription and subscription.plan else None,
            "status": subscription.status if subscription else None,
            "end_date": subscription.end_date.isoformat() if subscription and subscription.end_date else None,
        },
    }


@settings_bp.route("/", methods=["GET", "PATCH"])
@jwt_required()
def settings_dashboard():
    seller, store = _seller_and_store()
    if not seller:
        return jsonify(error="Account not found"), 404
    if not store:
        return jsonify(error="Store not found"), 404

    if request.method == "GET":
        return jsonify(**_settings_payload(seller, store))

    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify(error="A JSON settings object is required"), 400

    errors = {}
    seller_name = data.get("name")
    if seller_name is not None:
        if not isinstance(seller_name, str) or not seller_name.strip() or len(seller_name.strip()) > 100:
            errors["name"] = "Name is required and must be at most 100 characters"

    store_name = data.get("store_name")
    if store_name is not None:
        if not isinstance(store_name, str) or not store_name.strip() or len(store_name.strip()) > 150:
            errors["store_name"] = "Store name is required and must be at most 150 characters"

    if "store_type_id" in data:
        try:
            store_type_id = int(data["store_type_id"])
        except (TypeError, ValueError):
            store_type_id = None
        if not store_type_id or not db.session.get(StoreType, store_type_id):
            errors["store_type_id"] = "Select a valid store type"
    else:
        store_type_id = None

    timezone_name = data.get("timezone")
    if timezone_name is not None:
        if not isinstance(timezone_name, str) or not timezone_name.strip():
            errors["timezone"] = "Choose a valid IANA timezone"
        else:
            try:
                ZoneInfo(timezone_name.strip())
            except (ZoneInfoNotFoundError, ValueError):
                errors["timezone"] = "Choose a valid IANA timezone, such as Asia/Kolkata"

    for field, label, max_length in (
        ("address", "Store address", 2000),
        ("owner_name", "Owner name", 100),
    ):
        value = data.get(field)
        if value is not None and (not isinstance(value, str) or len(value.strip()) > max_length):
            errors[field] = f"{label} must be at most {max_length} characters"

    contact_number = data.get("contact_number")
    normalized_contact = None
    if contact_number is not None and str(contact_number).strip():
        cleaned = re.sub(r"[\s\-()]", "", str(contact_number))
        if re.fullmatch(r"[6-9]\d{9}", cleaned):
            normalized_contact = "+91" + cleaned
        elif re.fullmatch(r"\+[1-9]\d{9,14}", cleaned):
            normalized_contact = cleaned
        else:
            errors["contact_number"] = "Enter a valid contact number"

    try:
        payment_setup = validate_payment_setup(data, existing_image=store.payment_qr_image)
    except ValueError as exc:
        errors["payment_account_details"] = str(exc)

    allowed_fields = {
        "name", "store_name", "store_type_id", "timezone",
        "address", "owner_name", "contact_number",
        "payment_account_details", "payment_qr_image", "payment_request_message",
    }
    unknown_fields = set(data) - allowed_fields
    if unknown_fields:
        return jsonify(error="Unsupported settings field(s): " + ", ".join(sorted(unknown_fields))), 400
    if not data:
        return jsonify(error="Provide at least one setting to update"), 400
    if errors:
        return jsonify(errors=errors), 400

    if seller_name is not None:
        seller.name = seller_name.strip()
    if store_name is not None:
        store.name = store_name.strip()
    if store_type_id is not None:
        store.type_id = store_type_id
    if timezone_name is not None:
        store.timezone = timezone_name.strip()
    if "address" in data:
        store.address = data["address"].strip() or None
    if "owner_name" in data:
        store.owner_name = data["owner_name"].strip() or None
    if contact_number is not None:
        store.contact_number = normalized_contact
    for key, value in payment_setup.items():
        if key in data:
            setattr(store, key, value)

    db.session.commit()
    return jsonify(message="Settings updated", **_settings_payload(seller, store))


@settings_bp.route("/stores", methods=["POST"])
@jwt_required()
def create_store():
    """Create an additional store for the authenticated seller."""
    try:
        seller_id = int(get_jwt_identity())
    except (TypeError, ValueError):
        return jsonify(error="Account not found"), 404
    seller = db.session.get(Seller, seller_id)
    if not seller:
        return jsonify(error="Account not found"), 404

    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify(error="A JSON store object is required"), 400

    errors = {}
    name = data.get("name")
    if not isinstance(name, str) or not name.strip() or len(name.strip()) > 150:
        errors["name"] = "Store name is required and must be at most 150 characters"

    try:
        store_type_id = int(data.get("store_type_id"))
    except (TypeError, ValueError):
        store_type_id = None
    if not store_type_id or not db.session.get(StoreType, store_type_id):
        errors["store_type_id"] = "Select a valid store type"

    timezone_name = data.get("timezone") or "Asia/Kolkata"
    if not isinstance(timezone_name, str) or not timezone_name.strip():
        errors["timezone"] = "Choose a valid IANA timezone"
    else:
        try:
            ZoneInfo(timezone_name.strip())
        except (ZoneInfoNotFoundError, ValueError):
            errors["timezone"] = "Choose a valid IANA timezone, such as Asia/Kolkata"

    address = data.get("address")
    if address is not None and (not isinstance(address, str) or len(address.strip()) > 2000):
        errors["address"] = "Store address must be at most 2000 characters"
    owner_name = data.get("owner_name")
    if owner_name is not None and (not isinstance(owner_name, str) or len(owner_name.strip()) > 100):
        errors["owner_name"] = "Owner name must be at most 100 characters"

    contact_number = data.get("contact_number")
    normalized_contact = None
    if contact_number is not None and str(contact_number).strip():
        cleaned = re.sub(r"[\s\-()]", "", str(contact_number))
        if re.fullmatch(r"[6-9]\d{9}", cleaned):
            normalized_contact = "+91" + cleaned
        elif re.fullmatch(r"\+[1-9]\d{9,14}", cleaned):
            normalized_contact = cleaned
        else:
            errors["contact_number"] = "Enter a valid contact number"

    if errors:
        return jsonify(errors=errors), 400

    try:
        payment_setup = validate_payment_setup(data)
    except ValueError as exc:
        return jsonify(error=str(exc)), 400

    store = Store(
        seller_id=seller.id,
        name=name.strip(),
        type_id=store_type_id,
        timezone=timezone_name.strip(),
        address=(address or "").strip() or None,
        owner_name=(owner_name or "").strip() or None,
        contact_number=normalized_contact,
        **payment_setup,
    )
    db.session.add(store)
    db.session.commit()
    return jsonify(
        message="Store created",
        store={
            "id": store.id,
            "name": store.name,
            "type_id": store.type_id,
            "type": store.store_type.name if store.store_type else None,
            "address": store.address or "",
            "timezone": store.timezone or "Asia/Kolkata",
            "owner_name": store.owner_name or "",
            "contact_number": store.contact_number or "",
            "payment_account_details": store.payment_account_details or "",
            "payment_qr_image": store.payment_qr_image,
            "payment_request_message": store.payment_request_message or "",
        },
    ), 201


@settings_bp.route("/password", methods=["POST"])
@jwt_required()
@limiter.limit("5 per hour")
def change_password():
    seller, _store = _seller_and_store()
    if not seller:
        return jsonify(error="Account not found"), 404
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify(error="A JSON password object is required"), 400

    current_password = data.get("current_password")
    new_password = data.get("new_password")
    confirm_password = data.get("confirm_password")
    if not isinstance(current_password, str) or not current_password:
        return jsonify(errors={"current_password": "Enter your current password"}), 400
    if not seller.user or not check_password_hash(seller.user.password, current_password):
        return jsonify(errors={"current_password": "Current password is incorrect"}), 400
    if not isinstance(new_password, str) or len(new_password) < 8:
        return jsonify(errors={"new_password": "Password must be at least 8 characters"}), 400
    if not re.search(r"[A-Za-z]", new_password) or not re.search(r"\d", new_password):
        return jsonify(errors={"new_password": "Password must contain letters and numbers"}), 400
    if new_password != confirm_password:
        return jsonify(errors={"confirm_password": "Passwords do not match"}), 400

    seller.user.password = generate_password_hash(new_password)
    db.session.commit()
    return jsonify(message="Password updated successfully")
