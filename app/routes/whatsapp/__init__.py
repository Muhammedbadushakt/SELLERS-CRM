"""Meta webhook and authenticated WhatsApp intake status endpoints."""
import hashlib
import hmac
import re
from flask import Blueprint, current_app, jsonify, request
from flask_jwt_extended import get_jwt_identity, jwt_required
from sqlalchemy import desc

from app.extensions import db
from app.models import Seller, Store, WhatsAppDraft, WhatsAppMessage
from app.services.whatsapp import enqueue_webhook_message, normalize_phone

whatsapp_bp = Blueprint("whatsapp", __name__, url_prefix="/whatsapp")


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


def _webhook_configured():
    return all(str(current_app.config.get(key) or "").strip() for key in (
        "WHATSAPP_VERIFY_TOKEN", "WHATSAPP_APP_SECRET",
    ))


@whatsapp_bp.route("/webhook", methods=["GET", "POST"])
def meta_webhook():
    if request.method == "GET":
        if not _webhook_configured():
            return jsonify(error="WhatsApp webhook verification is not configured"), 503
        mode = request.args.get("hub.mode", "")
        token = request.args.get("hub.verify_token", "")
        challenge = request.args.get("hub.challenge", "")
        expected = str(current_app.config.get("WHATSAPP_VERIFY_TOKEN"))
        if mode == "subscribe" and hmac.compare_digest(token, expected) and challenge:
            return challenge, 200, {"Content-Type": "text/plain"}
        return jsonify(error="Webhook verification failed"), 403

    secret = str(current_app.config.get("WHATSAPP_APP_SECRET") or "").strip()
    if not secret:
        return jsonify(error="WhatsApp webhook signature verification is not configured"), 503
    signature = request.headers.get("X-Hub-Signature-256", "")
    if not re.fullmatch(r"sha256=[0-9a-f]{64}", signature):
        return jsonify(error="Invalid webhook signature"), 401
    expected_signature = "sha256=" + hmac.new(
        secret.encode("utf-8"), request.get_data(cache=True), hashlib.sha256,
    ).hexdigest()
    if not hmac.compare_digest(signature, expected_signature):
        return jsonify(error="Invalid webhook signature"), 401
    event = request.get_json(silent=True)
    if not isinstance(event, dict) or event.get("object") != "whatsapp_business_account":
        return jsonify(error="Unsupported WhatsApp webhook payload"), 400

    queued = 0
    try:
        for entry in event.get("entry", []):
            if not isinstance(entry, dict):
                continue
            for change in entry.get("changes", []):
                value = change.get("value", {}) if isinstance(change, dict) else {}
                if not isinstance(value, dict):
                    continue
                for message in value.get("messages", []):
                    if not isinstance(message, dict):
                        continue
                    sender = normalize_phone(message.get("from"))
                    message_id = message.get("id")
                    message_type = message.get("type") or "unknown"
                    if not sender or not message_id:
                        continue
                    content = None
                    media_id = None
                    if message_type == "text":
                        text_data = message.get("text")
                        content = text_data.get("body") if isinstance(text_data, dict) else None
                    elif message_type in ("image", "document", "audio", "video", "sticker"):
                        media_data = message.get(message_type)
                        media_id = media_data.get("id") if isinstance(media_data, dict) else None
                    if enqueue_webhook_message(
                        message_id, sender, str(message_type), content, media_id,
                    ):
                        queued += 1
        db.session.commit()
    except Exception:
        db.session.rollback()
        current_app.logger.exception("WhatsApp webhook could not persist an incoming event")
        return jsonify(error="Webhook event could not be queued"), 500
    return jsonify(status="accepted", queued=queued), 200


@whatsapp_bp.route("/status", methods=["GET"])
@jwt_required()
def whatsapp_status():
    seller, store = _store_for_seller()
    if not seller or not store:
        return jsonify(error="Store not found"), 404
    config = current_app.config
    phone = normalize_phone(seller.number)
    credentials_ready = all(str(config.get(key) or "").strip() for key in (
        "WHATSAPP_ACCESS_TOKEN", "WHATSAPP_PHONE_NUMBER_ID",
        "WHATSAPP_VERIFY_TOKEN", "WHATSAPP_APP_SECRET",
    ))
    pending_count = WhatsAppDraft.query.filter_by(store_id=store.id, status="pending").count()
    return jsonify(
        seller_phone=phone,
        seller_phone_verified=bool(seller.phone_verified),
        connected=bool(seller.phone_verified and phone),
        webhook_url=request.url_root.rstrip("/") + "/whatsapp/webhook",
        cloud_api_configured=credentials_ready,
        worker_required=True,
        ai_extraction="deferred",
        media_processing="unavailable_without_image_storage",
        pending_drafts=pending_count,
        supported_flows=["product", "customer", "order", "shipment_draft"],
        label_generation=False,
    )


@whatsapp_bp.route("/drafts", methods=["GET"])
@jwt_required()
def whatsapp_drafts():
    _seller, store = _store_for_seller()
    if not store:
        return jsonify(error="Store not found"), 404
    rows = WhatsAppDraft.query.filter_by(store_id=store.id).order_by(
        desc(WhatsAppDraft.created_at)
    ).limit(100).all()
    return jsonify(drafts=[{
        "id": row.id,
        "type": row.draft_type,
        "status": row.status,
        "payload": row.payload,
        "product_id": row.product_id,
        "customer_id": row.customer_id,
        "order_id": row.order_id,
        "shipment_id": row.shipment_id,
        "created_at": row.created_at.isoformat(),
        "expires_at": row.expires_at.isoformat(),
    } for row in rows])


@whatsapp_bp.route("/messages/<int:message_id>/retry", methods=["POST"])
@jwt_required()
def retry_whatsapp_message(message_id):
    _seller, store = _store_for_seller()
    if not store:
        return jsonify(error="Store not found"), 404
    message = WhatsAppMessage.query.filter_by(
        id=message_id,
        store_id=store.id,
        direction="outbound",
        processing_status="failed",
    ).first()
    if not message:
        return jsonify(error="Failed outgoing message not found"), 404
    message.processing_status = "queued"
    message.processing_started_at = None
    message.error_message = None
    db.session.commit()
    return jsonify(message_id=message.id, status="queued"), 202
