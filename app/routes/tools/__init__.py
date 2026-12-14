"""Order-aware creative and document tools."""
import base64
import hashlib
import re
from datetime import datetime, timezone
from urllib.parse import quote

from flask import Blueprint, current_app, jsonify, request
from flask_jwt_extended import get_jwt_identity, jwt_required
from sqlalchemy.exc import IntegrityError

from app.extensions import db
from app.models import Customer, CustomerCommunication, Order, OrderActivity, Seller, Store
from app.services.order_email import send_order_update_email

tools_bp = Blueprint("tools", __name__, url_prefix="/tools")
MAX_DESIGN_BYTES = 2 * 1024 * 1024
DESIGN_KINDS = {"thank_you_card", "special_card", "poster"}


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


def _text(value, field, limit, required=False):
    if not isinstance(value, str):
        value = ""
    value = value.strip()
    if required and not value:
        raise ValueError(f"{field} is required")
    if len(value) > limit:
        raise ValueError(f"{field} must be at most {limit} characters")
    return value or None


def _communication_json(row):
    return {
        "id": row.id,
        "channel": row.channel,
        "sending_status": row.sending_status,
        "delivery_status": row.delivery_status,
        "failure_reason": row.failure_reason,
        "initiated_at": row.initiated_at.isoformat(),
    }


@tools_bp.route("/", methods=["GET"])
@jwt_required()
def tools_dashboard():
    if not _store():
        return _error("Store not found", 404)
    config = current_app.config
    return jsonify(tools=[
        {"id": "thank_you_card", "label": "Thank-you card", "available": True},
        {"id": "special_card", "label": "Special card / poster", "available": True},
        {"id": "invoice", "label": "Editable invoice", "available": True},
        {
            "id": "shipping_label",
            "label": "Shipping label",
            "available": True,
            "provider_booking_available": False,
            "message": "Open a real carrier label after a shipment is booked.",
        },
        {
            "id": "email_design",
            "label": "Email a design",
            "available": bool(
                config.get("ORDER_MAIL_USERNAME")
                and config.get("ORDER_MAIL_PASSWORD")
                and config.get("ORDER_MAIL_DEFAULT_SENDER")
            ),
        },
        {
            "id": "whatsapp_design",
            "label": "WhatsApp design",
            "available": False,
            "message": "WhatsApp Business integration is not configured.",
            "setup_url": "/whatsapp",
        },
    ])


