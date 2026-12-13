import io

import pytest
from flask_jwt_extended import create_access_token
from sqlalchemy import select

from app import create_app
from app.config import Config
from app.extensions import db
from app.models import Category, Seller, Store, StoreType


class ProductTestConfig(Config):
    TESTING = True
    DEBUG = True
    FRONTEND_ORIGINS = ["http://localhost:3000"]
    SQLALCHEMY_DATABASE_URI = "sqlite://"
    RATELIMIT_ENABLED = False


@pytest.fixture()
def client():
    app = create_app(ProductTestConfig)
    with app.app_context():
        db.create_all()
        store_type = StoreType(name="Retail")
        seller = Seller(name="Test Seller", number="+919876543210", email="test@example.com")
        db.session.add_all([store_type, seller])
        db.session.flush()
        store = Store(
            seller_id=seller.id,
            name="Test Shop",
            type_id=store_type.id,
            address="1 Test Road",
            owner_name="Test Seller",
            contact_number="+919876543210",
        )
        db.session.add(store)
        db.session.commit()
        token = create_access_token(identity=str(seller.id))
    with app.test_client() as test_client:
        test_client.environ_base["HTTP_AUTHORIZATION"] = f"Bearer {token}"
        yield test_client
    with app.app_context():
        db.session.remove()
        db.drop_all()


def _create_category(client):
    response = client.post("/product/categories", json={"name": "Apparel"})
    assert response.status_code == 201
    return response.get_json()["category"]["id"]


def _create_variant_product(client):
    category_id = _create_category(client)
    response = client.post("/product/", json={
        "name": "Cotton T-shirt",
        "category_id": category_id,
        "selling_price": "20.00",
        "cost_price": "8.00",
        "variations": [
            {"name": "Color / Size", "value": "Black / M", "initial_quantity": 8},
            {"name": "Color / Size", "value": "White / S", "initial_quantity": 3},
        ],
    })
    assert response.status_code == 201, response.get_json()
    return response.get_json()["product"]


def test_product_listing_variations_and_stock_workflow(client):
    product = _create_variant_product(client)

    dashboard = client.get("/product/").get_json()
    assert dashboard["summary"]["total_products"] == 1
    assert dashboard["summary"]["total_variations"] == 2
    assert dashboard["summary"]["physical_stock"] == 11
    assert dashboard["products"][0]["stock"]["available"] == 11

    variation_id = product["variations"][0]["id"]
    damaged = client.post(f"/product/{product['id']}/stock", json={
        "action": "damaged", "quantity": 2, "variation_id": variation_id,
        "reason": "Damaged in storage", "idempotency_key": "damage-1",
    })
    assert damaged.status_code == 200
    assert damaged.get_json()["stock"]["available"] == 6
    assert client.post(f"/product/{product['id']}/stock", json={
        "action": "damaged", "quantity": 2, "variation_id": variation_id,
        "idempotency_key": "damage-1",
    }).status_code == 409

    returned = client.post(f"/product/{product['id']}/stock", json={
        "action": "return_inspection", "quantity": 1, "variation_id": variation_id,
    })
    assert returned.get_json()["stock"]["pending_inspection"] == 1
    inspected = client.post(f"/product/{product['id']}/stock", json={
        "action": "inspect_good", "quantity": 1, "variation_id": variation_id,
    })
    assert inspected.get_json()["stock"]["available"] == 7

    reserved = client.post(f"/product/{product['id']}/stock", json={
        "action": "reserve", "quantity": 3, "variation_id": variation_id,
    })
    assert reserved.get_json()["stock"]["available"] == 4
    sold = client.post(f"/product/{product['id']}/stock", json={
        "action": "sale", "quantity": 2, "variation_id": variation_id,
    })
    assert sold.get_json()["stock"]["physical"] == 7
    assert sold.get_json()["stock"]["reserved"] == 1

    detail = client.get(f"/product/{product['id']}").get_json()["product"]
    assert len(detail["stock_history"]) == 7
    assert detail["stock"]["available"] == 7
    assert detail["stock_history"][-1]["action"] == "initial_stock"


def test_stock_rejects_negative_or_excess_actions(client):
    product = _create_variant_product(client)
    variation_id = product["variations"][0]["id"]
    assert client.post(f"/product/{product['id']}/stock", json={
        "action": "reduce", "quantity": 9, "variation_id": variation_id,
    }).status_code == 400
    assert client.post(f"/product/{product['id']}/stock", json={
        "action": "add", "quantity": -1, "variation_id": variation_id,
    }).status_code == 400
    detail = client.get(f"/product/{product['id']}").get_json()["product"]
    assert detail["stock"]["physical"] == 11
    assert len(detail["stock_history"]) == 2


def test_product_creation_requires_initial_stock_or_variation_stock(client):
    category_id = _create_category(client)
    response = client.post("/product/", json={
        "name": "No Quantity",
        "category_id": category_id,
        "selling_price": 10,
    })
    assert response.status_code == 400


