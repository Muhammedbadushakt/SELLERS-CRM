# Seller platform: auth backend + test frontend

```
PROJECT/
├──     Flask JSON API (auth, subscription plans, payment setup)
└── frontend/   Test UI: Flask + Jinja templates, plain HTML/CSS/JS
```

## Run it (Windows PowerShell shown; use `source .venv/bin/activate` on macOS/Linux)

```powershell
cd PROJECT
python -m venv .venv          # your existing .venv was built on Python 3.14; recreate it if packages fail
.venv\Scripts\Activate.ps1
pip install -r requirements.txt -r frontend\requirements.txt

# terminal 1: API on http://localhost:5000
cd backend
python run.py

# terminal 2: test UI on http://localhost:3000
cd frontend
python app.py
```

Open **http://localhost:3000** (use `localhost` on both sides, not `127.0.0.1`, so the refresh cookie is same-site).
After signing in, use **Products** to manage inventory, **Customers** for store-scoped records and saved addresses, **Orders** to manage order/payment/return workflows, and **Shipping** to prepare parcels and track seller-entered shipment updates. These workspaces require an authenticated session.
The authenticated **WhatsApp** page shows connection status and recent intake drafts.

`python run.py` creates the database tables and seeds store types and plans on start.
The signup OTP is printed in the backend console as `DEV SMS OTP for +91...` until an SMS provider is plugged into
`app/services/sms.py`.

### Local demo database

Add or refresh the demo seller in the PostgreSQL database configured in `.env`. Run from `backend`:

```powershell
python init_demo_db.py
python run.py
```

Sign in to the frontend with `demo@example.com` and `DemoPass123!`. This adds a dedicated demo seller and sample
pharmacy products, customers, orders and expenses without changing existing sellers.

For an isolated SQLite copy, run this from `backend`:

```powershell
python init_demo_db.py --sqlite
```

The PostgreSQL path checks that the configured URL is PostgreSQL and that the base application tables already exist.

## Database migrations

From `backend`, use Flask's module entry point so the command runs in the active virtual environment. For a new
database, apply the checked-in initial schema with:

```powershell
python -m flask --app run db upgrade
```

After changing models, create and apply a revision:

```powershell
python -m flask --app run db migrate -m "describe the schema change"
python -m flask --app run db upgrade
```

The migration directory is already initialized. Review each generated revision before applying it. For an existing database without an `alembic_version` table, do not stamp or recreate it until its schema has been
verified against the checked-in baseline. Back it up, inspect the existing revision, and choose a migration path
that preserves its data. Run `db upgrade` to apply pending revisions to the configured database.

If Windows Application Control blocks the installed PostgreSQL driver, use SQLite for local CLI work by setting
`$env:DATABASE_URL = "sqlite:///seller.db"` in PowerShell before running Flask commands. This targets a local SQLite
database; it does not apply migrations to PostgreSQL.

If your PostgreSQL database is already at revision `e83a7bd519c2`, apply the pending order/shipping revision with
`python -m flask --app run db upgrade` from `backend`. This implementation validated the full migration chain
against temporary in-memory SQLite; it did not alter the configured PostgreSQL database. Never drop/recreate a
production database to apply these changes.

The WhatsApp intake and worker-recovery migrations follow revision `9b7e5d6a1c24`. Back up PostgreSQL, then apply pending migrations from `backend` with `python -m flask --app run db upgrade`.

## Configuration (`.env`, see `.env.example`)

