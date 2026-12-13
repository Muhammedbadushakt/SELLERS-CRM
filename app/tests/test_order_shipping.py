import base64
from io import BytesIO

import pytest
from flask_jwt_extended import create_access_token
from openpyxl import load_workbook

from app import create_app
from app.config import Config
from app.extensions import db
from app.models import Customer, CustomerAddress, Product, Seller, Store, StoreType


class OrderTestConfig(Config):
    TESTING = True
    SQLALCHEMY_DATABASE_URI = "sqlite://"
    RATELIMIT_ENABLED = False
    ORDER_MAIL_USERNAME = ""
    ORDER_MAIL_PASSWORD = ""
    ORDER_MAIL_DEFAULT_SENDER = ""


@pytest.fixture()
def context():
    app = create_app(OrderTestConfig)
    with app.app_context():
        db.create_all()
        store_type = StoreType(name="Order Retail")
        seller = Seller(name="Order Seller", number="+919876543210", email="orders@example.com")
        db.session.add_all([store_type, seller])
        db.session.flush()
        store = Store(seller_id=seller.id, name="Order Shop", type_id=store_type.id)
        db.session.add(store)
        db.session.flush()
        customer = Customer(
            store_id=store.id,
            name="Riya Customer",
            phone="+919876543211",
            email="riya@example.com",
        )
        product = Product(
            store_id=store.id,
            name="Cotton Shirt",
            sku="SHIRT-1",
            selling_price=250,
            stock_quantity=10,
            reserved_quantity=0,
            damaged_quantity=0,
            missing_quantity=0,
            pending_inspection_quantity=0,
            is_active=True,
        )
        db.session.add_all([customer, product])
        db.session.commit()
        ids = {"seller": seller.id, "store": store.id, "customer": customer.id, "product": product.id}
        token = create_access_token(identity=str(seller.id))
    with app.test_client() as client:
        client.environ_base["HTTP_AUTHORIZATION"] = f"Bearer {token}"
        yield app, client, ids
    with app.app_context():
        db.session.remove()
        db.drop_all()


def _order_payload(ids, **overrides):
    result = {
        "customer_id": ids["customer"],
        "delivery_method": "delivery",
        "delivery_address": {
            "recipient_name": "Riya Customer",
            "phone": "9876543211",
            "address_line": "1 Sample Road",
            "city": "Pune",
            "state": "Maharashtra",
            "pincode": "411001",
            "country": "India",
        },
        "items": [{"product_id": ids["product"], "quantity": 2}],
        "payment_method": "cod",
    }
    result.update(overrides)
    return result


def test_order_create_reserve_ship_payment_and_snapshot(context):
    app, client, ids = context
    response = client.post("/order/", json=_order_payload(ids))
    assert response.status_code == 201, response.get_json()
    order = response.get_json()["order"]
    assert order["status"] == "confirmed"
    assert order["payment_status"] == "cod_not_collected"
    assert order["amount_due"] == "500.00"
    assert order["items"][0]["product_name"] == "Cotton Shirt"
    with app.app_context():
        product = db.session.get(Product, ids["product"])
        assert product.stock_quantity == 10
        assert product.reserved_quantity == 2
        product.name = "Renamed catalogue product"
        db.session.commit()
    detail = client.get(f"/order/{order['id']}").get_json()["order"]
    assert detail["items"][0]["product_name"] == "Cotton Shirt"
    for next_status in ("processing", "ready_to_pack", "packed", "shipped"):
        response = client.post(f"/order/{order['id']}/status", json={"status": next_status})
        assert response.status_code == 200, response.get_json()
    with app.app_context():
        product = db.session.get(Product, ids["product"])
        assert product.stock_quantity == 8
        assert product.reserved_quantity == 0
    assert client.post(f"/order/{order['id']}/status", json={"status": "delivery_issue"}).status_code == 200
    assert client.post(f"/order/{order['id']}/status", json={"status": "shipped"}).status_code == 200
    assert client.post(f"/order/{order['id']}/status", json={"status": "out_for_delivery"}).status_code == 200
    assert client.post(f"/order/{order['id']}/status", json={"status": "delivered"}).status_code == 200
    with app.app_context():
        assert db.session.get(Product, ids["product"]).stock_quantity == 8
    paid = client.post(f"/order/{order['id']}/payments", json={
        "amount": "125.00", "payment_method": "upi", "transaction_reference": "UPI-123",
    })
    assert paid.status_code == 201
    assert paid.get_json()["order"]["payment_status"] == "partially_paid"
    assert paid.get_json()["order"]["amount_due"] == "375.00"


