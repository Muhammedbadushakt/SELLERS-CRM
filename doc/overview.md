# System Overview

Seller platform for Indian store owners: authenticate, manage inventory and customers, take orders, ship parcels, track sales, and intake work over WhatsApp. The system is a two-process Flask stack—JSON API plus a thin test UI.

## Architecture

```
┌─────────────────────┐         HTTP / JSON + JWT         ┌─────────────────────┐
│  frontend/          │  ◄──────────────────────────────► │  backend/           │
│  Flask + Jinja      │     refresh cookie (httpOnly)     │  Flask JSON API     │
│  plain HTML/CSS/JS  │                                   │  SQLAlchemy + JWT   │
│  :3000              │                                   │  :5000              │
└─────────────────────┘                                   └──────────┬──────────┘
                                                                     │
                                                          ┌──────────▼──────────┐
                                                          │  PostgreSQL / SQLite │
                                                          │  Alembic migrations  │
                                                          └─────────────────────┘
```

| Layer | Role |
|---|---|
| **Frontend** | Serves pages only. Browser JS calls the backend via `fetch()`. |
| **Backend** | Auth, business logic, persistence, external integrations. |
| **Database** | PostgreSQL in normal setups; SQLite fallback for local/CLI work. |
| **WhatsApp worker** | Optional separate process that drains a DB-backed message queue. |

Data is **store-scoped**: after login, product, customer, order, shipping, and sales records belong to the authenticated seller’s store.

## Repository layout

```
PROJECT-01/
├── backend/                 Flask API
│   ├── run.py               Entry point (creates tables / seeds on start)
│   ├── app/
│   │   ├── routes/          Blueprints: auth, product, customer, orders,
│   │   │                    shipping, sales, settings, tools, whatsapp, …
│   │   ├── services/        Email, SMS, WhatsApp, shipping providers,
│   │   │                    product suggestions
│   │   ├── models.py        SQLAlchemy entities
│   │   └── tests/           pytest suite
│   └── migrations/          Alembic revisions
└── frontend/                Test UI
    ├── app.py               Page server (:3000)
    ├── templates/           Jinja HTML
    └── static/js/pages/     Per-page API clients
```

## Core domains

### Authentication & account
- Email/phone + password login; phone OTP signup (OTP printed in console until SMS is wired).
- Google Identity Services signup/completion.
- JWT access tokens; refresh token as httpOnly cookie scoped to `/auth`.
- Store types, store setup, subscription plans, and payment-setup stub.
- Cloudflare Turnstile on registration; rate limiting via Flask-Limiter.

### Products & inventory
- Products, variations (SKU/barcode/pricing), categories.
- Stock actions: add, reduce, damaged, missing, return, inspection, reserve, release, sale.
- Import/export (CSV/XLSX), bulk edits, barcode lookup, stock reports.
- Local Sentence Transformers model ranks category/type suggestions from product names (no product text sent to Hugging Face).

### Customers
- Store-scoped profiles, saved addresses, private notes.
- PIN code → district/state lookup; insights and export.

### Orders
- Draft/confirmed orders; confirmation reserves stock; ship deducts once.
- Payments/refunds ledger, returns by condition, packing checklist, status history.
- Customer communications (email via `ORDER_MAIL_*`; WhatsApp send path limited).
- Invoice / packing-slip documents; repeat-order helper.

### Shipping
- Parcel/shipment drafts tied to orders.
- **India Post**: PIN/tariff, XML manifest, pickup GraphQL, tracking refresh (when credentials are set).
- **DTDC**: placeholder until partner API contract is supplied.
- Manual AWB confirmation and seller-entered tracking events.

### Sales & expenses
- Period overview, product performance, refunds, collections, trends.
- Store-scoped expenses; timezone-aware reporting (default `Asia/Kolkata`).
- Paid-plan gated; advisor insights for Pro/Premium (`UNLOCK_ALL_FEATURES` bypasses for local testing).

