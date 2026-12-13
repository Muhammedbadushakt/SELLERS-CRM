import hashlib
import hmac
import json
from datetime import datetime, timedelta, timezone

import pytest
from flask_jwt_extended import create_access_token

from app import create_app
from app.config import Config
from app.extensions import db
from app.models import (
    Category,
    Order,
    Product,
    Seller,
    Shipment,
    Store,
    StoreType,
    WhatsAppDraft,
    WhatsAppMessage,
)
from app.services.whatsapp import enqueue_webhook_message, process_queued_messages


class WhatsAppTestConfig(Config):
    TESTING = True
    DEBUG = True
    RATELIMIT_ENABLED = False
    SQLALCHEMY_DATABASE_URI = "sqlite://"
    JWT_SECRET_KEY = "test-jwt-secret-that-is-long-enough-for-hmac"
    WHATSAPP_ACCESS_TOKEN = "test-access-token"
    WHATSAPP_PHONE_NUMBER_ID = "123456789"
    WHATSAPP_BUSINESS_ACCOUNT_ID = "987654321"
    WHATSAPP_VERIFY_TOKEN = "test-verify-token"
    WHATSAPP_APP_SECRET = "test-app-secret"
    WHATSAPP_API_VERSION = "v22.0"


@pytest.fixture()
def app(monkeypatch):
    app = create_app(WhatsAppTestConfig)
    with app.app_context():
        db.create_all()
        store_type = StoreType(name="Retail")
        seller = Seller(
            name="Test Seller",
            number="+919876543210",
            email="seller@example.com",
            phone_verified=True,
        )
        db.session.add_all([store_type, seller])
        db.session.flush()
        store = Store(
            seller_id=seller.id,
            name="Test Shop",
            type_id=store_type.id,
            address="1 Store Road",
            owner_name="Test Seller",
            contact_number="+919876543210",
        )
        db.session.add_all([
            store,
            Category(store=store, name="Apparel"),
        ])
        db.session.commit()
        monkeypatch.setattr(
            "app.services.whatsapp._send_queued_message",
            lambda row: setattr(row, "processing_status", "sent") or True,
        )
    yield app
    with app.app_context():
        db.session.remove()
        db.drop_all()


@pytest.fixture()
def client(app):
    with app.test_client() as test_client:
        yield test_client


def _webhook_body(message_id="wamid.1", body="help"):
    return {
        "object": "whatsapp_business_account",
        "entry": [{
            "changes": [{
                "field": "messages",
                "value": {
                    "messages": [{
                        "from": "919876543210",
                        "id": message_id,
                        "timestamp": "1794480000",
                        "type": "text",
                        "text": {"body": body},
                    }],
                },
            }],
        }],
    }


def _signed_post(client, body):
    raw = json.dumps(body).encode()
    signature = hmac.new(
        b"test-app-secret", raw, hashlib.sha256,
    ).hexdigest()
    return client.post(
        "/whatsapp/webhook",
        data=raw,
        content_type="application/json",
        headers={"X-Hub-Signature-256": "sha256=" + signature},
    )


def _queue_text(sender, content, message_id):
    assert enqueue_webhook_message(message_id, sender, "text", content)


def test_webhook_verification_signature_and_duplicate_protection(client, app):
    verified = client.get(
        "/whatsapp/webhook?hub.mode=subscribe&hub.verify_token=test-verify-token&hub.challenge=abc123"
    )
    assert verified.status_code == 200
    assert verified.get_data(as_text=True) == "abc123"
    assert client.get(
        "/whatsapp/webhook?hub.mode=subscribe&hub.verify_token=wrong&hub.challenge=abc123"
    ).status_code == 403
    assert client.post("/whatsapp/webhook", json=_webhook_body()).status_code == 401

    body = _webhook_body()
    first = _signed_post(client, body)
    duplicate = _signed_post(client, body)
    assert first.status_code == 200
    assert first.get_json()["queued"] == 1
    assert duplicate.status_code == 200
    assert duplicate.get_json()["queued"] == 0
    with app.app_context():
        assert WhatsAppMessage.query.filter_by(direction="inbound").count() == 1


