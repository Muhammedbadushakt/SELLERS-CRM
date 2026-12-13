from datetime import datetime, timedelta, timezone
from decimal import Decimal

from flask_jwt_extended import create_access_token

from app import create_app
from app.config import Config
from app.extensions import db
from app.models import (
    Customer,
    CustomerCommunication,
    NotificationRead,
    Order,
    Product,
    Seller,
    Store,
    StoreType,
    WhatsAppConversation,
    WhatsAppDraft,
)


class NotificationsTestConfig(Config):
    TESTING = True
    SQLALCHEMY_DATABASE_URI = "sqlite://"
    RATELIMIT_ENABLED = False


def notifications_context():
    app = create_app(NotificationsTestConfig)
    with app.app_context():
        db.create_all()
        store_type = StoreType(name="Notify Retail")
        seller = Seller(
            name="Notify Seller",
            number="+919876543299",
            email="notify@example.com",
            phone_verified=True,
        )
        db.session.add_all([store_type, seller])
        db.session.flush()
        store = Store(
            seller_id=seller.id,
            name="Notify Shop",
            type_id=store_type.id,
            address="1 Notify Road",
            owner_name="Notify Seller",
            contact_number="+919876543299",
        )
        db.session.add(store)
        db.session.flush()

        product = Product(
            store_id=store.id,
            name="Low Stock Shirt",
            sku="LS-001",
            selling_price=Decimal("499.00"),
            stock_quantity=2,
            reserved_quantity=0,
            damaged_quantity=0,
            missing_quantity=0,
            pending_inspection_quantity=0,
            low_stock_alert=5,
            is_active=True,
        )
        customer = Customer(
            store_id=store.id,
            name="Alert Customer",
            phone="+919111122222",
        )
        db.session.add_all([product, customer])
        db.session.flush()

        order = Order(
            store_id=store.id,
            customer_id=customer.id,
            order_number="ORD-NOTIFY-1",
            status="delivery_issue",
            payment_status="paid",
            delivery_method="delivery",
            subtotal=Decimal("499.00"),
            total_amount=Decimal("499.00"),
            currency="INR",
        )
        db.session.add(order)
        db.session.flush()

        communication = CustomerCommunication(
            store_id=store.id,
            order_id=order.id,
            customer_id=customer.id,
            channel="email",
            recipient="customer@example.com",
            message_content="Status update",
            order_stage="delivery_issue",
            sending_status="failed",
            delivery_status="failed",
            failure_reason="SMTP rejected",
            idempotency_key="notify-fail-1",
            initiated_by=seller.id,
        )
        conversation = WhatsAppConversation(
            store_id=store.id,
            seller_id=seller.id,
            phone_number="+919876543299",
            expires_at=datetime.now(timezone.utc) + timedelta(days=7),
        )
        db.session.add_all([communication, conversation])
        db.session.flush()
        draft = WhatsAppDraft(
            conversation_id=conversation.id,
            store_id=store.id,
            seller_id=seller.id,
            draft_type="product",
            payload={"name": "Draft item"},
            status="pending",
            expires_at=datetime.now(timezone.utc) + timedelta(days=7),
        )
        db.session.add(draft)
        db.session.commit()

        token = create_access_token(identity=str(seller.id))
        ids = {
            "seller_id": seller.id,
            "store_id": store.id,
            "product_id": product.id,
            "order_id": order.id,
            "communication_id": communication.id,
            "draft_id": draft.id,
        }
    client = app.test_client()
    client.environ_base["HTTP_AUTHORIZATION"] = f"Bearer {token}"
    return app, client, ids


def test_notifications_require_authentication():
    app = create_app(NotificationsTestConfig)
    with app.app_context():
        db.create_all()
    response = app.test_client().get("/notifications/")
    assert response.status_code == 401
    with app.app_context():
        db.drop_all()


def test_notifications_aggregate_and_mark_read():
    app, client, ids = notifications_context()

    listing = client.get("/notifications/")
    assert listing.status_code == 200, listing.get_json()
    payload = listing.get_json()
    keys = {row["id"] for row in payload["notifications"]}
    assert f"inventory:product:{ids['product_id']}:low_stock" in keys
    assert f"order:attention:{ids['order_id']}" in keys
    assert f"whatsapp:draft:{ids['draft_id']}" in keys
    assert f"communication:failed:{ids['communication_id']}" in keys
    assert payload["summary"]["unread_count"] == 4
    assert payload["summary"]["by_category"]["inventory"] == 1

    summary = client.get("/notifications/summary")
    assert summary.status_code == 200
    assert summary.get_json()["summary"]["unread_count"] == 4

    inventory_key = f"inventory:product:{ids['product_id']}:low_stock"
    marked = client.post("/notifications/mark-read", json={"id": inventory_key})
    assert marked.status_code == 200, marked.get_json()
    assert marked.get_json()["summary"]["unread_count"] == 3

    unread = client.get("/notifications/?unread_only=true")
    assert unread.status_code == 200
    unread_keys = {row["id"] for row in unread.get_json()["notifications"]}
    assert inventory_key not in unread_keys
    assert len(unread_keys) == 3

    all_read = client.post("/notifications/mark-all-read", json={})
    assert all_read.status_code == 200
    assert all_read.get_json()["summary"]["unread_count"] == 0

    with app.app_context():
        assert NotificationRead.query.filter_by(store_id=ids["store_id"]).count() >= 4
        db.drop_all()


def test_mark_all_read_can_scope_by_category():
    app, client, ids = notifications_context()
    response = client.post("/notifications/mark-all-read", json={"category": "whatsapp"})
    assert response.status_code == 200
    assert response.get_json()["marked"] == 1
    assert response.get_json()["summary"]["unread_count"] == 3
    with app.app_context():
        row = NotificationRead.query.filter_by(
            store_id=ids["store_id"],
            notification_key=f"whatsapp:draft:{ids['draft_id']}",
        ).first()
        assert row is not None
        db.drop_all()