def test_product_suggestions_rank_store_categories_and_configured_types(client, monkeypatch):
    class Vector(list):
        def __matmul__(self, other):
            return sum(left * right for left, right in zip(self, other))

    class FakeModel:
        def encode(self, texts, **_kwargs):
            rows = []
            for value in texts:
                text = value.casefold()
                if any(term in text for term in ("kurti", "clothing", "apparel", "garment")):
                    rows.append(Vector([1.0, 0.0, 0.0]))
                elif any(term in text for term in ("phone", "electronics", "electronic")):
                    rows.append(Vector([0.0, 1.0, 0.0]))
                else:
                    rows.append(Vector([0.0, 0.0, 1.0]))
            return rows

    app = client.application
    with app.app_context():
        app.config["PRODUCT_SUGGESTION_TYPES"] = "Apparel,Electronics"
        db.session.add_all([
            Category(store_id=1, name="Clothing", description="Garments and fashion"),
            Category(store_id=1, name="Electronics", description="Phones and devices"),
        ])
        db.session.commit()
    monkeypatch.setattr(
        "app.services.product_suggestions._sentence_model",
        lambda: FakeModel(),
    )

    response = client.post("/product/suggestions", json={
        "name": "Cotton kurti",
    })
    assert response.status_code == 200, response.get_json()
    suggestions = response.get_json()["suggestions"]
    assert suggestions["categories"][0]["name"] == "Clothing"
    assert suggestions["product_types"][0]["name"] == "Apparel"
    assert suggestions["new_category_names"] == []
    assert suggestions["categories"][0]["similarity"] == 1.0

    with app.app_context():
        Category.query.filter_by(store_id=1, name="Clothing").one().is_active = False
        db.session.commit()
    no_category_match = client.post("/product/suggestions", json={
        "name": "Cotton kurti",
    })
    assert no_category_match.status_code == 200
    assert "Apparel" in no_category_match.get_json()["suggestions"]["new_category_names"]


def test_product_suggestions_reject_categories_outside_seller_store(client):
    response = client.post("/product/suggestions", json={
        "name": "Cotton kurti",
        "category_id": 999999,
    })
    assert response.status_code == 400
    assert "active category" in response.get_json()["error"]


def test_product_suggestions_report_model_unavailable(client, monkeypatch):
    from app.services.product_suggestions import ProductSuggestionUnavailable

    def unavailable():
        raise ProductSuggestionUnavailable("Product suggestion model could not be loaded")

    monkeypatch.setattr("app.services.product_suggestions._sentence_model", unavailable)
    response = client.post("/product/suggestions", json={"name": "Cotton kurti"})
    assert response.status_code == 503
    assert "model could not be loaded" in response.get_json()["error"]


def test_inventory_summary_filters_for_variations_and_stock_quantities(client):
    _create_variant_product(client)
    with_variations = client.get("/product/?has_variations=true").get_json()
    without_variations = client.get("/product/?has_variations=false").get_json()
    in_stock = client.get("/product/?stock_metric=available").get_json()
    assert with_variations["pagination"]["total"] == 1
    assert without_variations["pagination"]["total"] == 0
    assert in_stock["pagination"]["total"] == 1


def test_variation_management_barcode_lookup_and_price_suggestion(client):
    product = _create_variant_product(client)
    created = client.post(f"/product/{product['id']}/variations", json={
        "name": "Material", "value": "Cotton", "initial_quantity": 2,
    })
    assert created.status_code == 201
    variation = created.get_json()["variation"]
    lookup = client.get(f"/product/barcode/{variation['barcode']}")
    assert lookup.status_code == 200
    assert lookup.get_json()["variation"]["id"] == variation["id"]
    assert client.delete(
        f"/product/{product['id']}/variations/{variation['id']}"
    ).status_code == 409

    estimate = client.post("/product/price-suggestion", json={
        "product_cost": 10,
        "packaging_cost": 2,
        "shipping_cost": 3,
        "additional_costs": 1,
        "platform_fee_percent": 10,
        "calculation_method": "desired_margin",
        "desired_margin_percent": 20,
        "compare_prices": [25],
    })
    assert estimate.status_code == 200
    result = estimate.get_json()
    assert result["total_estimated_cost"] == "16.00"
    assert result["suggested_selling_price"] == "22.86"
    assert result["estimated_profit_margin_percent"] == "20.01"
    assert result["comparisons"][0]["selling_price"] == "25.00"


