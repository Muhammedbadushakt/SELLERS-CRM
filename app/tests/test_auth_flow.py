"""End-to-end auth flow against an in-memory SQLite DB.

Run:  pip install pytest && pytest -q
"""
import re

import pytest

from app import create_app
from app.config import Config
from app.extensions import db
from app.models import ResetOtp, Seller
from app.seed import seed_all


class TestConfig(Config):
    TESTING = True
    DEBUG = True
    SQLALCHEMY_DATABASE_URI = "sqlite://"
    RATELIMIT_ENABLED = False
    TURNSTILE_SECRET_KEY = "test"


@pytest.fixture()
def sent(monkeypatch):
    """Capture OTPs instead of sending SMS / email, and skip the Cloudflare call."""
    box = {"sms": [], "email": []}
    monkeypatch.setattr("app.routes.auth.verify_captcha", lambda token: bool(token))
    monkeypatch.setattr("app.routes.auth.send_sms_otp", lambda p, o: box["sms"].append((p, o)) or True)
    monkeypatch.setattr("app.routes.auth.send_email_otp", lambda e, o: box["email"].append((e, o)) or True)
    return box


@pytest.fixture()
def client(sent):
    app = create_app(TestConfig)
    with app.app_context():
        db.create_all()
        seed_all()
    return app.test_client()


SIGNUP = {
    "name": "Asha Rao", "email": "Asha@Example.com", "number": "98765 43210",
    "password": "secret123", "store_name": "Asha Mart", "store_type_id": 1,
    "captcha_token": "ok",
}


def register(client, **over):
    return client.post("/auth/register", json={**SIGNUP, **over})


def test_store_types_and_plans(client):
    r = client.get("/auth/register")
    assert r.status_code == 200 and len(r.get_json()["store_types"]) >= 1
    r = client.get("/subscription/plans")
    assert r.status_code == 200 and len(r.get_json()["plans"]) >= 1


def test_register_validation_and_captcha(client):
    assert register(client, captcha_token=None).status_code == 400
    r = register(client, email="nope", password="short", store_type_id=999)
    assert r.status_code == 400
    assert {"email", "password", "store_type_id"} <= set(r.get_json()["errors"])


def test_full_flow(client, sent):
    r = register(client)
    assert r.status_code == 201 and r.get_json()["number"] == "+919876543210"
    assert register(client).status_code == 409  # duplicate

    # login before phone verification -> 403 + fresh OTP
    r = client.post("/auth/login", json={"identifier": "asha@example.com", "password": "secret123"})
    assert r.status_code == 403 and r.get_json()["needs_phone_verification"]

    # wrong OTP, then right OTP
    assert client.post("/auth/verify-phone", json={"number": "9876543210", "otp": "000000"}).status_code == 400
    otp = sent["sms"][-1][1]
    r = client.post("/auth/verify-phone", json={"number": "9876543210", "otp": otp})
    assert r.status_code == 200
    token = r.get_json()["access_token"]
    assert "refresh_token=" in r.headers["Set-Cookie"] and "HttpOnly" in r.headers["Set-Cookie"]

    # OTP is single use
    assert client.post("/auth/verify-phone", json={"number": "9876543210", "otp": otp}).status_code == 400

    # login by phone and by email, wrong password
    assert client.post("/auth/login", json={"identifier": "9876543210", "password": "secret123"}).status_code == 200
    assert client.post("/auth/login", json={"identifier": "asha@example.com", "password": "secret123"}).status_code == 200
    assert client.post("/auth/login", json={"identifier": "asha@example.com", "password": "wrong"}).status_code == 401

    # refresh uses the cookie the test client stored
    r = client.post("/auth/refresh")
    assert r.status_code == 200 and r.get_json()["access_token"]

    # store setup gate
    h = {"Authorization": f"Bearer {token}"}
    me = client.get("/auth/me", headers=h).get_json()
    assert me["seller"]["email"] == "asha@example.com" and me["seller"]["phone_verified"] is True
    assert me["store"]["type"] == "Grocery"
    assert client.get("/auth/store-setup").status_code == 401
    r = client.get("/auth/store-setup", headers=h)
    assert set(r.get_json()["missing_fields"]) == {"address", "owner_name", "contact_number"}
    r = client.post("/auth/store-setup", headers=h, json={"address": "12 MG Road", "owner_name": "Asha", "contact_number": "9123456780"})
    assert r.status_code == 200
    assert client.get("/auth/store-setup", headers=h).get_json()["missing_fields"] == []

    # subscription payment setup
    plan = client.get("/subscription/plans").get_json()["plans"][0]
    r = client.post("/subscription/payment-setup", headers=h,
                    json={"plan_id": plan["id"], "email": "asha@example.com", "phone": "9876543210"})
    assert r.status_code == 201 and r.get_json()["is_trial"] is True and r.get_json()["amount_due"] == "2.00"
    r = client.post("/subscription/payment-setup", headers=h, json={"plan_id": 999, "email": "x", "phone": "1"})
    assert r.status_code == 400

    # logout clears cookie
    assert client.post("/auth/logout").status_code == 200