### WhatsApp intake
- Meta Cloud API webhook (`/whatsapp/webhook`) with signature verification.
- Queued inbound messages processed by `whatsapp-worker`.
- Guided text flows create products, customers, orders, and shipment drafts after seller `CONFIRM`.
- Deterministic flows only; media import not enabled.

### Settings & tools
- Profile, store details, reporting timezone, password change.
- Order tools: design email, browser-saved card/poster drafts, invoice/label helpers.

### Notifications
- Hybrid feed at `/notifications`: aggregates low/out-of-stock products, orders in `failed`/`delivery_issue`, pending WhatsApp drafts, and failed customer communications.
- Per-seller `notification_reads` markers power unread badges and mark-read / mark-all-read.

## Runtime processes

| Process | Command | Port / role |
|---|---|---|
| API | `cd backend && python run.py` | `:5000` — JSON API, health at `/health` |
| UI | `cd frontend && python app.py` | `:3000` — pages + static assets |
| WhatsApp worker | `python -m flask --app run whatsapp-worker` | Polls DB queue (every ~2s) |

Use `localhost` (not `127.0.0.1`) for both sides so the refresh cookie is same-site.

## Configuration highlights

Primary config lives in `backend/.env` (see `backend/.env.example`):

- **App**: `SECRET_KEY`, `DEBUG`, `DATABASE_URL`, `FRONTEND_ORIGINS`, `RATELIMIT_ENABLED`
- **Auth**: Turnstile, Google client ID, `MAIL_*` for OTP email
- **Orders**: `ORDER_MAIL_*` for customer update email
- **Shipping**: `DTDC_*`, `INDIAPOST_*`
- **WhatsApp**: `WHATSAPP_*` token, phone/business IDs, verify token, app secret
- **ML**: `PRODUCT_SUGGESTION_*` model/device/similarity/types

Frontend needs `BACKEND_URL`, Turnstile site key, and optionally `GOOGLE_CLIENT_ID`.

## Data model (high level)

| Area | Main entities |
|---|---|
| Account | `Seller`, `User`, `Store`, `StoreType`, `Subscription`, `SubscriptionPlan`, `Payment` |
| Catalog | `Product`, `ProductVariation`, `Category`, `StockMovement` |
| CRM | `Customer`, `CustomerAddress`, `CustomerNote` |
| Commerce | `Order`, `OrderItem`, `OrderPayment`, `OrderReturn`, `OrderStatusHistory`, `OrderActivity`, `OrderPackingTask`, `CustomerCommunication` |
| Fulfillment | `Shipment`, `ShipmentParcel`, `ShipmentTrackingEvent` |
| Finance | `Expense` |
| WhatsApp | `WhatsAppConversation`, `WhatsAppDraft`, `WhatsAppMessage` |
| Notifications | `NotificationRead` (read markers for aggregate feed keys) |

## External integrations

| Integration | Status |
|---|---|
| Cloudflare Turnstile | Wired (dev test keys supported) |
| Google Identity | Wired when client ID set |
| Gmail SMTP (`MAIL_*` / `ORDER_MAIL_*`) | Wired for OTP and order mail |
| SMS OTP | Stub — OTP logged in console |
| Meta WhatsApp Cloud API | Webhook + worker; Embedded Signup not implemented |
| India Post (v6.1 APIs) | PIN, tariff, manifest, pickup, tracking when configured |
| DTDC | Awaiting partner contract |
| Sentence Transformers | Local embeddings for product suggestions |

## Security model (summary)

- JWT for API access; refresh via httpOnly cookie.
- CORS limited to configured frontend origins (credentials enabled).
- Rate limiting on sensitive routes; Turnstile on register.
- Store isolation on product/customer/order/shipping/sales endpoints.
- Plan/feature gates for sales tools (bypassable only via `UNLOCK_ALL_FEATURES`).

## Related docs

- Root [README.md](../README.md) — run instructions, full API table, migration notes, and env reference.