def test_delivery_requires_only_address_and_six_digit_pincode(context):
    app, client, ids = context
    payload = _order_payload(ids)
    payload["delivery_address"] = {
        "address_line": "12 Sample Road",
        "landmark": "Opposite the library",
        "district": "Pune",
        "pincode": "411001",
        "save_address": True,
    }
    response = client.post("/order/", json=payload)
    assert response.status_code == 201, response.get_json()
    order = response.get_json()["order"]
    assert order["shipping"]["address"] == "12 Sample Road, Opposite the library, Pune"
    assert order["shipping"]["city"] is None
    assert order["shipping"]["state"] is None
    with app.app_context():
        assert CustomerAddress.query.filter_by(customer_id=ids["customer"]).count() == 0


def test_delivery_rejects_non_six_digit_pincode(context):
    _app, client, ids = context
    payload = _order_payload(ids)
    payload["delivery_address"]["pincode"] = "41101A"
    response = client.post("/order/", json=payload)
    assert response.status_code == 400
    assert "exactly 6 digits" in response.get_json()["error"]


def test_landmark_and_district_are_preserved_for_saved_delivery_address(context):
    app, client, ids = context
    payload = _order_payload(ids)
    payload["delivery_address"].update({
        "landmark": "Opposite the library",
        "district": "Pune District",
        "save_address": True,
    })
    response = client.post("/order/", json=payload)
    assert response.status_code == 201, response.get_json()
    assert response.get_json()["order"]["shipping"]["address"] == "1 Sample Road, Opposite the library, Pune District"
    with app.app_context():
        saved = CustomerAddress.query.filter_by(customer_id=ids["customer"]).one()
        assert saved.locality == "Opposite the library"
        assert saved.district == "Pune District"


def test_return_inspection_updates_stock_and_is_idempotent(context):
    app, client, ids = context
    order = client.post("/order/", json=_order_payload(ids)).get_json()["order"]
    for next_status in ("processing", "ready_to_pack", "packed", "shipped", "delivered"):
        response = client.post(f"/order/{order['id']}/status", json={"status": next_status})
        assert response.status_code == 200, response.get_json()

    return_payload = {
        "idempotency_key": "return-1",
        "items": [{
            "order_item_id": order["items"][0]["id"],
            "quantity": 1,
            "disposition": "damaged",
        }],
    }
    response = client.post(f"/order/{order['id']}/returns", json=return_payload)
    assert response.status_code == 201, response.get_json()
    returned_order = response.get_json()["order"]
    assert returned_order["status"] == "delivered"
    assert returned_order["items"][0]["returnable_quantity"] == 1
    replay = client.post(f"/order/{order['id']}/returns", json=return_payload)
    assert replay.status_code == 200
    assert replay.get_json()["replayed"] is True
    assert replay.get_json()["order"]["items"][0]["returned_quantity"] == 1
    conflict = client.post(f"/order/{order['id']}/returns", json={
        **return_payload,
        "items": [{**return_payload["items"][0], "quantity": 2}],
    })
    assert conflict.status_code == 409

    final_return = client.post(f"/order/{order['id']}/returns", json={
        "idempotency_key": "return-2",
        "items": [{
            "order_item_id": order["items"][0]["id"],
            "quantity": 1,
            "disposition": "resellable",
        }],
    })
    assert final_return.status_code == 201
    assert final_return.get_json()["order"]["status"] == "returned"
    with app.app_context():
        product = db.session.get(Product, ids["product"])
        assert product.stock_quantity == 10
        assert product.damaged_quantity == 1
        assert product.reserved_quantity == 0