def test_whatsapp_product_customer_order_and_shipment_draft_workflow(app):
    with app.app_context():
        _queue_text("+919876543210", "Add product", "product-start")
        _queue_text(
            "+919876543210",
            "Name: Blue cotton kurti\nCategory: Apparel\nPrice: 599\nStock: 5",
            "product-fields",
        )
        _queue_text("+919876543210", "CONFIRM", "product-confirm")
        assert process_queued_messages() == 3
        product = Product.query.filter_by(store_id=1).one()
        assert product.name == "Blue cotton kurti"
        assert product.stock_quantity == 5
        assert WhatsAppDraft.query.filter_by(draft_type="product", status="created").count() == 1

        _queue_text("+919876543210", "Add customer", "customer-start")
        _queue_text(
            "+919876543210",
            "Name: Buyer\nPhone: +918765432109\nAddress: 24 Market Road\nCity: Kochi\nState: Kerala\nPincode: 682001",
            "customer-fields",
        )
        _queue_text("+919876543210", "CONFIRM", "customer-confirm")
        assert process_queued_messages() == 3

        _queue_text("+919876543210", "Add order", "order-start")
        _queue_text(
            "+919876543210",
            "Customer name: Buyer\nCustomer phone: +918765432109\n"
            f"Item: {product.sku} x 2\nAddress: 24 Market Road\nCity: Kochi\n"
            "State: Kerala\nPincode: 682001",
            "order-fields",
        )
        _queue_text("+919876543210", "CONFIRM", "order-confirm")
        assert process_queued_messages() == 3
        order = Order.query.filter_by(store_id=1).one()
        assert order.status == "confirmed"
        assert order.stock_reserved is True
        assert order.items[0].quantity == 2

        _queue_text("+919876543210", "Add shipment", "shipment-start")
        _queue_text(
            "+919876543210",
            f"Order: {order.order_number}\nProvider: India Post\nWeight: 0.5",
            "shipment-fields",
        )
        _queue_text("+919876543210", "CONFIRM", "shipment-confirm")
        assert process_queued_messages() == 3
        last_reply = WhatsAppMessage.query.filter_by(
            direction="outbound",
        ).order_by(WhatsAppMessage.id.desc()).first().message_content
        assert "Shipment draft" in last_reply, last_reply
        shipment = Shipment.query.filter_by(order_id=order.id).one()
        assert shipment.booking_status == "not_booked"
        assert shipment.tracking_status == "pending"
        assert WhatsAppDraft.query.filter_by(draft_type="shipment", status="created").count() == 1

        shipment.booking_status = "booked"
        db.session.commit()
        _queue_text("+919876543210", "Add shipment", "shipment-duplicate-start")
        _queue_text(
            "+919876543210",
            f"Order: {order.order_number}\nProvider: India Post\nWeight: 0.5",
            "shipment-duplicate-fields",
        )
        _queue_text("+919876543210", "CONFIRM", "shipment-duplicate-confirm")
        assert process_queued_messages() == 3
        assert Shipment.query.filter_by(order_id=order.id).count() == 1
        assert WhatsAppDraft.query.filter_by(
            draft_type="shipment", status="pending",
        ).count() == 1


def test_worker_recovers_stale_inbound_but_does_not_resend_uncertain_outbound(app):
    with app.app_context():
        old_claim = datetime.now(timezone.utc) - timedelta(minutes=10)
        seller = Seller.query.filter_by(email="seller@example.com").one()
        inbound = WhatsAppMessage(
            provider_message_id="stale-inbound",
            phone_number="+919876543210",
            direction="inbound",
            message_type="text",
            message_content="help",
            processing_status="processing",
            processing_started_at=old_claim,
        )
        outbound = WhatsAppMessage(
            store_id=1,
            seller_id=seller.id,
            phone_number="+919876543210",
            direction="outbound",
            message_type="text",
            message_content="previously attempted reply",
            processing_status="processing",
            processing_started_at=old_claim,
        )
        db.session.add_all([inbound, outbound])
        db.session.commit()
        inbound_id, outbound_id = inbound.id, outbound.id

        assert process_queued_messages() == 1
        db.session.expire_all()
        recovered_inbound = db.session.get(WhatsAppMessage, inbound_id)
        uncertain_outbound = db.session.get(WhatsAppMessage, outbound_id)
        assert recovered_inbound.processing_status == "processed"
        assert recovered_inbound.processing_started_at is None
        assert uncertain_outbound.processing_status == "failed"
        assert "outcome is unknown" in uncertain_outbound.error_message
        assert uncertain_outbound.processing_started_at is None


def test_whatsapp_status_is_authenticated_and_store_scoped(client, app):
    with app.app_context():
        seller = Seller.query.filter_by(email="seller@example.com").one()
        token = create_access_token(identity=str(seller.id))
    assert client.get("/whatsapp/status").status_code == 401
    response = client.get(
        "/whatsapp/status",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert response.status_code == 200
    assert response.get_json()["connected"] is True
    assert response.get_json()["label_generation"] is False


def test_unverified_senders_are_rejected_and_incomplete_drafts_are_not_created(app):
    with app.app_context():
        _queue_text("+919876543211", "Add product", "unverified-sender")
        _queue_text("+919876543210", "Add product", "incomplete-start")
        _queue_text("+919876543210", "CONFIRM", "incomplete-confirm")
        assert process_queued_messages() == 3
        rejected = WhatsAppMessage.query.filter_by(
            provider_message_id="unverified-sender",
        ).one()
        assert rejected.processing_status == "rejected"
        assert WhatsAppDraft.query.filter_by(status="created").count() == 0
        reply = WhatsAppMessage.query.filter_by(
            direction="outbound",
        ).order_by(WhatsAppMessage.id.desc()).first()
        assert "product name" in reply.message_content
