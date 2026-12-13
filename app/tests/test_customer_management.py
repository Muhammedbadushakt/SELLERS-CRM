import pytest
from openpyxl import load_workbook
from flask_jwt_extended import create_access_token
from io import BytesIO

from app import create_app
from app.config import Config
from app.extensions import db
from app.models import (
    Customer,
    CustomerAddress,
    CustomerNote,
    Order,
    OrderItem,
    Seller,
    Store,
    StoreType,
)


class CustomerTestConfig(Config):
    TESTING = True
    SQLALCHEMY_DATABASE_URI = "sqlite://"
    RATELIMIT_ENABLED = False


@pytest.fixture()
def client():
    app = create_app(CustomerTestConfig)
    with app.app_context():
        db.create_all()
        store_type = StoreType(name="Retail")
        seller = Seller(name="Customer Test", number="+919876543210", email="customer@example.com")
        db.session.add_all([store_type, seller])
        db.session.flush()
        store = Store(seller_id=seller.id, name="Customer Shop", type_id=store_type.id)
        db.session.add(store)
        db.session.commit()
        token = create_access_token(identity=str(seller.id))
    with app.test_client() as test_client:
        test_client.environ_base["HTTP_AUTHORIZATION"] = f"Bearer {token}"
        yield test_client
    with app.app_context():
        db.session.remove()
        db.drop_all()


def _create_customer(client, **extra):
    data = {
        "name": "Asha Rao",
        "phone": "9876543210",
        "email": "asha@example.com",
        **extra,
    }
    response = client.post("/customer/", json=data)
    assert response.status_code == 201, response.get_json()
    return response.get_json()["customer"]


def test_customer_create_duplicate_validation_search_and_summary(client):
    customer = _create_customer(client)
    assert customer["phone"] == "+919876543210"
    assert customer["customer_type"] == "New"
    duplicate = client.post("/customer/", json={
        "name": "Different Name", "phone": "+91 98765 43210",
    })
    assert duplicate.status_code == 409
    assert duplicate.get_json()["existing_customer_id"] == customer["id"]
    assert client.post("/customer/", json={
        "name": "Bad Email", "phone": "9876543211", "email": "invalid",
    }).status_code == 400
    assert client.get("/customer/?search=asha").get_json()["pagination"]["total"] == 1
    assert client.get("/customer/?type=new").get_json()["pagination"]["total"] == 1
    assert client.get("/customer/?type=pending").get_json()["pagination"]["total"] == 0
    assert client.get("/customer/insights").get_json()["insights"]["lifetime_customers"] == 1


def test_customer_addresses_notes_and_order_snapshots(client):
    customer = _create_customer(client)
    address_result = client.post(f"/customer/{customer['id']}/addresses", json={
        "label": "Home",
        "recipient_name": "Asha Rao",
        "phone": "9876543210",
        "address_line": "12 Market Road",
        "locality": "Central",
        "city": "Pune",
        "district": "Pune",
        "state": "Maharashtra",
        "pincode": "411001",
        "is_default": True,
    })
    assert address_result.status_code == 201, address_result.get_json()
    address = address_result.get_json()["address"]
    assert address["is_default"] is True
    assert client.get(f"/customer/{customer['id']}").get_json()["customer"]["city"] == "Pune"

    note = client.post(f"/customer/{customer['id']}/notes", json={"note": "Prefers evening delivery"})
    assert note.status_code == 201
    note_id = note.get_json()["note"]["id"]
    assert client.patch(f"/customer/{customer['id']}/notes/{note_id}", json={
        "note": "Updated private note",
    }).status_code == 200

    app = client.application
    with app.app_context():
        customer_row = db.session.get(Customer, customer["id"])
        store_id = customer_row.store_id
        order = Order(
            store_id=store_id,
            customer_id=customer_row.id,
            order_number="ORD-001",
            status="delivered",
            payment_status="unpaid",
            total_amount=125,
            shipping_address="Old delivery snapshot",
            shipping_city="Mumbai",
        )
        db.session.add(order)
        db.session.commit()
        order_id = order.id
    detail = client.get(f"/customer/{customer['id']}").get_json()["customer"]
    assert detail["order_count"] == 1
    assert detail["pending_amount"] == "125.00"
    assert detail["orders"][0]["shipping"]["address"] == "Old delivery snapshot"
    assert detail["payment_history_available"] is False
    client.patch(f"/customer/{customer['id']}/addresses/{address['id']}", json={
        "label": "Office",
        "recipient_name": "Asha Rao",
        "phone": "9876543210",
        "address_line": "New Road",
        "city": "Pune",
        "state": "Maharashtra",
        "pincode": "411002",
        "is_default": True,
    })
    with app.app_context():
        order = db.session.get(Order, order_id)
        assert order.shipping_address == "Old delivery snapshot"

    profile = client.get(f"/customer/{customer['id']}").get_json()["customer"]
    assert profile["customer_notes"][0]["note"] == "Updated private note"
    assert client.delete(f"/customer/{customer['id']}/notes/{note_id}").status_code == 200
    assert client.delete(f"/customer/{customer['id']}").status_code == 200
    assert client.get(f"/customer/{customer['id']}").status_code == 404
    assert client.get("/customer/insights").get_json()["insights"]["lifetime_customers"] == 0