def test_order_draft_invalid_stock_duplicate_and_store_isolation(context):
    app, client, ids = context
    draft = client.post("/order/", json=_order_payload(ids, save_as_draft=True))
    assert draft.status_code == 201
    assert draft.get_json()["order"]["status"] == "draft"
    assert draft.get_json()["order"]["stock_reserved"] is False
    assert client.post(f"/order/{draft.get_json()['order']['id']}/status", json={
        "status": "confirmed",
    }).status_code == 200
    assert client.post("/order/", json=_order_payload(ids, items=[
        {"product_id": ids["product"], "quantity": 6},
        {"product_id": ids["product"], "quantity": 1},
    ])).status_code == 400
    assert client.post("/order/", json=_order_payload(ids, items=[
        {"product_id": ids["product"], "quantity": 99},
    ])).status_code == 400

    with app.app_context():
        other = Seller(name="Other", number="+919876543212", email="other@example.com")
        db.session.add(other)
        db.session.flush()
        kind = db.session.get(StoreType, 1)
        other_store = Store(seller_id=other.id, name="Other Shop", type_id=kind.id)
        db.session.add(other_store)
        db.session.commit()
        other_token = create_access_token(identity=str(other.id))
    response = client.get(
        f"/order/{draft.get_json()['order']['id']}",
        headers={"Authorization": f"Bearer {other_token}"},
    )
    assert response.status_code == 404


def test_order_customer_update_idempotency_and_export(context):
    _, client, ids = context
    response = client.post("/order/", json=_order_payload(ids))
    order = response.get_json()["order"]
    assert client.post(f"/order/{order['id']}/status", json={"status": "processing"}).status_code == 200
    preview = client.get(f"/order/{order['id']}/message-preview?stage=shipped")
    assert preview.status_code == 200
    assert preview.get_json()["channels"]["whatsapp_setup_required"] is True
    message = preview.get_json()["message"]
    payload = {
        "channels": ["email", "whatsapp"],
        "message": message,
        "idempotency_key": "test-notification-1",
    }
    first = client.post(f"/order/{order['id']}/communications", json=payload)
    assert first.status_code == 200
    results = first.get_json()["results"]
    assert [row["channel"] for row in results] == ["email", "whatsapp"]
    assert all(row["sending_status"] == "failed" for row in results)
    second = client.post(f"/order/{order['id']}/communications", json=payload)
    assert second.status_code == 200
    assert [row["id"] for row in second.get_json()["results"]] == [row["id"] for row in results]

    csv_export = client.get("/order/export?format=csv")
    assert csv_export.status_code == 200
    assert b"Order ID" in csv_export.data
    xlsx_export = client.get("/order/export?format=xlsx")
    assert xlsx_export.status_code == 200
    workbook = load_workbook(BytesIO(xlsx_export.data), read_only=True)
    assert "Order Summary" in workbook.sheetnames
    assert "Order Items" in workbook.sheetnames
    filtered_export = client.get(
        f"/order/export?format=xlsx&status=processed&search=SHIRT-1"
        f"&payment_status=cod_not_collected&ids={order['id']}"
    )
    assert filtered_export.status_code == 200, filtered_export.get_json()


def test_bulk_customer_update_sends_for_each_selected_order(context):
    _, client, ids = context
    first = client.post("/order/", json=_order_payload(ids)).get_json()["order"]
    second = client.post("/order/", json=_order_payload(ids, items=[{"product_id": ids["product"], "quantity": 1}])).get_json()["order"]
    bulk = client.post("/order/communications/bulk", json={
        "order_ids": [first["id"], second["id"]],
        "channels": ["email", "whatsapp"],
        "personalise": True,
        "message": "",
        "idempotency_key": "bulk-notification-1",
    })
    assert bulk.status_code == 200, bulk.get_json()
    payload = bulk.get_json()
    assert payload["summary"]["orders"] == 2
    assert len(payload["results"]) == 2
    assert {row["order_id"] for row in payload["results"]} == {first["id"], second["id"]}
    assert all(len(row["results"]) == 2 for row in payload["results"])


def test_shipping_draft_never_claims_fake_provider_success(context):
    _, client, ids = context
    order = client.post("/order/", json=_order_payload(ids)).get_json()["order"]
    draft = client.post(f"/shipping/orders/{order['id']}/shipments", json={
        "provider": "dtdc",
        "parcels": [{"weight": "0.5", "weight_unit": "kg"}],
    })
    assert draft.status_code == 201, draft.get_json()
    shipment = draft.get_json()["shipment"]
    assert shipment["booking_status"] == "not_booked"
    booking = client.post(f"/shipping/{shipment['id']}/book", json={})
    assert booking.status_code == 503
    assert client.get(f"/shipping/{shipment['id']}").get_json()["shipment"]["booking_status"] == "not_booked"
    manual = client.post(f"/shipping/{shipment['id']}/manual-confirmation", json={
        "tracking_number": "DTDC-AWB-123",
        "tracking_url": "https://www.dtdc.com/track-your-shipment/",
    })
    assert manual.status_code == 200
    assert manual.get_json()["shipment"]["booking_status"] == "manual_confirmed"
    assert "not booked through this application" in manual.get_json()["message"]
    update = client.post(f"/shipping/{shipment['id']}/tracking", json={
        "status": "in_transit", "description": "Seller verified carrier status",
        "location": "Pune",
    })
    assert update.status_code == 200
    assert update.get_json()["shipment"]["tracking_events"][-1]["source"] == "seller_manual"