def test_payment_setup_requires_verified_phone(client, sent):
    register(client)
    app = client.application
    with app.app_context():
        from flask_jwt_extended import create_access_token
        tok = create_access_token(identity=str(Seller.query.first().id))
    r = client.post("/subscription/payment-setup", headers={"Authorization": f"Bearer {tok}"},
                    json={"plan_id": 1, "email": "a@b.co", "phone": "9876543210"})
    assert r.status_code == 403


def test_password_reset(client, sent):
    register(client)
    # unknown email gives the same generic answer and sends nothing
    r = client.post("/auth/forgot-password", json={"email": "ghost@example.com"})
    assert r.status_code == 200 and not sent["email"]

    client.post("/auth/forgot-password", json={"email": "asha@example.com"})
    otp = sent["email"][-1][1]
    assert re.fullmatch(r"\d{6}", otp)

    bad = client.post("/auth/reset-password", json={"email": "asha@example.com", "otp": "111111", "new_password": "newpass123"})
    assert bad.status_code == 400
    ok = client.post("/auth/reset-password", json={"email": "asha@example.com", "otp": otp, "new_password": "newpass123"})
    assert ok.status_code == 200
    # OTP can't be reused
    again = client.post("/auth/reset-password", json={"email": "asha@example.com", "otp": otp, "new_password": "another123"})
    assert again.status_code == 400

    # new password works (phone still unverified -> 403 proves credentials were accepted)
    r = client.post("/auth/login", json={"identifier": "asha@example.com", "password": "newpass123"})
    assert r.status_code == 403
    r = client.post("/auth/login", json={"identifier": "asha@example.com", "password": "secret123"})
    assert r.status_code == 401


def test_google_complete_rejects_bad_token(client):
    r = client.post("/auth/google/complete", json={"signup_token": "garbage"})
    assert r.status_code == 400
    r = client.post("/auth/google", json={"credential": "garbage"})
    assert r.status_code == 401


def test_resend_cooldown(client, sent):
    register(client)
    r = client.post("/auth/resend-phone-otp", json={"number": "9876543210"})
    assert r.status_code == 429  # just issued at signup


def test_bad_ids_dont_500(client, sent):
    r = register(client, store_type_id="abc")
    assert r.status_code == 400 and "store_type_id" in r.get_json()["errors"]
    r = register(client, store_type_id=1)
    assert r.status_code == 201
    from app.models import Seller
    with client.application.app_context():
        from flask_jwt_extended import create_access_token
        s = Seller.query.first(); s.phone_verified = True; db.session.commit()
        tok = create_access_token(identity=str(s.id))
    r = client.post("/subscription/payment-setup", headers={"Authorization": f"Bearer {tok}"},
                    json={"plan_id": "abc", "email": "a@b.co", "phone": "9876543210"})
    assert r.status_code == 400 and "plan_id" in r.get_json()["errors"]
