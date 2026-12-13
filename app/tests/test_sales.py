from datetime import datetime, timedelta, timezone

import pytest
from flask_jwt_extended import create_access_token

from app import create_app
from app.config import Config
from app.extensions import db
import app.routes.sales as sales_routes
from app.models import (
    Customer,
    Order,
    OrderItem,
    OrderPayment,
    Product,
    Seller,
    Store,
    StoreType,
    Subscription,
    SubscriptionPlan,
)


class SalesTestConfig(Config):
    TESTING = True
    SQLALCHEMY_DATABASE_URI = "sqlite://"
    RATELIMIT_ENABLED = False


@pytest.fixture()
def sales_context():
    app = create_app(SalesTestConfig)
    with app.app_context():
        db.create_all()
        store_type = StoreType(name="Sales Retail")
        seller = Seller(name="Sales Seller", number="+919876543210", email="sales@example.com")
        plan = SubscriptionPlan(name="Pro", price=299, duration_days=30, is_active=True)
        db.session.add_all([store_type, seller, plan])
        db.session.flush()
        store = Store(
            seller_id=seller.id,
            name="Sales Shop",
            type_id=store_type.id,
            owner_name="Sales Seller",
            contact_number="+919876543210",
        )
        db.session.add(store)
        db.session.flush()
        now = datetime.now(timezone.utc)
        db.session.add(Subscription(
            seller_id=seller.id,
            plan_id=plan.id,
            status="active",
            start_date=now - timedelta(days=1),
            end_date=now + timedelta(days=30),
        ))
        customer = Customer(store_id=store.id, name="Test Customer", phone="+919876543211")
        product = Product(
            store_id=store.id,
            name="Test Product",
            sku="SALES-1",
            selling_price=50,
            cost_price=20,
            stock_quantity=10,
            reserved_quantity=0,
            damaged_quantity=0,
            missing_quantity=0,
            pending_inspection_quantity=0,
            is_active=True,
        )
        db.session.add_all([customer, product])
        db.session.flush()
        order = Order(
            store_id=store.id,
            customer_id=customer.id,
            order_number="SALES-ORDER-1",
            status="delivered",
            payment_status="partially_paid",
            payment_method="upi",
            delivery_method="delivery",
            total_amount=100,
            subtotal=100,
            discount_amount=0,
            shipping_charge=0,
            additional_charge=0,
            currency="INR",
            created_at=now,
        )
        db.session.add(order)
        db.session.flush()
        db.session.add_all([
            OrderItem(
                order_id=order.id,
                product_id=product.id,
                product_name=product.name,
                quantity=2,
                unit_price=50,
                line_total=100,
            ),
            OrderPayment(
                order_id=order.id,
                kind="payment",
                amount=50,
                payment_method="upi",
                status="completed",
                recorded_by=seller.id,
                payment_date=now,
            ),
        ])
        db.session.commit()
        ids = {"seller": seller.id, "store": store.id, "order": order.id}
        token = create_access_token(identity=str(seller.id))
    with app.test_client() as client:
        client.environ_base["HTTP_AUTHORIZATION"] = f"Bearer {token}"
        yield app, client, ids
    with app.app_context():
        db.session.remove()
        db.drop_all()


def test_sales_summary_and_expense_crud_are_store_scoped(sales_context):
    _app, client, _ids = sales_context
    summary = client.get("/sales/?period=today")
    assert summary.status_code == 200, summary.get_json()
    values = summary.get_json()["summary"]
    assert values["total_sales"] == "100.00"
    assert values["product_costs"] == "40.00"
    assert values["money_to_collect"] == "50.00"
    assert values["profit_estimate_incomplete"] is False

    created = client.post("/sales/expenses", json={
        "category": "packaging",
        "amount": "10.50",
        "expense_date": datetime.now(timezone.utc).date().isoformat(),
        "note": "Boxes",
    })
    assert created.status_code == 201, created.get_json()
    expense_id = created.get_json()["expense"]["id"]
    updated = client.patch(f"/sales/expenses/{expense_id}", json={
        "category": "other",
        "custom_category": "Market stall",
        "amount": "15.00",
        "expense_date": datetime.now(timezone.utc).date().isoformat(),
    })
    assert updated.status_code == 200
    assert updated.get_json()["expense"]["category_label"] == "Market stall"
    listing = client.get("/sales/expenses?period=today")
    assert listing.get_json()["total_amount"] == "15.00"
    assert client.delete(f"/sales/expenses/{expense_id}").status_code == 200
    assert client.get("/sales/expenses?period=today").get_json()["total_amount"] == "0.00"


def test_price_suggestion_returns_explicit_estimate(sales_context):
    _app, client, _ids = sales_context
    response = client.post("/product/price-suggestion", json={
        "product_cost": 100,
        "packaging_cost": 10,
        "shipping_cost": 5,
        "additional_costs": 0,
        "platform_fee_percent": 0,
        "calculation_method": "desired_margin",
        "desired_margin_percent": 30,
    })
    assert response.status_code == 200, response.get_json()
    assert response.get_json()["suggested_selling_price"] == "164.29"
    assert response.get_json()["is_estimate"] is True


def test_sales_and_expense_routes_require_authentication(sales_context):
    app, _client, _ids = sales_context
    client = app.test_client()
    assert client.get("/sales/").status_code == 401
    assert client.get("/sales/expenses").status_code == 401


def test_developer_feature_unlock_bypasses_plan_gates_for_all_sales_features(sales_context):
    app, client, ids = sales_context
    app.config["UNLOCK_ALL_FEATURES"] = False
    with app.app_context():
        subscription = Subscription.query.filter_by(seller_id=ids["seller"]).one()
        subscription.status = "pending_payment"
        db.session.commit()

    assert client.get("/sales/").status_code == 403
    app.config["UNLOCK_ALL_FEATURES"] = True

    summary = client.get("/sales/")
    assert summary.status_code == 200, summary.get_json()
    assert summary.get_json()["access"]["developer_unlock"] is True
    assert summary.get_json()["access"]["advisor_enabled"] is True
    assert client.get("/sales/expenses").status_code == 200
    assert client.get("/sales/export?format=csv").status_code == 200
    assert client.post("/sales/advisor", json={"period": "today"}).status_code == 200


def test_sales_uses_india_timezone_fallback_when_iana_data_is_unavailable(sales_context, monkeypatch):
    _app, client, _ids = sales_context

    def missing_timezone_data(_name):
        raise sales_routes.ZoneInfoNotFoundError("Asia/Kolkata")

    monkeypatch.setattr(sales_routes, "ZoneInfo", missing_timezone_data)
    response = client.get("/sales/?period=today")

    assert response.status_code == 200, response.get_json()
    assert response.get_json()["period"]["timezone"] == "Asia/Kolkata"
