import os
from datetime import timedelta

from dotenv import load_dotenv

load_dotenv()


def _bool(name, default=False):
    return os.getenv(name, str(default)).strip().lower() in ("1", "true", "yes", "on")


def _database_url():
    url = os.getenv("DATABASE_URL", "sqlite:///seller.db")
    # Some hosts hand out "postgres://", which SQLAlchemy no longer accepts.
    if url.startswith("postgres://"):
        url = "postgresql+psycopg2://" + url[len("postgres://"):]
    # Use the installed psycopg2 driver for plain PostgreSQL URLs too. SQLAlchemy
    # 2.1 defaults postgresql:// to psycopg (v3), which is not installed here.
    elif url.startswith("postgresql://"):
        url = "postgresql+psycopg2://" + url[len("postgresql://"):]
    # Accommodate hosts that explicitly use the SQLAlchemy Psycopg 3 URL.
    if url.startswith("postgresql+psycopg://"):
        url = "postgresql+psycopg2://" + url[len("postgresql+psycopg://"):]
    return url


class Config:
    DEBUG = _bool("DEBUG", False)
    UNLOCK_ALL_FEATURES = _bool("UNLOCK_ALL_FEATURES", False)
    SECRET_KEY = os.getenv("SECRET_KEY", "dev-secret")
    SQLALCHEMY_DATABASE_URI = _database_url()
    SQLALCHEMY_TRACK_MODIFICATIONS = False

    # -----------Auth------------------
    # JWT_SECRET_KEY falls back to SECRET_KEY if not set separately.
    JWT_SECRET_KEY = os.getenv("JWT_SECRET_KEY") or SECRET_KEY
    # Access token: Authorization header. Refresh token: httpOnly cookie (set in auth routes).
    JWT_TOKEN_LOCATION = ["headers", "cookies"]
    JWT_REFRESH_COOKIE_NAME = "refresh_token"
    # The refresh cookie is SameSite=Lax + POST-only endpoint, so the extra
    # double-submit CSRF cookie of flask-jwt-extended isn't used.
    JWT_COOKIE_CSRF_PROTECT = False

    TURNSTILE_SECRET_KEY = os.getenv("TURNSTILE_SECRET_KEY")
    GOOGLE_CLIENT_ID = os.getenv("GOOGLE_CLIENT_ID")

    # Business Advisor uses a server-side OpenRouter key; never expose it to clients.
    OPENROUTER_API_KEY = os.getenv("OPENROUTER_API_KEY", "")
    OPENROUTER_MODEL = os.getenv("OPENROUTER_MODEL", "nvidia/nemotron-3.5-super-vl:free")
    OPENROUTER_API_URL = "https://openrouter.ai/api/v1/chat/completions"

    # -----------CORS (frontend origins allowed to call the API with cookies)---------
    # In debug mode, create_app also allows both localhost aliases for the test UI.
    FRONTEND_ORIGINS = [
        o.strip()
        for o in os.getenv(
            "FRONTEND_ORIGINS", "http://localhost:3000,http://127.0.0.1:3000"
        ).split(",")
        if o.strip()
    ]

    # -----------Rate limiting------------------
    RATELIMIT_ENABLED = _bool("RATELIMIT_ENABLED", True)

    # -----------MailService------------------
    MAIL_SERVER = "smtp.gmail.com"
    MAIL_PORT = 587
    MAIL_USE_TLS = True
    MAIL_USE_SSL = False
    MAIL_USERNAME = os.getenv("MAIL_USERNAME")
    MAIL_PASSWORD = os.getenv("MAIL_PASSWORD")
    MAIL_DEFAULT_SENDER = os.getenv("MAIL_USERNAME")

    # Customer order updates use a separate central sender from authentication mail.
    ORDER_MAIL_SERVER = os.getenv("ORDER_MAIL_SERVER", "smtp.gmail.com")
    ORDER_MAIL_PORT = int(os.getenv("ORDER_MAIL_PORT", "587"))
    ORDER_MAIL_USERNAME = os.getenv("ORDER_MAIL_USERNAME", "")
    ORDER_MAIL_PASSWORD = os.getenv("ORDER_MAIL_PASSWORD", "")
    ORDER_MAIL_DEFAULT_SENDER = os.getenv("ORDER_MAIL_DEFAULT_SENDER") or ORDER_MAIL_USERNAME
    ORDER_MAIL_USE_SSL = _bool("ORDER_MAIL_USE_SSL", False)

    # DTDC needs its account-specific partner API contract before calls can be enabled.
    DTDC_API_BASE_URL = os.getenv("DTDC_API_BASE_URL", "")
    DTDC_API_KEY = os.getenv("DTDC_API_KEY", "")
    DTDC_ACCOUNT_ID = os.getenv("DTDC_ACCOUNT_ID", "")

    # India Post DoP Integration with Bulk Customers v6.1 endpoints. Override
    # URLs only when India Post provides an account-specific endpoint.
    INDIAPOST_BOOKING_URL = os.getenv(
        "INDIAPOST_BOOKING_URL",
        "https://data.cept.gov.in/customer/api/BulkCustomer/upload",
    )
    INDIAPOST_STATUS_URL = os.getenv(
        "INDIAPOST_STATUS_URL",
        "https://data.cept.gov.in/customer/api/BulkCustomer/download",
    )
    INDIAPOST_TARIFF_URL = os.getenv(
        "INDIAPOST_TARIFF_URL",
        "https://api.cept.gov.in/tariff/api/values/gettariff",
    )
    INDIAPOST_PINCODE_URL = os.getenv(
        "INDIAPOST_PINCODE_URL",
        "https://api.cept.gov.in/CommonFacilityMaster/api/values/Fetch_Facility",
    )
    INDIAPOST_PICKUP_URL = os.getenv(
        "INDIAPOST_PICKUP_URL",
        "https://opensource.cept.gov.in/graphql",
    )
    INDIAPOST_CUSTOMER_ID = os.getenv("INDIAPOST_CUSTOMER_ID", "")
    INDIAPOST_BOOKING_OFFICE_ID = os.getenv("INDIAPOST_BOOKING_OFFICE_ID", "")
    INDIAPOST_CONTRACT_NUMBER = os.getenv("INDIAPOST_CONTRACT_NUMBER", "")
    INDIAPOST_SERVICE_CODE = os.getenv("INDIAPOST_SERVICE_CODE", "")
    INDIAPOST_SOURCE_PINCODE = os.getenv("INDIAPOST_SOURCE_PINCODE", "")
    INDIAPOST_PICKUP_USERNAME = os.getenv("INDIAPOST_PICKUP_USERNAME", "")
    INDIAPOST_PICKUP_PASSWORD = os.getenv("INDIAPOST_PICKUP_PASSWORD", "")
    INDIAPOST_PICKUP_CLIENT_ID = os.getenv("INDIAPOST_PICKUP_CLIENT_ID", "")
    INDIAPOST_PICKUP_CLIENT_SECRET = os.getenv("INDIAPOST_PICKUP_CLIENT_SECRET", "")
    INDIAPOST_PICKUP_SCOPE = os.getenv("INDIAPOST_PICKUP_SCOPE", "")
    INDIAPOST_API_TIMEOUT = int(os.getenv("INDIAPOST_API_TIMEOUT", "20"))

    # Central Meta WhatsApp Cloud API credentials; feature remains unavailable until configured.
    WHATSAPP_ACCESS_TOKEN = os.getenv("WHATSAPP_ACCESS_TOKEN", "")
    WHATSAPP_PHONE_NUMBER_ID = os.getenv("WHATSAPP_PHONE_NUMBER_ID", "")
    WHATSAPP_BUSINESS_ACCOUNT_ID = os.getenv("WHATSAPP_BUSINESS_ACCOUNT_ID", "")
    WHATSAPP_VERIFY_TOKEN = os.getenv("WHATSAPP_VERIFY_TOKEN", "")
    WHATSAPP_APP_SECRET = os.getenv("WHATSAPP_APP_SECRET", "")
    WHATSAPP_API_VERSION = os.getenv("WHATSAPP_API_VERSION", "v22.0")
    WHATSAPP_API_TIMEOUT = int(os.getenv("WHATSAPP_API_TIMEOUT", "15"))

    # Product image uploads are stored on disk and served from /product/media/...
    PRODUCT_UPLOAD_FOLDER = os.getenv(
        "PRODUCT_UPLOAD_FOLDER",
        os.path.join(os.path.dirname(os.path.dirname(__file__)), "uploads", "products"),
    )
    PRODUCT_UPLOAD_MAX_BYTES = int(os.getenv("PRODUCT_UPLOAD_MAX_BYTES", str(2 * 1024 * 1024)))

    # Sentence Transformers recommendations are loaded on first use and cached per process.
    PRODUCT_SUGGESTION_MODEL = os.getenv(
        "PRODUCT_SUGGESTION_MODEL",
        "sentence-transformers/all-MiniLM-L6-v2",
    )
    PRODUCT_SUGGESTION_DEVICE = os.getenv("PRODUCT_SUGGESTION_DEVICE", "cpu")
    PRODUCT_SUGGESTION_MIN_SIMILARITY = float(
        os.getenv("PRODUCT_SUGGESTION_MIN_SIMILARITY", "0.28")
    )
    PRODUCT_SUGGESTION_TYPES = os.getenv(
        "PRODUCT_SUGGESTION_TYPES",
        "Apparel,Electronics,Food & Grocery,Beauty & Personal Care,"
        "Home & Kitchen,Books & Stationery,Jewellery & Accessories,"
        "Toys & Games,Health & Wellness,Sports & Outdoors",
    )