def test_import_preview_commit_is_all_or_nothing_and_export(client):
    category_id = _create_category(client)
    del category_id
    content = (
        "Product Name,Product Category,Selling Price,Initial Quantity,"
        "Variation Name,Variation Value,Variation Quantity,Existing SKU\n"
        "Imported Dress,Apparel,12.50,0,Color,Red,4,VAR-RED\n"
        "Imported Dress,Apparel,12.50,0,Color,Blue,2,VAR-BLUE\n"
    ).encode()
    preview = client.post(
        "/product/import/preview",
        data={"file": (io.BytesIO(content), "products.csv")},
        content_type="multipart/form-data",
    )
    assert preview.status_code == 200
    assert preview.get_json()["products_ready_to_import"] == 1
    assert preview.get_json()["variations_detected"] == 2
    imported = client.post(
        "/product/import/commit",
        data={"file": (io.BytesIO(content), "products.csv")},
        content_type="multipart/form-data",
    )
    assert imported.status_code == 201, imported.get_json()
    assert imported.get_json()["variations_created"] == 2
    assert client.get("/product/").get_json()["summary"]["physical_stock"] == 6

    invalid = (
        "Product Name,Product Category,Selling Price,Initial Quantity\n"
        "Invalid Item,Apparel,-1,4\n"
    ).encode()
    rejected = client.post(
        "/product/import/commit",
        data={"file": (io.BytesIO(invalid), "invalid.csv")},
        content_type="multipart/form-data",
    )
    assert rejected.status_code == 400
    assert client.get("/product/").get_json()["summary"]["total_products"] == 1
    assert client.get("/product/export").mimetype == "text/csv"
    assert client.get("/product/export?format=xlsx").mimetype == (
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    )
    assert client.get("/product/report?format=csv").mimetype == "text/csv"
    assert client.get("/product/report/movements?format=xlsx").mimetype == (
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    )
    assert client.get("/product/import/template?format=xlsx").status_code == 200


def test_product_routes_require_auth_and_enforce_store_scope(client):
    client.environ_base.pop("HTTP_AUTHORIZATION", None)
    assert client.get("/product/").status_code == 401


def test_development_cors_allows_both_localhost_origins(client):
    for origin in ("http://127.0.0.1:3000", "http://localhost:3000"):
        response = client.options(
            "/product/",
            headers={
                "Origin": origin,
                "Access-Control-Request-Method": "GET",
                "Access-Control-Request-Headers": "authorization,x-store-id",
            },
        )
        assert response.status_code == 200
        assert response.headers["Access-Control-Allow-Origin"] == origin
        assert response.headers["Access-Control-Allow-Credentials"] == "true"
        allowed = response.headers["Access-Control-Allow-Headers"].lower()
        assert "authorization" in allowed
        assert "x-store-id" in allowed


def test_product_operations_are_scoped_to_authenticated_store(client):
    product = _create_variant_product(client)
    app = client.application
    with app.app_context():
        store_type = db.session.execute(select(StoreType)).scalar_one()
        seller = Seller(name="Other Seller", number="+919876543211", email="other@example.com")
        db.session.add(seller)
        db.session.flush()
        db.session.add(Store(seller_id=seller.id, name="Other Shop", type_id=store_type.id))
        db.session.commit()
        token = create_access_token(identity=str(seller.id))
    response = client.get(
        f"/product/{product['id']}",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert response.status_code == 404


def test_bulk_update_changes_only_selected_products(client):
    category_id = _create_category(client)
    products = []
    for name in ("Cotton shirt", "Wool scarf"):
        response = client.post("/product/", json={
            "name": name,
            "category_id": category_id,
            "selling_price": "20.00",
            "product_type": "Apparel",
            "low_stock_alert": 5,
            "initial_quantity": 0,
        })
        assert response.status_code == 201
        products.append(response.get_json()["product"])
    new_category_response = client.post("/product/categories", json={"name": "Clearance"})
    assert new_category_response.status_code == 201
    new_category_id = new_category_response.get_json()["category"]["id"]

    updated = client.patch("/product/bulk-update", json={
        "product_ids": [products[0]["id"]],
        "category_id": new_category_id,
        "product_type": "Summer clothing",
        "low_stock_alert": 12,
    })
    assert updated.status_code == 200
    assert updated.get_json()["updated_count"] == 1

    first = client.get(f"/product/{products[0]['id']}").get_json()["product"]
    second = client.get(f"/product/{products[1]['id']}").get_json()["product"]
    assert first["category"]["id"] == new_category_id
    assert first["product_type"] == "Summer clothing"
    assert first["low_stock_alert"] == 12
    assert second["category"]["id"] == category_id
    assert second["product_type"] == "Apparel"
    assert second["low_stock_alert"] == 5


def test_bulk_update_rejects_missing_products_and_invalid_values(client):
    product = _create_variant_product(client)

    missing = client.patch("/product/bulk-update", json={
        "product_ids": [product["id"], 999999],
        "product_type": "Apparel",
    })
    assert missing.status_code == 404
    assert client.get(f"/product/{product['id']}").get_json()["product"]["product_type"] is None

    invalid = client.patch("/product/bulk-update", json={
        "product_ids": [product["id"]],
        "low_stock_alert": -1,
    })
    assert invalid.status_code == 400
    assert client.get(f"/product/{product['id']}").get_json()["product"]["low_stock_alert"] == 5