def test_indiapost_documented_endpoints_booking_pickup_and_status_file(context, monkeypatch):
    app, client, ids = context
    app.config.update(
        INDIAPOST_CUSTOMER_ID="1234567890",
        INDIAPOST_BOOKING_OFFICE_ID="1234567890123",
        INDIAPOST_CONTRACT_NUMBER="1234567890",
        INDIAPOST_SERVICE_CODE="BP",
        INDIAPOST_PICKUP_USERNAME="pickup-user",
        INDIAPOST_PICKUP_PASSWORD="pickup-password",
    )
    order = client.post("/order/", json=_order_payload(ids)).get_json()["order"]
    article_number = "AB123456789IN"
    draft = client.post(f"/shipping/orders/{order['id']}/shipments", json={
        "provider": "indiapost",
        "shipment_reference": article_number,
        "parcels": [{"weight": "0.5", "weight_unit": "kg"}],
    })
    assert draft.status_code == 201, draft.get_json()
    shipment_id = draft.get_json()["shipment"]["id"]
    sent = []

    class Response:
        status_code = 202
        content = b"<response>accepted</response>"

        def raise_for_status(self):
            return None

        def json(self):
            return self.body

    def fake_post(url, **kwargs):
        sent.append((url, kwargs))
        response = Response()
        if kwargs.get("json", {}).get("query", "").startswith("query Login"):
            response.body = {"data": {"login": {
                "access_token": "test-token", "user_id": "42", "token_type": "Bearer",
            }}}
        elif "query" in kwargs.get("json", {}):
            response.body = {"data": {"insert_Pickup": {"returning": [{"ArticleID": article_number}]}}}
        else:
            response.body = {}
        return response

    monkeypatch.setattr("app.services.shipping_providers.requests.post", fake_post)
    booking = client.post(f"/shipping/{shipment_id}/book", json={})
    assert booking.status_code == 202, booking.get_json()
    assert booking.get_json()["booking_confirmed"] is False
    assert booking.get_json()["shipment"]["booking_status"] == "booking_requested"
    manifest_call = sent[0][1]
    assert sent[0][0] == app.config["INDIAPOST_BOOKING_URL"]
    assert manifest_call["headers"]["Content-Type"].startswith("application/xml")
    assert article_number.encode() in manifest_call["data"]
    assert b"<ShipmentMethodOfPayment>COD</ShipmentMethodOfPayment>" in manifest_call["data"]
    assert b"<weightValue unitOfMeasure=\"KG\">0.500</weightValue>" in manifest_call["data"]
    duplicate_manifest = client.post(f"/shipping/{shipment_id}/book", json={})
    assert duplicate_manifest.status_code == 409
    assert len(sent) == 1

    pickup_order = client.post("/order/", json=_order_payload(ids)).get_json()["order"]
    pickup_draft = client.post(f"/shipping/orders/{pickup_order['id']}/shipments", json={
        "provider": "indiapost",
        "shipment_reference": article_number,
        "parcels": [{"weight": "0.5", "weight_unit": "kg"}],
    })
    assert pickup_draft.status_code == 201, pickup_draft.get_json()
    pickup_id = pickup_draft.get_json()["shipment"]["id"]
    pickup = client.post(f"/shipping/{pickup_id}/pickup", json={})
    assert pickup.status_code == 202, pickup.get_json()
    assert pickup.get_json()["pickup_confirmed"] is False
    assert sent[-1][1]["headers"]["Authorization"] == "Bearer test-token"
    assert article_number in sent[-1][1]["json"]["query"]
    assert pickup.get_json()["shipment"]["booking_status"] == "pickup_requested"
    duplicate_pickup = client.post(f"/shipping/{pickup_id}/pickup", json={})
    assert duplicate_pickup.status_code == 409
    assert len(sent) == 3

    class XmlResponse(Response):
        content = (
            b"<LatestEventDetails><ArticleDetails>"
            b"<ArticleNumber>AB123456789IN</ArticleNumber>"
            b"<EventCode>ITEM_DISPATCH</EventCode>"
            b"<EventDescription>Dispatched from office</EventDescription>"
            b"<EventOfficeName>Sample Office</EventOfficeName>"
            b"<EventDate>12112026</EventDate><EventTime>101112</EventTime>"
            b"</ArticleDetails></LatestEventDetails>"
        )

    requested = []

    def fake_get(url, **kwargs):
        requested.append((url, kwargs))
        return XmlResponse()

    monkeypatch.setattr("app.services.shipping_providers.requests.get", fake_get)
    refreshed = client.post(f"/shipping/{shipment_id}/refresh-tracking", json={})
    assert refreshed.status_code == 200, refreshed.get_json()
    assert refreshed.get_json()["shipment"]["booking_status"] == "booked"
    assert refreshed.get_json()["shipment"]["tracking_status"] == "in_transit"
    assert refreshed.get_json()["shipment"]["tracking_events"][-1]["source"] == "indiapost"
    assert requested[0][1]["params"]["Cust_Id"] == "1234567890"
    assert requested[0][1]["params"]["Event_Code"] == "LE"