def test_customer_address_only_requires_address_and_six_digit_pincode(client):
    customer = _create_customer(client)
    response = client.post(f"/customer/{customer['id']}/addresses", json={
        "recipient_name": "Asha Rao",
        "phone": "9876543210",
        "address_line": "12 Market Road",
        "landmark": "Near the library",
        "district": "Pune",
        "pincode": "411001",
    })
    assert response.status_code == 201, response.get_json()
    saved = response.get_json()["address"]
    assert saved["landmark"] == "Near the library"
    assert saved["district"] == "Pune"
    assert saved["city"] == ""
    assert saved["state"] == ""

    invalid = client.post(f"/customer/{customer['id']}/addresses", json={
        "recipient_name": "Asha Rao",
        "phone": "9876543210",
        "address_line": "12 Market Road",
        "pincode": "41101A",
    })
    assert invalid.status_code == 400
    assert "exactly 6 digits" in invalid.get_json()["error"]


def test_customer_pincode_lookup_returns_city_and_state_for_valid_pin(client, monkeypatch):
    calls = []

    class Response:
        def raise_for_status(self):
            return None

        def json(self):
            return [{
                "Status": "Success",
                "PostOffice": [
                    {"District": "Pune", "State": "Maharashtra"},
                    {"District": "Pune", "State": "Maharashtra"},
                ],
            }]

    def fake_get(url, **kwargs):
        calls.append((url, kwargs))
        return Response()

    monkeypatch.setattr("app.services.shipping_providers.requests.get", fake_get)
    response = client.get("/customer/pincode/411001")

    assert response.status_code == 200
    assert response.get_json()["location"] == {
        "city": "Pune",
        "district": "Pune",
        "state": "Maharashtra",
    }
    assert calls[0][0].endswith("/pincode/411001")
    assert calls[0][1]["timeout"] > 0
    assert "User-Agent" in calls[0][1].get("headers", {})


def test_customer_pincode_lookup_rejects_invalid_pin_without_request(client, monkeypatch):
    def unexpected_request(*_args, **_kwargs):
        raise AssertionError("Invalid PIN codes must not be sent to the lookup service")

    monkeypatch.setattr("app.services.shipping_providers.requests.get", unexpected_request)
    response = client.get("/customer/pincode/12345")
    assert response.status_code == 400
    assert "six-digit" in response.get_json()["error"]


def test_customer_exports_are_store_scoped_and_supported(client):
    _create_customer(client, name="=1+1")
    csv_response = client.get("/customer/export?format=csv")
    assert csv_response.status_code == 200
    assert csv_response.mimetype == "text/csv"
    assert b"Customer ID" in csv_response.data
    assert b"'=1+1" in csv_response.data
    filtered_export = client.get("/customer/export?format=csv&search=missing")
    assert b"'=1+1" not in filtered_export.data
    xlsx_response = client.get("/customer/export?format=xlsx")
    assert xlsx_response.status_code == 200
    assert xlsx_response.mimetype == (
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    )
    workbook = load_workbook(BytesIO(xlsx_response.data), read_only=True)
    assert workbook["Customer Summary"]["B2"].value == "'=1+1"


def test_customer_access_requires_auth_and_store_scope(client):
    customer = _create_customer(client)
    client.environ_base.pop("HTTP_AUTHORIZATION", None)
    assert client.get("/customer/").status_code == 401
    app = client.application
    with app.app_context():
        store_type = db.session.query(StoreType).first()
        other_seller = Seller(
            name="Other Customer",
            number="+919876543211",
            email="other-customer@example.com",
        )
        db.session.add(other_seller)
        db.session.flush()
        db.session.add(Store(
            seller_id=other_seller.id,
            name="Other Store",
            type_id=store_type.id,
        ))
        db.session.commit()
        token = create_access_token(identity=str(other_seller.id))
    response = client.get(
        f"/customer/{customer['id']}",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert response.status_code == 404