@tools_bp.route("/orders/<int:order_id>/send-design", methods=["POST"])
@jwt_required()
def send_order_design(order_id):
    store = _store()
    if not store:
        return _error("Store not found", 404)
    order = Order.query.filter_by(id=order_id, store_id=store.id).with_for_update().first()
    if not order:
        return _error("Order not found", 404)
    try:
        data = request.get_json(silent=True)
        if not isinstance(data, dict):
            raise ValueError("A JSON object is required")
        kind = data.get("kind")
        if kind not in DESIGN_KINDS:
            raise ValueError("Unsupported design type")
        channels = data.get("channels")
        if not isinstance(channels, list) or not channels or any(
            channel not in ("email", "whatsapp") for channel in channels
        ):
            raise ValueError("Select Email, WhatsApp, or both")
        channels = list(dict.fromkeys(channels))
        message = _text(data.get("message"), "message", 3000, required=True)
        key = _text(data.get("idempotency_key"), "idempotency_key", 64, required=True)
        if not re.fullmatch(r"[A-Za-z0-9._:-]+", key):
            raise ValueError("idempotency_key contains unsupported characters")

        encoded_image = data.get("image_data")
        if not isinstance(encoded_image, str) or not encoded_image.startswith("data:image/png;base64,"):
            raise ValueError("A PNG design preview is required")
        try:
            image_bytes = base64.b64decode(encoded_image.split(",", 1)[1], validate=True)
        except (ValueError, TypeError):
            raise ValueError("The design image is invalid") from None
        if not image_bytes or len(image_bytes) > MAX_DESIGN_BYTES or not image_bytes.startswith(b"\x89PNG\r\n\x1a\n"):
            raise ValueError("The PNG design must be valid and no larger than 2 MB")

        image_hash = hashlib.sha256(image_bytes).hexdigest()
        request_hash = hashlib.sha256(
            f"{kind}\0{message}\0{image_hash}\0{','.join(channels)}".encode("utf-8")
        ).hexdigest()
        prefix = f"design:{key}:"
        existing = CustomerCommunication.query.filter(
            CustomerCommunication.store_id == store.id,
            CustomerCommunication.idempotency_key.in_(
                [prefix + "email", prefix + "whatsapp"]
            ),
        ).all()
        if existing:
            if any(row.order_id != order.id or row.message_content != message for row in existing):
                return _error("This idempotency key was already used for a different design message", 409)
            if len(existing) != len(channels) or {row.channel for row in existing} != set(channels):
                return _error("This idempotency key was already used with different channels", 409)
            existing_ids = {row.id for row in existing}
            prior_activities = OrderActivity.query.filter_by(order_id=order.id).filter(
                OrderActivity.activity_type.in_(("design_sent", "design_send_failed"))
            ).all()
            prior_hashes = {
                row.details.get("request_hash")
                for row in prior_activities
                if row.details and row.details.get("communication_id") in existing_ids
            }
            if prior_hashes != {request_hash}:
                return _error("This idempotency key was already used for a different design", 409)
            return jsonify(results=[_communication_json(row) for row in existing], replayed=True)

        customer = order.customer
        if customer and customer.order_updates_opt_out:
            return _error("This customer has opted out of order updates", 409)
        recipient = customer.email if customer else order.shipping_email
        seller_id = int(get_jwt_identity())
        results = []
        for channel in channels:
            record = CustomerCommunication(
                store_id=store.id,
                order_id=order.id,
                customer_id=order.customer_id,
                channel=channel,
                recipient=(recipient if channel == "email" else (
                    customer.phone if customer else order.shipping_phone
                )) or "(missing)",
                message_content=message,
                order_stage=order.status,
                sending_status="pending",
                delivery_status="unknown",
                idempotency_key=prefix + channel,
                initiated_by=seller_id,
            )
            db.session.add(record)
            db.session.flush()
            if channel == "whatsapp":
                record.sending_status = "failed"
                record.failure_reason = "WhatsApp Business is not connected. Set up WhatsApp before sending."
            elif not recipient:
                record.sending_status = "failed"
                record.failure_reason = "Customer email address is not available"
            else:
                subject_kind = "thank-you card" if kind == "thank_you_card" else "custom design"
                sent, failure = send_order_update_email(
                    recipient,
                    f"{store.name} {subject_kind} for {order.order_number}",
                    message,
                    store.name,
                    attachment=(
                        image_bytes,
                        f"{kind}-{order.order_number}.png",
                        "image",
                        "png",
                    ),
                )
                record.sending_status = "sent" if sent else "failed"
                record.delivery_status = "unknown" if sent else "failed"
                record.failure_reason = failure
            db.session.add(OrderActivity(
                order_id=order.id,
                activity_type="design_sent" if record.sending_status == "sent" else "design_send_failed",
                description=f"{kind.replace('_', ' ').title()} via {channel}: {record.sending_status}.",
                details={
                    "communication_id": record.id,
                    "channel": channel,
                    "kind": kind,
                    "design_hash": image_hash,
                    "request_hash": request_hash,
                },
                created_by=seller_id,
            ))
            results.append(record)
        db.session.commit()
        return jsonify(
            results=[_communication_json(row) for row in results],
            replayed=False,
        )
    except ValueError as exc:
        db.session.rollback()
        return _error(str(exc))
    except IntegrityError:
        db.session.rollback()
        return _error("This design message conflicts with an existing request", 409)


def _decode_png(encoded_image):
    if not isinstance(encoded_image, str) or not encoded_image.startswith("data:image/png;base64,"):
        raise ValueError("A PNG design preview is required")
    try:
        image_bytes = base64.b64decode(encoded_image.split(",", 1)[1], validate=True)
    except (ValueError, TypeError):
        raise ValueError("The design image is invalid") from None
    if not image_bytes or len(image_bytes) > MAX_DESIGN_BYTES or not image_bytes.startswith(b"\x89PNG\r\n\x1a\n"):
        raise ValueError("The PNG design must be valid and no larger than 2 MB")
    return image_bytes


