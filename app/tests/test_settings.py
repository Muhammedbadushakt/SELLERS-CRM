from werkzeug.security import check_password_hash, generate_password_hash

from flask_jwt_extended import create_access_token

from app import create_app
from app.config import Config
from app.extensions import db
from app.models import Seller, Store, StoreType, User


class SettingsTestConfig(Config):
    TESTING = True
    SQLALCHEMY_DATABASE_URI = "sqlite://"
    RATELIMIT_ENABLED = False


def settings_context():
    app = create_app(SettingsTestConfig)
    with app.app_context():
        db.create_all()
        store_type = StoreType(name="Settings Retail")
        seller = Seller(
            name="Settings Seller",
            number="+919876543210",
            email="settings@example.com",
            phone_verified=True,
        )
        db.session.add_all([store_type, seller])
        db.session.flush()
        store = Store(
            seller_id=seller.id,
            name="Settings Shop",
            type_id=store_type.id,
            address="Old address",
            timezone="Asia/Kolkata",
            owner_name="Owner",
            contact_number="+919876543210",
        )
        user = User(seller_id=seller.id, password=generate_password_hash("oldpass123"))
        db.session.add_all([store, user])
        db.session.commit()
        token = create_access_token(identity=str(seller.id))
        seller_id = seller.id
        store_id = store.id
    client = app.test_client()
    client.environ_base["HTTP_AUTHORIZATION"] = f"Bearer {token}"
    return app, client, seller_id, store_id


def test_settings_routes_require_authentication():
    app = create_app(SettingsTestConfig)
    with app.app_context():
        db.create_all()
    response = app.test_client().get("/settings/")
    assert response.status_code == 401
    with app.app_context():
        db.drop_all()


def test_settings_read_and_update_seller_and_store():
    app, client, _seller_id, _store_id = settings_context()
    response = client.get("/settings/")
    assert response.status_code == 200
    assert response.get_json()["seller"]["email"] == "settings@example.com"
    assert response.get_json()["store"]["timezone"] == "Asia/Kolkata"
    assert response.get_json()["store_types"][0]["name"] == "Settings Retail"

    updated = client.patch("/settings/", json={
        "name": "New Seller Name",
        "store_name": "New Shop",
        "store_type_id": 1,
        "address": "New address",
        "owner_name": "New Owner",
        "contact_number": "9876543211",
        "timezone": "Europe/London",
    })
    assert updated.status_code == 200, updated.get_json()
    assert updated.get_json()["seller"]["name"] == "New Seller Name"
    assert updated.get_json()["store"]["name"] == "New Shop"
    assert updated.get_json()["store"]["contact_number"] == "+919876543211"
    assert updated.get_json()["store"]["timezone"] == "Europe/London"

    with app.app_context():
        db.session.expire_all()
        store = db.session.get(Store, _store_id)
        assert store.address == "New address"


def test_settings_reject_invalid_timezone_without_saving():
    app, client, _seller_id, store_id = settings_context()
    response = client.patch("/settings/", json={"timezone": "Not/A_Real_Zone"})
    assert response.status_code == 400
    assert "timezone" in response.get_json()["errors"]
    with app.app_context():
        assert db.session.get(Store, store_id).timezone == "Asia/Kolkata"


def test_password_change_requires_current_password_and_updates_hash():
    app, client, seller_id, _store_id = settings_context()
    invalid = client.post("/settings/password", json={
        "current_password": "wrongpass123",
        "new_password": "newpass123",
        "confirm_password": "newpass123",
    })
    assert invalid.status_code == 400

    changed = client.post("/settings/password", json={
        "current_password": "oldpass123",
        "new_password": "newpass456",
        "confirm_password": "newpass456",
    })
    assert changed.status_code == 200, changed.get_json()
    with app.app_context():
        seller = db.session.get(Seller, seller_id)
        assert check_password_hash(seller.user.password, "newpass456")