def test_indiapost_pincode_and_tariff_routes_use_documented_payloads(context, monkeypatch):
    app, client, _ids = context
    calls = []

    class Response:
        def raise_for_status(self):
            return None

        def json(self):
            return [{"Validation Status": "Valid Input", "Base Tariff": "300", "Service Tax": "54"}]

    def fake_post(url, **kwargs):
        calls.append((url, kwargs))
        return Response()

    monkeypatch.setattr("app.services.shipping_providers.requests.post", fake_post)
    pincode = client.post("/shipping/indiapost/pincode", json={"pincode": "532001"})
    assert pincode.status_code == 200
    assert calls[-1][1]["json"] == {"Input_Pincode": "532001"}

    app.config["INDIAPOST_SOURCE_PINCODE"] = "532001"
    tariff = client.post("/shipping/indiapost/tariff", json={
        "service": "SP",
        "destinationpin": "500001",
        "weight": "30",
        "length": "30",
        "breadth": "30",
        "height": "30",
    })
    assert tariff.status_code == 200, tariff.get_json()
    assert calls[-1][1]["json"] == {
        "service": "SP",
        "sourcepin": "532001",
        "destinationpin": "500001",
        "weight": "30",
        "length": "30",
        "breadth": "30",
        "height": "30",
    }


def test_order_design_email_attachment_and_idempotency(context, monkeypatch):
    _, client, ids = context
    order = client.post("/order/", json=_order_payload(ids)).get_json()["order"]
    sent = []

    def fake_send(recipient, subject, body, store_name, attachment=None):
        sent.append((recipient, subject, body, store_name, attachment))
        return True, None

    monkeypatch.setattr("app.routes.tools.send_order_update_email", fake_send)
    image = b"\x89PNG\r\n\x1a\nimage"
    payload = {
        "kind": "thank_you_card",
        "channels": ["email"],
        "message": "Thank you for your order.",
        "image_data": "data:image/png;base64," + base64.b64encode(image).decode("ascii"),
        "idempotency_key": "design-order-1",
    }
    response = client.post(f"/tools/orders/{order['id']}/send-design", json=payload)
    assert response.status_code == 200, response.get_json()
    assert response.get_json()["results"][0]["sending_status"] == "sent"
    assert sent[0][0] == "riya@example.com"
    assert sent[0][4][0] == image

    replay = client.post(f"/tools/orders/{order['id']}/send-design", json=payload)
    assert replay.status_code == 200
    assert replay.get_json()["replayed"] is True
    assert len(sent) == 1

    changed = dict(payload)
    changed["image_data"] = "data:image/png;base64," + base64.b64encode(image + b"2").decode("ascii")
    conflict = client.post(f"/tools/orders/{order['id']}/send-design", json=changed)
    assert conflict.status_code == 409


def test_order_tools_capabilities_require_authentication(context):
    app, client, _ = context
    response = client.get("/tools/")
    assert response.status_code == 200
    tools = {tool["id"]: tool for tool in response.get_json()["tools"]}
    assert tools["email_design"]["available"] is False
    assert tools["whatsapp_design"]["available"] is False

    unauthenticated = app.test_client().get("/tools/")
    assert unauthenticated.status_code == 401