| Key | Purpose |
|---|---|
| `DEBUG` | `true` prints OTPs, relaxes the secure-cookie flag. **Must be `false` in production.** |
| `SECRET_KEY` | Signs JWTs, OTP hashes and the Google signup token |
| `DATABASE_URL` | PostgreSQL, e.g. `postgresql+psycopg2://postgres:PASSWORD@localhost:5432/seller_db` (create the empty database first: `createdb seller_db`). Falls back to SQLite if unset. |
| `TURNSTILE_SECRET_KEY` | Cloudflare captcha (dev value is Cloudflare's always-pass test key) |
| `GOOGLE_CLIENT_ID` | Enables Google sign-in on both sides (also set it in `frontend/.env`) |
| `MAIL_USERNAME` / `MAIL_PASSWORD` | Gmail SMTP + App Password for authentication OTP email |
| `ORDER_MAIL_*` | Separate SMTP username/password/server for customer order updates |
| `DTDC_*` | Blank until DTDC supplies the account-specific partner API contract |
| `INDIAPOST_*` | Documented v6.1 API URLs; Customer ID, booking office, contract, service, source PIN and pickup credentials must be supplied by India Post |
| `WHATSAPP_ACCESS_TOKEN` | Meta Cloud API system-user access token |
| `WHATSAPP_PHONE_NUMBER_ID` / `WHATSAPP_BUSINESS_ACCOUNT_ID` | Central WhatsApp business account identifiers |
| `WHATSAPP_VERIFY_TOKEN` / `WHATSAPP_APP_SECRET` | Webhook verification token and Meta app secret used to validate webhook signatures |
| `WHATSAPP_API_VERSION` / `WHATSAPP_API_TIMEOUT` | Graph API version and outbound request timeout |
| `PRODUCT_SUGGESTION_MODEL` / `PRODUCT_SUGGESTION_DEVICE` | Hugging Face Sentence Transformers model ID or local model path, and inference device (`cpu` by default) |
| `PRODUCT_SUGGESTION_MIN_SIMILARITY` | Minimum cosine similarity (0–1) for showing a match; default `0.28` |
| `PRODUCT_SUGGESTION_TYPES` | Comma-separated product-type labels ranked semantically against product names |
| `FRONTEND_ORIGINS` | CORS allow-list |
| `RATELIMIT_ENABLED` | Set `false` while hand-testing |

Product category and type suggestions use the configured Sentence Transformers embedding model; they are semantic similarity rankings, not generated facts or calibrated probabilities. Product names and category text are embedded locally and are not sent to Hugging Face; only model files are downloaded. Categories are limited to the seller's active store categories, and product-type candidates come from `PRODUCT_SUGGESTION_TYPES`. Sellers can still enter or select their own values. The model is loaded once per backend process on first use and cached by Hugging Face. Install the backend requirements, set these values in `.env`, then run `python -m flask --app run product-suggestions-warmup` from `backend` during deployment to download/load the model before accepting traffic. Set `HF_HOME` to a persistent cache location; each application worker loads its own model into memory.

## Tests

```powershell
cd backend
pip install pytest
pytest -q
```

## API summary

| Method | Path | Notes |
|---|---|---|
| GET | `/auth/register` | store types |
| POST | `/auth/register` | needs Turnstile token; sends phone OTP |
| POST | `/auth/verify-phone`, `/auth/resend-phone-otp` | |
| POST | `/auth/login` | email or phone + password |
| POST | `/auth/refresh`, `/auth/logout` | refresh token is an httpOnly cookie scoped to `/auth` |
| GET | `/auth/me` | current seller + store (new) |
| POST | `/auth/google`, `/auth/google/complete` | Google Identity Services |
| POST | `/auth/forgot-password`, `/auth/reset-password` | email OTP |
| GET/POST | `/auth/store-setup` | |
| GET | `/subscription/plans` | |
| POST | `/subscription/payment-setup` | gateway call is the next step |
| GET | `/whatsapp/webhook` | Meta webhook verification challenge |
| POST | `/whatsapp/webhook` | Verify Meta HMAC signature and enqueue de-duplicated inbound messages |
| GET | `/whatsapp/status`, `/whatsapp/drafts` | Authenticated connection status and store-scoped draft list |
| POST | `/whatsapp/messages/<id>/retry` | Retry a failed outgoing WhatsApp reply |
| GET | `/notifications/`, `/notifications/summary` | Hybrid store feed (inventory, order issues, WhatsApp drafts, failed customer messages) plus unread badge counts |
| POST | `/notifications/mark-read`, `/notifications/mark-all-read` | Persist per-seller read markers for aggregate notification keys |
| GET/POST | `/product/` | Seller-scoped product listing and creation; search, stock filters, and pagination |
| GET/POST | `/product/categories` | List or add categories for the current store |
| POST | `/product/suggestions` | Rank store categories and configured product-type labels by semantic similarity to product name |
| GET | `/product/summary` | Inventory counts, available/reserved stock, low/out-of-stock, and dead stock |
| GET | `/product/barcode/<code>` | Find a store product or variation by barcode |
| GET/PATCH/DELETE | `/product/<id>` | Product details and sales/history; update or archive |
| PATCH | `/product/bulk-update` | Atomically update category, product type, or low-stock threshold for up to 100 selected store products |
| POST | `/product/<id>/variations` | Add a variation with its own SKU, barcode, pricing, and initial stock |
| PATCH/DELETE | `/product/<id>/variations/<variation_id>` | Edit or safely archive a variation |
| POST | `/product/<id>/stock` | Transactional stock action; accepts add, reduce, damaged, missing, return, inspection, reserve, release, or sale |
| GET | `/product/report` | Product-wise stock and estimated inventory values; `format=csv` or `format=xlsx` downloads a report |
| GET | `/product/report/movements` | Stock movement history; `format=csv` or `format=xlsx` downloads a report |
| POST | `/product/import/preview` | Validate a `.csv` or `.xlsx` upload without changing stock |
| POST | `/product/import/commit` | Atomically import a fully valid CSV/XLSX file; errors prevent all writes |
| POST | `/product/import/errors` | Download validation errors as CSV |
| GET | `/product/import/template?format=csv\|xlsx` | Download a product import template |
| GET | `/product/export` | Export products and variation stock to CSV or XLSX with `format=xlsx` |
| POST | `/product/price-suggestion` | Estimate suggested price/profit from supplied costs and target |
| GET/POST | `/customer/` | List/search/filter customers or add a customer for the authenticated seller's store |
| GET | `/customer/pincode/<pincode>` | Look up a six-digit PIN code and return its district as the city plus its state |
| GET | `/customer/insights` | Customer counts, repeat/inactive segments, top customers, and unpaid-order estimates |
| GET/PATCH/DELETE | `/customer/<id>` | Read profile/order snapshots, update customer, or archive without deleting orders |
| POST | `/customer/<id>/addresses` | Add a saved delivery address |
| PATCH/DELETE | `/customer/<id>/addresses/<address_id>` | Update or remove a saved address |
| POST | `/customer/<id>/notes` | Add a private store-only customer note |
| PATCH/DELETE | `/customer/<id>/notes/<note_id>` | Update or remove a private note |
| GET | `/customer/export?format=csv\|xlsx` | Export customer summary as CSV; XLSX includes customer, address, and order-history sheets |
| GET/POST | `/order/` | List/search store orders and create confirmed or draft orders; confirmation reserves stock |
| GET/PATCH | `/order/<id>` | Read full order, payment, shipment, communication and activity history; edit drafts |
| POST | `/order/<id>/status` | Advance order status through validated lifecycle transitions; shipped stock is deducted once |
| POST | `/order/<id>/payments` | Record payment or refund ledger entries independently of order status |
| POST | `/order/<id>/returns` | Record delivered item returns, update inventory by condition, and safely replay idempotent requests |
| PATCH | `/order/<id>/packing-checklist` | Save packing checklist actions for ready-to-pack/packed orders |
| POST | `/order/<id>/repeat` | Prepare a new order from current product/variation data without changing the source order |
| GET | `/order/<id>/message-preview` | Prepare the stage-specific message and report available customer-update channels |
| POST | `/order/<id>/communications` | Send a customer update through selected channels with per-channel results and idempotency |
| POST | `/order/communications/<id>/retry` | Safely create a separate retry record for a failed message |
| GET | `/order/export?format=csv\|xlsx` | Store-scoped filtered order workbook or flat summary CSV |
| GET | `/order/<id>/documents/invoice` or `/packing-slip` | Print-friendly order documents |
| GET | `/shipping/`, `/shipping/providers` | List store shipments and provider connection states |
| POST | `/shipping/orders/<id>/shipments` | Save a parcel/shipment draft; no carrier booking is claimed |
| POST | `/shipping/<id>/book` | Submit an India Post XML manifest when configured (returns pending, not booked); DTDC remains unavailable until its partner contract is supplied |
| POST | `/shipping/<id>/pickup` | Request India Post pickup via its documented GraphQL mutation when pickup credentials are configured |
| POST | `/shipping/<id>/manual-confirmation` | Record a seller-confirmed external booking/AWB without claiming an in-app booking |
| POST | `/shipping/<id>/tracking` | Add a seller-verified tracking event |
| POST | `/shipping/<id>/refresh-tracking` | Download and process the India Post latest-event XML for an event date, or report unsupported provider |
| POST | `/shipping/indiapost/pincode` | Validate a PIN code or search post offices using the documented India Post JSON API |
| POST | `/shipping/indiapost/tariff` | Get a documented India Post tariff estimate for service, PINs/country, weight and dimensions |
| DELETE | `/shipping/<id>/label` | Cancel a provider label only when supported; the supplied India Post document does not define this API |
| GET | `/tools/` | List authenticated order-tool capabilities and email/WhatsApp readiness |
| POST | `/tools/orders/<id>/send-design` | Send a validated PNG design to the order customer by configured email; records per-channel status and supports idempotent retries |
| GET | `/sales/` | Paid-plan sales and expense overview, product performance, refunds, collections, trends and period comparison |
| GET/POST | `/sales/expenses` | Paginated store-scoped expense history or create an expense |
| GET/PATCH/DELETE | `/sales/expenses/<id>` | Read, update or delete a store-scoped expense |
| GET | `/sales/export?format=csv\|xlsx&period=this_month` | Export a period-filtered sales, expense, product and refund report |
| POST | `/sales/advisor` | Pro/Premium-only, data-based business insights for a selected period |
| POST | `/product/price-suggestion` | Calculate an estimated product price from recorded costs, fees and target margin or profit |
| GET/PATCH | `/settings/` | Read or update the authenticated seller's profile, store details and reporting timezone |
| POST | `/settings/password` | Change the account password after confirming the current password |

Product and inventory endpoints require a seller access token. Product/category creation and bulk imports also require the seller to complete store setup. Product and category identifiers are always constrained to the authenticated seller's store. The product form offers editable, local name/category-based suggestions and description drafts; review these before saving. Bulk edit updates only the selected products' category, product type, and low-stock threshold, and does not change price, stock, SKU, or barcode. Stock quantities distinguish physical, reserved, damaged, missing, inspection-pending, and available inventory. Apply the new database revision with `python -m flask --app run db upgrade` after backing up any existing database.

WhatsApp intake accepts messages only from a seller's already-verified account phone. Configure Meta's callback as `https://<backend-host>/whatsapp/webhook`, subscribe to the `messages` field, and set the `WHATSAPP_*` values in `.env`. Run `python -m flask --app run whatsapp-worker` in a separate process to handle queued messages and send replies. The worker claims batches atomically; interrupted inbound work is recoverable, while outbound messages with an unknown delivery result require manual review before retrying. The guided text flows create products, customers, confirmed orders (reserving stock), and shipment drafts after the seller replies `CONFIRM`; use `HELP`, `LIST`, `USE <draft-id>`, and `CANCEL` to manage the conversation. These flows are deterministic—LLM extraction is deferred. WhatsApp media import is not enabled because no durable image-storage provider exists. Shipment drafts do not create labels: current India Post support lacks a documented label API and DTDC still requires its account partner contract. Meta API credentials, public webhook reachability, PostgreSQL migration, and a running worker are required before live use.

Customer endpoints require a seller access token and constrain all records to that seller's store. Customer forms use the public Postal PIN Code API for PIN lookups; its district value is prefilled as the city and sellers can edit it. Order details maintain payment/refund ledger entries, return and status history, packing tasks, communications, and shipment tracking events.

Sales use order dates, refunds use payment/refund dates, and expenses use recorded expense dates, all in the store's configured IANA timezone (new stores default to `Asia/Kolkata`). Expense records and store timezone are added by the sales migration. The sales summary excludes cancelled, failed and draft orders from sales, reports COD balances separately from customer payments, and labels profit as an estimate; product-purchase expenses are not subtracted again when recorded sold-product costs are counted. The current shipping model does not record courier remittance settlements, so the sales view reports settlement tracking as unavailable rather than treating expected COD as collected money. Sales and expenses require an active paid subscription; the advisor requires the existing Pro/Premium plan. Setting `UNLOCK_ALL_FEATURES=true` in the backend environment bypasses plan checks for every authenticated seller, including the advisor; leave it `false` in production. Authentication and store-level data isolation remain enforced.

The Products add-product form includes a price-suggestion calculator backed by `/product/price-suggestion`; the suggested figure is never saved until the seller explicitly applies it.

The authenticated Settings page supports seller display name, store name/type/address/owner/contact, IANA reporting timezone, and password updates. Login email and phone are read-only until account email/phone verification workflows are implemented. Subscription details are displayed as read-only; payment and plan changes remain in the existing plan checkout workflow.

The authenticated `/tools?order_id=<id>` frontend workspace is linked from Orders and includes browser-saved card/poster drafts, an editable print invoice, and access to a confirmed shipment label. Browser-saved styles do not change the order record or require a database migration. Design email uses `ORDER_MAIL_*` and includes the rendered PNG; WhatsApp remains unavailable until its integration is implemented. Shipping labels are only opened for an actual booked or seller-confirmed shipment.

Order updates use the separate `ORDER_MAIL_*` SMTP settings shown in `.env.example`; account authentication OTP mail continues to use the existing `MAIL_*` settings. WhatsApp Embedded Signup/Cloud API is intentionally a not-yet-implemented setup flow, and WhatsApp messages are never reported as sent. Customer-level order-update opt-out is respected.

DTDC's [official B2B page](https://www.dtdc.com/b2b-enterprise/) advertises API-based integrations but directs businesses to onboarding for customized access. The supplied India Post PDF, “DoP Integration with Bulk Customers v6.1,” documents PIN validation, tariff lookup, XML manifest upload/download, and a separate pickup GraphQL API. Those interfaces are wired in `app/services/shipping_providers.py` and the authenticated Shipping page. India Post requires public-IP whitelisting for booking/status and PIN/tariff APIs; configure the assigned Customer ID, booking office, contract, service code, source PIN and pickup GraphQL credentials in `.env`. URLs default to those documented in the PDF. Manifest/pickup API acceptance is recorded as a pending request—not a confirmed booking—until an India Post `LE` status file reports an article event. The file names require the India Post-assigned 13-character article number, which must be entered as the India Post article number on the shipment draft. The PDF does not define label generation/cancellation, pickup confirmation, or a separately hosted sandbox; those actions remain unavailable rather than being simulated. No database migration is needed for this integration.
