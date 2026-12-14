"""Test frontend for the seller auth API.

Pure server-rendered Jinja templates + plain CSS/JS. All data comes from the
backend API via fetch() in static/js/*.js - this server only serves pages.

    python app.py        ->  http://localhost:3000
"""
import os

from dotenv import load_dotenv
from flask import Flask, render_template

load_dotenv()

app = Flask(__name__)

# Cloudflare's published always-pass test site key; swap for your real one.
TURNSTILE_TEST_SITE_KEY = os.getenv("TURNSTILE_TEST_SITE_KEY")


@app.context_processor
def inject_config():
    """Everything the browser JS needs, exposed as window.APP_CONFIG in base.html."""
    return {
        "app_config": {
            "apiBase": os.getenv("BACKEND_URL", "http://localhost:5000").rstrip("/"),
            "turnstileSiteKey": os.getenv("TURNSTILE_SITE_KEY", TURNSTILE_TEST_SITE_KEY),
            "googleClientId": os.getenv("GOOGLE_CLIENT_ID", ""),
        }
    }


# (url, template, page title)
PAGES = [
    ("/", "index.html", "Home"),
    ("/register", "register.html", "Create account"),
    ("/verify-phone", "verify_phone.html", "Verify phone"),
    ("/login", "login.html", "Log in"),
    ("/forgot-password", "forgot_password.html", "Forgot password"),
    ("/reset-password", "reset_password.html", "Reset password"),
    ("/google-complete", "google_complete.html", "Finish Google sign-up"),
    ("/plans", "plans.html", "Choose a plan"),
    ("/payment-setup", "payment_setup.html", "Payment setup"),
    ("/dashboard", "dashboard.html", "Dashboard"),
    ("/settings", "settings.html", "Settings"),
    ("/products", "products.html", "Products & Inventory"),
    ("/customers", "customers.html", "Customers"),
    ("/orders", "orders.html", "Orders"),
    ("/customer-notify", "customer_notify.html", "Customer Notify"),
    ("/sales", "sales.html", "Sales & Expenses"),
    ("/tools", "tools.html", "Order Tools"),
    ("/packing", "packing.html", "Packing"),
    ("/shipping", "shipping.html", "Shipping"),
    ("/whatsapp", "whatsapp.html", "WhatsApp setup"),
    ("/notifications", "notifications.html", "Notifications"),
]


def _make_view(template, title):
    def view():
        return render_template(template, title=title)
    return view


for _url, _tpl, _title in PAGES:
    app.add_url_rule(_url, endpoint=_tpl.removesuffix(".html"), view_func=_make_view(_tpl, _title))


if __name__ == "__main__":
    app.run(
        host=os.getenv("HOST", "127.0.0.1"),
        port=int(os.getenv("PORT", "3000")),
        debug=os.getenv("DEBUG", "true").lower() == "true",
    )