@tools_bp.route("/customers/<int:customer_id>/send-appreciation", methods=["POST"])
@jwt_required()
def send_customer_appreciation(customer_id):
    """Email or prepare a WhatsApp appreciation card for a standout customer."""
    store = _store()
    if not store:
        return _error("Store not found", 404)
    customer = Customer.query.filter_by(
        id=customer_id, store_id=store.id, is_active=True
    ).first()
    if not customer:
        return _error("Customer not found", 404)
    if customer.order_updates_opt_out:
        return _error("This customer has opted out of order updates", 409)
    try:
        data = request.get_json(silent=True)
        if not isinstance(data, dict):
            raise ValueError("A JSON object is required")
        achievement = _text(data.get("achievement"), "achievement", 40, required=True)
        if achievement not in {
            "highest_purchase",
            "most_orders",
            "recently_added",
        }:
            raise ValueError("Unsupported achievement type")
        design_kind = data.get("kind", "appreciation_card")
        if design_kind not in {"appreciation_card", "poster"}:
            raise ValueError("Unsupported customer design type")
        channels = data.get("channels")
        if not isinstance(channels, list) or not channels or any(
            channel not in ("email", "whatsapp") for channel in channels
        ):
            raise ValueError("Select Email, WhatsApp, or both")
        channels = list(dict.fromkeys(channels))
        message = _text(data.get("message"), "message", 3000, required=True)
        key = _text(data.get("idempotency_key"), "idempotency_key", 64, required=True)
        if not re.fullmatch(r"[A-Za-z0-9._:-]+", key):
            raise ValueError("idempotency_key contains unsupported characters")
        image_bytes = _decode_png(data.get("image_data"))
        image_hash = hashlib.sha256(image_bytes).hexdigest()
        latest_order = (
            Order.query.filter_by(store_id=store.id, customer_id=customer.id)
            .order_by(Order.created_at.desc())
            .first()
        )
        seller_id = int(get_jwt_identity())
        results = []
        whatsapp_url = None
        for channel in channels:
            if channel == "email":
                if not customer.email:
                    results.append({
                        "channel": "email",
                        "sending_status": "failed",
                        "failure_reason": "Customer email address is not available",
                    })
                    continue
                subject_label = "poster" if design_kind == "poster" else "appreciation card"
                subject = f"{store.name} {subject_label} for {customer.name}"
                sent, failure = send_order_update_email(
                    customer.email,
                    subject,
                    message,
                    store.name,
                    attachment=(
                        image_bytes,
                        f"{design_kind}-{customer.id}.png",
                        "image",
                        "png",
                    ),
                )
                status = "sent" if sent else "failed"
                if latest_order:
                    record = CustomerCommunication(
                        store_id=store.id,
                        order_id=latest_order.id,
                        customer_id=customer.id,
                        channel="email",
                        recipient=customer.email,
                        message_content=message,
                        order_stage=latest_order.status,
                        sending_status=status,
                        delivery_status="unknown" if sent else "failed",
                        failure_reason=failure,
                        idempotency_key=f"appreciate:{key}:email",
                        initiated_by=seller_id,
                    )
                    db.session.add(record)
                    db.session.flush()
                    db.session.add(OrderActivity(
                        order_id=latest_order.id,
                        activity_type="design_sent" if sent else "design_send_failed",
                        description=f"Appreciation card via email: {status}.",
                        details={
                            "communication_id": record.id,
                            "channel": "email",
                            "kind": design_kind,
                            "achievement": achievement,
                            "design_hash": image_hash,
                        },
                        created_by=seller_id,
                    ))
                results.append({
                    "channel": "email",
                    "sending_status": status,
                    "failure_reason": failure,
                })
            else:
                phone_digits = re.sub(r"\D+", "", customer.phone or "")
                if phone_digits.startswith("0") and len(phone_digits) == 11:
                    phone_digits = "91" + phone_digits[1:]
                elif len(phone_digits) == 10:
                    phone_digits = "91" + phone_digits
                if len(phone_digits) < 10:
                    results.append({
                        "channel": "whatsapp",
                        "sending_status": "failed",
                        "failure_reason": "Customer phone number is not available",
                    })
                    continue
                whatsapp_url = "https://wa.me/" + phone_digits + "?text=" + quote(message)
                results.append({
                    "channel": "whatsapp",
                    "sending_status": "ready",
                    "failure_reason": None,
                    "share_url": whatsapp_url,
                    "message": (
                        "WhatsApp Business API is not connected. "
                        "Open the prepared chat to send the message, and share the downloaded card image."
                    ),
                })
        db.session.commit()
        return jsonify(
            results=results,
            whatsapp_url=whatsapp_url,
            replayed=False,
        )
    except ValueError as exc:
        db.session.rollback()
        return _error(str(exc))
    except IntegrityError:
        db.session.rollback()
        return _error("This appreciation message conflicts with an existing request", 409)
