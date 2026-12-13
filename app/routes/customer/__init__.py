"""Store-scoped customer management API."""
import csv
import io
import re
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal

from email_validator import EmailNotValidError, validate_email
from flask import Blueprint, jsonify, make_response, request
from flask_jwt_extended import get_jwt_identity, jwt_required
from sqlalchemy import and_, case, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import selectinload

from app.extensions import db
from app.models import (
    Customer,
    CustomerAddress,
    CustomerNote,
    Order,
    OrderItem,
    Seller,
    Store,
)
from app.services.shipping_providers import (
    ProviderIntegrationUnavailable,
    lookup_pincode_location,
)

customer_bp = Blueprint("customer", __name__, url_prefix="/customer")

ORDER_STATUSES = ("shipped", "delivered", "completed", "fulfilled")
TERMINAL_ORDER_STATUSES = ("cancelled", "canceled", "refunded", "returned")
UNPAID_STATUSES = ("unpaid", "pending", "cod_pending", "not_collected")


def _store():
    try:
        seller_id = int(get_jwt_identity())
    except (TypeError, ValueError):
        return None
    if not db.session.get(Seller, seller_id):
        return None
    from app.routes.auth import resolve_current_store
    return resolve_current_store(seller_id)


def _error(message, status=400, **extra):
    return jsonify(error=message, **extra), status


def _text(data, key, limit, required=False):
    value = data.get(key)
    if value is None:
        value = ""
    if not isinstance(value, str):
        raise ValueError(f"{key} must be text")
    value = value.strip()
    if required and not value:
        raise ValueError(f"{key} is required")
    if len(value) > limit:
        raise ValueError(f"{key} must be at most {limit} characters")
    return value or None


def _phone(raw, required=False):
    if raw in (None, ""):
        if required:
            raise ValueError("phone is required")
        return None
    if not isinstance(raw, str):
        raise ValueError("phone must be text")
    value = raw.strip()
    digits = re.sub(r"[\s().-]", "", value)
    if re.fullmatch(r"[6-9]\d{9}", digits):
        return "+91" + digits
    if re.fullmatch(r"\+[1-9]\d{7,14}", digits):
        return digits
    raise ValueError("Enter a valid phone number with country code")


def _email(raw):
    if raw in (None, ""):
        return None
    if not isinstance(raw, str):
        raise ValueError("email must be text")
    try:
        return validate_email(raw.strip(), check_deliverability=False).normalized.lower()
    except EmailNotValidError:
        raise ValueError("Enter a valid email address") from None


def _integer(raw, field, minimum=1, maximum=100):
    try:
        value = int(raw)
    except (TypeError, ValueError, OverflowError):
        raise ValueError(f"{field} must be an integer") from None
    if isinstance(raw, bool) or (isinstance(raw, str) and not re.fullmatch(r"\+?\d+", raw.strip())):
        raise ValueError(f"{field} must be an integer")
    if value < minimum or value > maximum:
        raise ValueError(f"{field} must be between {minimum} and {maximum}")
    return value


def _period(period, start_raw=None, end_raw=None):
    now = datetime.now(timezone.utc)
    today = now.date()
    if period == "today":
        start, end = today, today
    elif period == "yesterday":
        start = end = today - timedelta(days=1)
    elif period == "week":
        start, end = today - timedelta(days=today.weekday()), today
    elif period == "month":
        start, end = today.replace(day=1), today
    elif period == "last_month":
        first = today.replace(day=1)
        end = first - timedelta(days=1)
        start = end.replace(day=1)
    elif period == "year":
        start, end = today.replace(month=1, day=1), today
    elif period == "custom":
        try:
            start = date.fromisoformat(start_raw or "")
            end = date.fromisoformat(end_raw or "")
        except ValueError:
            raise ValueError("Custom date range requires valid start_date and end_date") from None
        if end < start:
            raise ValueError("end_date must be on or after start_date")
        if (end - start).days > 3660:
            raise ValueError("Date range cannot exceed 10 years")
    else:
        raise ValueError("period must be today, yesterday, week, month, last_month, year, or custom")
    return (
        datetime.combine(start, time.min, tzinfo=timezone.utc),
        datetime.combine(end + timedelta(days=1), time.min, tzinfo=timezone.utc),
    )


def _inactivity_days(raw):
    try:
        return _integer(raw or 90, "inactive_days", minimum=1, maximum=3650)
    except ValueError:
        raise


def _order_aggregate(store_id):
    qualifying_count = func.sum(case(
        (func.lower(Order.status).in_(ORDER_STATUSES), 1), else_=0
    ))
    lifetime_value = func.sum(case(
        (func.lower(Order.status).in_(ORDER_STATUSES), func.coalesce(Order.total_amount, 0)),
        else_=0,
    ))
    pending_value = func.sum(case(
        (
            and_(
                func.lower(Order.status).notin_(TERMINAL_ORDER_STATUSES),
                func.lower(Order.payment_status).in_(UNPAID_STATUSES),
            ),
            func.coalesce(Order.total_amount, 0),
        ),
        else_=0,
    ))
    last_purchase = func.max(case(
        (func.lower(Order.status).in_(ORDER_STATUSES), Order.created_at), else_=None
    ))
    subquery = db.session.query(
        Order.customer_id.label("customer_id"),
        func.count(case(
            (func.lower(Order.status).notin_(TERMINAL_ORDER_STATUSES), Order.id),
            else_=None,
        )).label("order_count"),
        qualifying_count.label("completed_orders"),
        lifetime_value.label("purchase_value"),
        pending_value.label("pending_amount"),
        func.sum(case(
            (
                and_(
                    func.lower(Order.status).notin_(TERMINAL_ORDER_STATUSES),
                    func.lower(Order.payment_status).in_(UNPAID_STATUSES),
                ),
                1,
            ),
            else_=0,
        )).label("pending_order_count"),
        last_purchase.label("last_purchase"),
        func.max(Order.created_at).label("last_order"),
    ).filter(
        Order.store_id == store_id,
        Order.customer_id.isnot(None),
    ).group_by(Order.customer_id).subquery()
    return subquery


def _customer_metrics(customer, aggregate, inactive_days=90):
    now = datetime.now(timezone.utc)
    last_purchase = aggregate.last_purchase if aggregate else None
    if last_purchase and last_purchase.tzinfo is None:
        last_purchase = last_purchase.replace(tzinfo=timezone.utc)
    completed_orders = int((aggregate.completed_orders if aggregate else 0) or 0)
    if last_purchase and last_purchase < now - timedelta(days=inactive_days):
        customer_type = "Inactive"
    elif completed_orders > 1:
        customer_type = "Repeat"
    else:
        customer_type = "New"
    return {
        "order_count": int((aggregate.order_count if aggregate else 0) or 0),
        "completed_orders": completed_orders,
        "purchase_value": Decimal(aggregate.purchase_value or 0) if aggregate else Decimal(0),
        "pending_amount": Decimal(aggregate.pending_amount or 0) if aggregate else Decimal(0),
        "pending_order_count": int((aggregate.pending_order_count if aggregate else 0) or 0),
        "last_purchase": last_purchase,
        "last_order": aggregate.last_order if aggregate else None,
        "customer_type": customer_type,
    }


def _address_json(address):
    return {
        "id": address.id,
        "label": address.label,
        "recipient_name": address.recipient_name,
        "phone": address.phone,
        "address_line": address.address_line,
        "locality": address.locality,
        "landmark": address.locality,
        "city": address.city,
        "district": address.district,
        "state": address.state,
        "pincode": address.pincode,
        "country": address.country,
        "is_default": address.is_default,
        "created_at": address.created_at.isoformat() if address.created_at else None,
        "updated_at": address.updated_at.isoformat() if address.updated_at else None,
    }


def _customer_json(customer, aggregate=None, inactive_days=90):
    metrics = _customer_metrics(customer, aggregate, inactive_days)
    return {
        "id": customer.id,
        "customer_id": f"CUS-{customer.id:06d}",
        "name": customer.name,
        "phone": customer.phone,
        "alternative_phone": customer.alternative_phone,
        "email": customer.email,
        "address": customer.address,
        "city": customer.city,
        "state": customer.state,
        "pincode": customer.pincode,
        "notes": customer.notes,
        "order_updates_opt_out": customer.order_updates_opt_out,
        "created_at": customer.created_at.isoformat() if customer.created_at else None,
        "updated_at": customer.updated_at.isoformat() if customer.updated_at else None,
        "order_count": metrics["order_count"],
        "completed_orders": metrics["completed_orders"],
        "purchase_value": str(metrics["purchase_value"]),
        "pending_amount": str(metrics["pending_amount"]),
        "pending_order_count": metrics["pending_order_count"],
        "last_purchase_at": metrics["last_purchase"].isoformat() if metrics["last_purchase"] else None,
        "last_order_at": metrics["last_order"].isoformat() if metrics["last_order"] else None,
        "customer_type": metrics["customer_type"],
        "addresses": [_address_json(address) for address in customer.addresses],
    }


def _customer_query(store_id):
    aggregate = _order_aggregate(store_id)
    return (
        Customer.query.outerjoin(aggregate, aggregate.c.customer_id == Customer.id)
        .options(selectinload(Customer.addresses))
        .filter(Customer.store_id == store_id, Customer.is_active.is_(True)),
        aggregate,
    )


def _address_from_payload(customer, data, existing=None):
    if not isinstance(data, dict):
        raise ValueError("A JSON address object is required")
    values = {
        "label": _text(data, "label", 50) or "Home",
        "recipient_name": _text(data, "recipient_name", 150, required=True),
        "phone": _phone(data.get("phone"), required=True),
        "address_line": _text(data, "address_line", 255, required=True),
        "locality": _text(data, "landmark", 255) or _text(data, "locality", 255),
        "city": _text(data, "city", 100) or "",
        "district": _text(data, "district", 100),
        "state": _text(data, "state", 100) or "",
        "pincode": _text(data, "pincode", 6, required=True),
        "country": _text(data, "country", 100) or "India",
    }
    if not re.fullmatch(r"\d{6}", values["pincode"]):
        raise ValueError("pincode must contain exactly 6 digits")
    if existing is None:
        existing = CustomerAddress(customer_id=customer.id)
        db.session.add(existing)
    for key, value in values.items():
        setattr(existing, key, value)
    if data.get("is_default") is True:
        CustomerAddress.query.filter(
            CustomerAddress.customer_id == customer.id,
            CustomerAddress.id != existing.id,
        ).update({"is_default": False}, synchronize_session=False)
        existing.is_default = True
    elif data.get("is_default") is False:
        existing.is_default = False
    db.session.flush()
    if existing.is_default:
        customer.address = ", ".join(filter(None, [
            existing.address_line,
            existing.locality,
            existing.city,
            existing.state,
            existing.pincode,
            existing.country,
        ]))
        customer.city = existing.city
        customer.state = existing.state
        customer.pincode = existing.pincode
    elif not customer.address and not CustomerAddress.query.filter_by(
        customer_id=customer.id, is_default=True
    ).first():
        existing.is_default = True
        customer.address = ", ".join(filter(None, [
            existing.address_line, existing.locality, existing.city,
            existing.state, existing.pincode, existing.country,
        ]))
        customer.city, customer.state, customer.pincode = (
            existing.city, existing.state, existing.pincode
        )
    return existing


def _csv_safe(value):
    if isinstance(value, str) and value.lstrip(" \t\r\n")[:1] in ("=", "+", "-", "@"):
        return "'" + value
    return value


def _xlsx_safe(value):
    if isinstance(value, str) and value.lstrip(" \t\r\n")[:1] in ("=", "+", "-", "@"):
        return "'" + value
    return value


def _csv_response(filename, headings, rows):
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow([_csv_safe(item) for item in headings])
    writer.writerows([_csv_safe(item) for item in row] for row in rows)
    response = make_response("\ufeff" + output.getvalue())
    response.headers["Content-Type"] = "text/csv; charset=utf-8"
    response.headers["Content-Disposition"] = f'attachment; filename="{filename}"'
    return response


def _date_filter(query, column):
    start_raw, end_raw = request.args.get("start_date"), request.args.get("end_date")
    if not start_raw and not end_raw:
        return query, "All dates"
    try:
        start = date.fromisoformat(start_raw) if start_raw else None
        end = date.fromisoformat(end_raw) if end_raw else None
    except ValueError:
        raise ValueError("start_date and end_date must use YYYY-MM-DD format") from None
    if start and end and end < start:
        raise ValueError("end_date must be on or after start_date")
    if start:
        query = query.filter(column >= datetime.combine(start, time.min))
    if end:
        query = query.filter(column < datetime.combine(end + timedelta(days=1), time.min))
    return query, f"{start or 'beginning'} through {end or 'today'}"


def _apply_customer_search(query, store_id, raw_search):
    search = (raw_search or "").strip()
    if not search:
        return query
    term = f"%{search}%"
    search_order = db.session.query(Order.customer_id).filter(
        Order.store_id == store_id,
        or_(Order.order_number.ilike(term), func.cast(Order.id, db.String).ilike(term)),
    )
    search_product = db.session.query(Order.customer_id).join(
        OrderItem, OrderItem.order_id == Order.id
    ).filter(Order.store_id == store_id, OrderItem.product_name.ilike(term))
    return query.filter(or_(
        Customer.name.ilike(term),
        Customer.phone.ilike(term),
        Customer.alternative_phone.ilike(term),
        Customer.email.ilike(term),
        func.cast(Customer.id, db.String).ilike(term),
        Customer.id.in_(search_order),
        Customer.id.in_(search_product),
    ))


@customer_bp.route("/", methods=["GET", "POST"])
@jwt_required()
def customer_dashboard():
    store = _store()
    if not store:
        return _error("Store not found", 404)
    if request.method == "POST":
        data = request.get_json(silent=True)
        if not isinstance(data, dict):
            return _error("A JSON customer object is required")
        try:
            name = _text(data, "name", 150, required=True)
            phone = _phone(data.get("phone"), required=True)
            email = _email(data.get("email"))
            duplicate = Customer.query.filter_by(
                store_id=store.id, phone=phone, is_active=True
            ).first()
            if duplicate:
                return _error(
                    "A customer with this phone number already exists",
                    409,
                    existing_customer_id=duplicate.id,
                )
            customer = Customer(
                store_id=store.id,
                name=name,
                phone=phone,
                alternative_phone=_phone(data.get("alternative_phone")),
                email=email,
                notes=_text(data, "notes", 10000),
                address=_text(data, "address", 2000),
                city=_text(data, "city", 100),
                state=_text(data, "state", 100),
                pincode=_text(data, "pincode", 10),
                order_updates_opt_out=data.get("order_updates_opt_out", False),
            )
            if not isinstance(customer.order_updates_opt_out, bool):
                raise ValueError("order_updates_opt_out must be true or false")
            db.session.add(customer)
            db.session.flush()
            address_data = data.get("delivery_address")
            if address_data:
                _address_from_payload(customer, address_data)
            db.session.commit()
        except ValueError as exc:
            db.session.rollback()
            return _error(str(exc))
        except IntegrityError:
            db.session.rollback()
            duplicate = Customer.query.filter_by(store_id=store.id, phone=phone).first()
            return _error(
                "A customer with this phone number already exists",
                409,
                existing_customer_id=duplicate.id if duplicate else None,
            )
        return jsonify(
            message="Customer created",
            customer=_customer_json(customer),
        ), 201

    try:
        page = _integer(request.args.get("page", 1), "page", minimum=1, maximum=1_000_000)
        per_page = _integer(request.args.get("per_page", 25), "per_page", minimum=1, maximum=100)
        inactive_days = _inactivity_days(request.args.get("inactive_days", 90))
        period_start, period_end = _period(
            request.args.get("period", "month"),
            request.args.get("start_date"),
            request.args.get("end_date"),
        )
    except ValueError as exc:
        return _error(str(exc))

    query, aggregate = _customer_query(store.id)
    query = _apply_customer_search(query, store.id, request.args.get("search"))
    for field in ("city", "state"):
        value = (request.args.get(field) or "").strip()
        if value:
            query = query.filter(getattr(Customer, field).ilike(f"%{value}%"))
    query, _created_range = _date_filter(query, Customer.created_at)

    customer_type = request.args.get("type", "").lower()
    now = datetime.now(timezone.utc)
    last_purchase = aggregate.c.last_purchase
    completed_count = func.coalesce(aggregate.c.completed_orders, 0)
    if customer_type == "repeat":
        query = query.filter(completed_count > 1)
    elif customer_type == "new":
        query = query.filter(
            completed_count <= 1,
            or_(
                last_purchase.is_(None),
                last_purchase >= now - timedelta(days=inactive_days),
            ),
        )
    elif customer_type == "inactive":
        cutoff = now - timedelta(days=inactive_days)
        query = query.filter(last_purchase.isnot(None), last_purchase < cutoff)
    elif customer_type == "pending":
        query = query.filter(func.coalesce(aggregate.c.pending_amount, 0) > 0)
    elif customer_type == "top":
        query = query.filter(completed_count > 0)
    elif customer_type == "recent":
        query = query.filter(Customer.created_at >= now - timedelta(days=30))
    elif customer_type not in ("", "all"):
        return _error("Unsupported customer type filter")

    minimum_orders = request.args.get("min_orders")
    maximum_orders = request.args.get("max_orders")
    try:
        if minimum_orders:
            query = query.filter(func.coalesce(aggregate.c.order_count, 0) >= _integer(minimum_orders, "min_orders", 0, 1_000_000))
        if maximum_orders:
            query = query.filter(func.coalesce(aggregate.c.order_count, 0) <= _integer(maximum_orders, "max_orders", 0, 1_000_000))
        min_value = request.args.get("min_purchase_value")
        max_value = request.args.get("max_purchase_value")
        if min_value:
            query = query.filter(func.coalesce(aggregate.c.purchase_value, 0) >= Decimal(min_value))
        if max_value:
            query = query.filter(func.coalesce(aggregate.c.purchase_value, 0) <= Decimal(max_value))
    except (ValueError, ArithmeticError):
        return _error("Order and purchase value filters must be valid non-negative values")

    sort = request.args.get("sort", "recently_added")
    sort_columns = {
        "recently_added": Customer.created_at.desc(),
        "oldest": Customer.created_at.asc(),
        "highest_purchase": func.coalesce(aggregate.c.purchase_value, 0).desc(),
        "lowest_purchase": func.coalesce(aggregate.c.purchase_value, 0).asc(),
        "most_orders": func.coalesce(aggregate.c.order_count, 0).desc(),
        "least_orders": func.coalesce(aggregate.c.order_count, 0).asc(),
        "recently_purchased": aggregate.c.last_purchase.desc(),
        "longest_inactive": aggregate.c.last_purchase.asc(),
        "highest_pending": func.coalesce(aggregate.c.pending_amount, 0).desc(),
    }
    if sort not in sort_columns:
        return _error("Unsupported customer sort option")
    total = query.count()
    customers = query.order_by(sort_columns[sort], Customer.id).offset(
        (page - 1) * per_page
    ).limit(per_page).all()
    aggregates = {
        row.customer_id: row
        for row in db.session.query(aggregate).filter(
            aggregate.c.customer_id.in_([customer.id for customer in customers] or [-1])
        ).all()
    }
    rows = [
        _customer_json(customer, aggregates.get(customer.id), inactive_days)
        for customer in customers
    ]
    return jsonify(
        customers=rows,
        pagination={
            "page": page,
            "per_page": per_page,
            "total": total,
            "pages": (total + per_page - 1) // per_page,
        },
        insights=_insights(store.id, period_start, period_end, inactive_days),
    )


def _insights(store_id, start, end, inactive_days):
    customer_query = Customer.query.filter_by(store_id=store_id, is_active=True)
    total = customer_query.count()
    new_count = customer_query.filter(
        Customer.created_at >= start,
        Customer.created_at < end,
    ).count()
    aggregate = _order_aggregate(store_id)
    active_customer_ids = select(Customer.id).filter_by(
        store_id=store_id,
        is_active=True,
    )
    rows = db.session.query(
        aggregate.c.customer_id,
        aggregate.c.order_count,
        aggregate.c.completed_orders,
        aggregate.c.purchase_value,
        aggregate.c.pending_amount,
        aggregate.c.pending_order_count,
        aggregate.c.last_purchase,
        aggregate.c.last_order,
    ).filter(aggregate.c.customer_id.in_(active_customer_ids)).all()
    repeat_ids = {
        row.customer_id for row in rows if int(row.completed_orders or 0) > 1
    }
    pending_rows = [row for row in rows if Decimal(row.pending_amount or 0) > 0]
    pending_amount = sum((Decimal(row.pending_amount or 0) for row in pending_rows), Decimal(0))
    completed_rows = [row for row in rows if int(row.completed_orders or 0) > 0]
    top_value = sorted(completed_rows, key=lambda row: Decimal(row.purchase_value or 0), reverse=True)
    top_count = sorted(completed_rows, key=lambda row: int(row.completed_orders or 0), reverse=True)
    featured_ids = {
        row.customer_id for row in top_value[:5] + top_count[:5]
    }
    customers = {
        customer.id: customer
        for customer in Customer.query.filter(
            Customer.store_id == store_id,
            Customer.is_active.is_(True),
            Customer.id.in_(featured_ids or [-1]),
        ).all()
    }
    newest = customer_query.order_by(Customer.created_at.desc()).first()
    inactive_cutoff = datetime.now(timezone.utc) - timedelta(days=inactive_days)
    inactive_count = sum(
        1 for row in rows
        if row.last_purchase is not None
        and (row.last_purchase.replace(tzinfo=timezone.utc) if row.last_purchase.tzinfo is None else row.last_purchase) < inactive_cutoff
    )

    def top_entry(row):
        customer = customers.get(row.customer_id)
        if not customer:
            return None
        return {
            "id": customer.id,
            "name": customer.name,
            "phone": customer.phone,
            "email": customer.email,
            "purchase_value": str(Decimal(row.purchase_value or 0)),
            "completed_orders": int(row.completed_orders or 0),
        }

    return {
        "period": {"start": start.date().isoformat(), "end": (end - timedelta(days=1)).date().isoformat()},
        "lifetime_customers": total,
        "new_customers": new_count,
        "repeat_customers": len(repeat_ids),
        "repeat_percentage": round((len(repeat_ids) / total * 100), 1) if total else 0,
        "pending_payment_amount_estimate": str(pending_amount),
        "customers_with_pending_payments": len(pending_rows),
        "inactive_customers": inactive_count,
        "inactive_days": inactive_days,
        "top_by_purchase": [item for item in (top_entry(row) for row in top_value[:5]) if item],
        "top_by_orders": [item for item in (top_entry(row) for row in top_count[:5]) if item],
        "highest_spending_customer": top_entry(top_value[0]) if top_value else None,
        "most_frequent_customer": top_entry(top_count[0]) if top_count else None,
        "most_recently_added": {
            "id": newest.id,
            "name": newest.name,
            "phone": newest.phone,
            "email": newest.email,
            "created_at": newest.created_at.isoformat() if newest.created_at else None,
        } if newest else None,
    }


@customer_bp.route("/pincode/<string:pincode>", methods=["GET"])
@jwt_required()
def customer_pincode_lookup(pincode):
    if not _store():
        return _error("Store not found", 404)
    try:
        location = lookup_pincode_location(pincode)
    except ValueError as exc:
        return _error(str(exc))
    except ProviderIntegrationUnavailable as exc:
        return _error(str(exc), 503)
    return jsonify(location=location)


@customer_bp.route("/insights", methods=["GET"])
@jwt_required()
def customer_insights():
    store = _store()
    if not store:
        return _error("Store not found", 404)
    try:
        start, end = _period(
            request.args.get("period", "month"),
            request.args.get("start_date"),
            request.args.get("end_date"),
        )
        days = _inactivity_days(request.args.get("inactive_days", 90))
    except ValueError as exc:
        return _error(str(exc))
    return jsonify(insights=_insights(store.id, start, end, days))


@customer_bp.route("/<int:customer_id>", methods=["GET", "PATCH", "DELETE"])
@jwt_required()
def customer_detail(customer_id):
    store = _store()
    if not store:
        return _error("Store not found", 404)
    customer = Customer.query.options(
        selectinload(Customer.addresses),
        selectinload(Customer.customer_notes),
    ).filter_by(id=customer_id, store_id=store.id, is_active=True).first()
    if not customer:
        return _error("Customer not found", 404)
    if request.method == "DELETE":
        customer.is_active = False
        db.session.commit()
        return jsonify(message="Customer archived. Existing orders are preserved.")
    if request.method == "PATCH":
        data = request.get_json(silent=True)
        if not isinstance(data, dict):
            return _error("A JSON customer object is required")
        try:
            if "name" in data:
                customer.name = _text(data, "name", 150, required=True)
            if "phone" in data:
                phone = _phone(data["phone"], required=True)
                duplicate = Customer.query.filter(
                    Customer.store_id == store.id,
                    Customer.phone == phone,
                    Customer.id != customer.id,
                    Customer.is_active.is_(True),
                ).first()
                if duplicate:
                    return _error(
                        "A customer with this phone number already exists",
                        409,
                        existing_customer_id=duplicate.id,
                    )
                customer.phone = phone
            if "alternative_phone" in data:
                customer.alternative_phone = _phone(data["alternative_phone"])
            if "email" in data:
                customer.email = _email(data["email"])
            if "notes" in data:
                customer.notes = _text(data, "notes", 10000)
            if "order_updates_opt_out" in data:
                if not isinstance(data["order_updates_opt_out"], bool):
                    raise ValueError("order_updates_opt_out must be true or false")
                customer.order_updates_opt_out = data["order_updates_opt_out"]
            if "address" in data:
                customer.address = _text(data, "address", 2000)
            for key, limit in (("city", 100), ("state", 100), ("pincode", 10)):
                if key in data:
                    setattr(customer, key, _text(data, key, limit))
            db.session.commit()
        except ValueError as exc:
            db.session.rollback()
            return _error(str(exc))
        except IntegrityError:
            db.session.rollback()
            return _error("A customer with this phone number already exists", 409)
        return jsonify(message="Customer updated", customer=_customer_json(customer))

    aggregate = _order_aggregate(store.id)
    order_metrics = db.session.query(aggregate).filter(
        aggregate.c.customer_id == customer.id
    ).first()
    result = _customer_json(customer, order_metrics)
    orders = Order.query.options(
        selectinload(Order.items),
        selectinload(Order.shipments),
    ).filter_by(
        store_id=store.id,
        customer_id=customer.id,
    ).order_by(Order.created_at.desc(), Order.id.desc()).limit(500).all()
    result["orders"] = [{
        "id": order.id,
        "order_number": order.order_number,
        "date": order.created_at.isoformat() if order.created_at else None,
        "status": order.status,
        "payment_status": order.payment_status,
        "payment_method": order.payment_method,
        "total_amount": str(order.total_amount or 0),
        "currency": order.currency,
        "paid_amount": None,
        "pending_amount_estimate": (
            str(order.total_amount or 0)
            if (order.payment_status or "").lower() in UNPAID_STATUSES
            and (order.status or "").lower() not in TERMINAL_ORDER_STATUSES
            else None
        ),
        "items": [{
            "product_name": item.product_name,
            "sku": item.sku,
            "quantity": item.quantity,
            "unit_price": str(item.unit_price),
            "line_total": str(item.line_total),
        } for item in order.items],
        "shipping": {
            "recipient": order.shipping_name,
            "phone": order.shipping_phone,
            "address": order.shipping_address,
            "city": order.shipping_city,
            "state": order.shipping_state,
            "pincode": order.shipping_pincode,
        },
        "shipments": [{
            "courier": shipment.courier_name,
            "tracking_number": shipment.tracking_number,
            "tracking_status": shipment.tracking_status,
            "tracking_url": shipment.tracking_url,
        } for shipment in order.shipments],
    } for order in orders]
    result["customer_notes"] = [{
        "id": note.id,
        "note": note.note,
        "created_at": note.created_at.isoformat(),
        "updated_at": note.updated_at.isoformat(),
    } for note in customer.customer_notes]
    result["payment_history_available"] = False
    result["returns_history_available"] = False
    result["communication_history_available"] = False
    result["message"] = (
        "The current order schema does not record payment transactions, returns, "
        "or customer communication events. Outstanding estimates include unpaid "
        "order totals only; partial-payment balances cannot be calculated."
    )
    return jsonify(customer=result)


@customer_bp.route("/<int:customer_id>/addresses", methods=["POST"])
@jwt_required()
def add_customer_address(customer_id):
    store = _store()
    if not store:
        return _error("Store not found", 404)
    customer = Customer.query.filter_by(
        id=customer_id, store_id=store.id, is_active=True
    ).first()
    if not customer:
        return _error("Customer not found", 404)
    try:
        address = _address_from_payload(customer, request.get_json(silent=True))
        db.session.commit()
    except ValueError as exc:
        db.session.rollback()
        return _error(str(exc))
    return jsonify(address=_address_json(address)), 201


@customer_bp.route(
    "/<int:customer_id>/addresses/<int:address_id>",
    methods=["PATCH", "DELETE"],
)
@jwt_required()
def customer_address(customer_id, address_id):
    store = _store()
    if not store:
        return _error("Store not found", 404)
    customer = Customer.query.filter_by(
        id=customer_id, store_id=store.id, is_active=True
    ).first()
    if not customer:
        return _error("Customer not found", 404)
    address = CustomerAddress.query.filter_by(
        id=address_id, customer_id=customer.id
    ).first()
    if not address:
        return _error("Address not found", 404)
    if request.method == "DELETE":
        was_default = address.is_default
        db.session.delete(address)
        db.session.flush()
        if was_default:
            replacement = CustomerAddress.query.filter_by(
                customer_id=customer.id
            ).order_by(CustomerAddress.id).first()
            if replacement:
                replacement.is_default = True
                customer.address = ", ".join(filter(None, [
                    replacement.address_line, replacement.locality, replacement.city,
                    replacement.state, replacement.pincode, replacement.country,
                ]))
                customer.city, customer.state, customer.pincode = (
                    replacement.city, replacement.state, replacement.pincode
                )
            else:
                customer.address = None
                customer.city = customer.state = customer.pincode = None
        db.session.commit()
        return jsonify(message="Address deleted. Existing order delivery snapshots were not changed.")
    try:
        address = _address_from_payload(
            customer,
            request.get_json(silent=True),
            existing=address,
        )
        db.session.commit()
    except ValueError as exc:
        db.session.rollback()
        return _error(str(exc))
    return jsonify(address=_address_json(address))


@customer_bp.route("/<int:customer_id>/notes", methods=["POST"])
@jwt_required()
def add_customer_note(customer_id):
    store = _store()
    if not store:
        return _error("Store not found", 404)
    customer = Customer.query.filter_by(
        id=customer_id, store_id=store.id, is_active=True
    ).first()
    if not customer:
        return _error("Customer not found", 404)
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return _error("A JSON note object is required")
    try:
        note_text = _text(data, "note", 10000, required=True)
        note = CustomerNote(customer_id=customer.id, created_by=int(get_jwt_identity()), note=note_text)
        db.session.add(note)
        db.session.commit()
    except ValueError as exc:
        db.session.rollback()
        return _error(str(exc))
    return jsonify(note={
        "id": note.id, "note": note.note,
        "created_at": note.created_at.isoformat(),
        "updated_at": note.updated_at.isoformat(),
    }), 201


@customer_bp.route(
    "/<int:customer_id>/notes/<int:note_id>",
    methods=["PATCH", "DELETE"],
)
@jwt_required()
def customer_note(customer_id, note_id):
    store = _store()
    if not store:
        return _error("Store not found", 404)
    customer = Customer.query.filter_by(
        id=customer_id, store_id=store.id, is_active=True
    ).first()
    if not customer:
        return _error("Customer not found", 404)
    note = CustomerNote.query.filter_by(
        id=note_id, customer_id=customer.id
    ).first()
    if not note:
        return _error("Customer note not found", 404)
    if request.method == "DELETE":
        db.session.delete(note)
        db.session.commit()
        return jsonify(message="Private note deleted")
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return _error("A JSON note object is required")
    try:
        note.note = _text(data, "note", 10000, required=True)
        db.session.commit()
    except ValueError as exc:
        db.session.rollback()
        return _error(str(exc))
    return jsonify(note={
        "id": note.id, "note": note.note,
        "created_at": note.created_at.isoformat(),
        "updated_at": note.updated_at.isoformat(),
    })


@customer_bp.route("/export", methods=["GET"])
@jwt_required()
def export_customers():
    store = _store()
    if not store:
        return _error("Store not found", 404)
    query = Customer.query.options(
        selectinload(Customer.addresses)
    ).filter_by(store_id=store.id, is_active=True)
    try:
        query, created_range = _date_filter(query, Customer.created_at)
    except ValueError as exc:
        return _error(str(exc))
    query = _apply_customer_search(query, store.id, request.args.get("search"))
    for field in ("city", "state"):
        value = (request.args.get(field) or "").strip()
        if value:
            query = query.filter(getattr(Customer, field).ilike(f"%{value}%"))
    customer_type = request.args.get("type", "").lower()
    if customer_type not in ("", "all", "new", "repeat", "inactive", "pending", "top", "recent"):
        return _error("Unsupported customer type filter")
    customers = query.order_by(Customer.created_at.desc()).limit(10000).all()
    aggregates_query = _order_aggregate(store.id)
    aggregates = {
        row.customer_id: row for row in db.session.query(aggregates_query).filter(
            aggregates_query.c.customer_id.in_([customer.id for customer in customers] or [-1])
        ).all()
    }
    inactive_days = request.args.get("inactive_days", 90)
    try:
        inactive_days = _inactivity_days(inactive_days)
    except ValueError as exc:
        return _error(str(exc))
    filtered = []
    for customer in customers:
        row = _customer_json(customer, aggregates.get(customer.id), inactive_days)
        if customer_type and customer_type not in ("all", row["customer_type"].lower()):
            if customer_type == "pending" and Decimal(row["pending_amount"]) > 0:
                pass
            elif customer_type == "recent" and customer.created_at >= datetime.now(timezone.utc) - timedelta(days=30):
                pass
            elif customer_type == "top" and row["completed_orders"] > 0:
                pass
            else:
                continue
        if customer_type == "pending" and Decimal(row["pending_amount"]) <= 0:
            continue
        if customer_type == "recent" and customer.created_at < datetime.now(timezone.utc) - timedelta(days=30):
            continue
        if customer_type == "top" and row["completed_orders"] == 0:
            continue
        filtered.append((customer, row))
    format_type = request.args.get("format", "csv").lower()
    if format_type == "csv":
        headings = [
            "Customer ID", "Name", "Phone", "Alternative Phone", "Email",
            "Customer Since", "Total Orders", "Completed Orders", "Total Purchase Value",
            "Pending Amount Estimate", "Last Purchase", "Customer Type",
        ]
        return _csv_response(
            "customers.csv",
            headings,
            [[
                row["customer_id"], row["name"], row["phone"], row["alternative_phone"],
                row["email"], row["created_at"], row["order_count"], row["completed_orders"],
                row["purchase_value"], row["pending_amount"], row["last_purchase_at"],
                row["customer_type"],
            ] for _, row in filtered],
        )
    if format_type != "xlsx":
        return _error("format must be csv or xlsx")
    try:
        from openpyxl import Workbook
    except ImportError:
        return _error("XLSX support is unavailable; install the openpyxl dependency", 503)
    workbook = Workbook()
    summary = workbook.active
    summary.title = "Customer Summary"
    summary.append([
        "Customer ID", "Name", "Phone", "Alternative Phone", "Email",
        "Customer Since", "Total Orders", "Completed Orders", "Total Purchase Value",
        "Pending Amount Estimate", "Last Purchase", "Customer Type",
    ])
    address_sheet = workbook.create_sheet("Customer Addresses")
    address_sheet.append([
        "Customer ID", "Customer Name", "Label", "Recipient", "Phone",
        "Address", "City", "State", "PIN Code", "Default",
    ])
    order_sheet = workbook.create_sheet("Order History")
    order_sheet.append([
        "Customer ID", "Order ID", "Order Date", "Products", "Quantity",
        "Order Total", "Payment Status", "Order Status",
    ])
    ids = [customer.id for customer, _ in filtered]
    orders = Order.query.options(selectinload(Order.items)).filter(
        Order.store_id == store.id,
        Order.customer_id.in_(ids or [-1]),
    ).order_by(Order.created_at.desc()).all()
    by_id = {customer.id: customer for customer, _ in filtered}
    for customer, row in filtered:
        summary.append([
            row["customer_id"], row["name"], row["phone"], row["alternative_phone"],
            row["email"], row["created_at"], row["order_count"], row["completed_orders"],
            row["purchase_value"], row["pending_amount"], row["last_purchase_at"],
            row["customer_type"],
        ])
        for address in customer.addresses:
            address_sheet.append([
                row["customer_id"], row["name"], address.label, address.recipient_name,
                address.phone, address.address_line, address.city, address.state,
                address.pincode, address.is_default,
            ])
    for order in orders:
        customer = by_id.get(order.customer_id)
        if not customer:
            continue
        order_sheet.append([
            f"CUS-{customer.id:06d}", order.order_number,
            order.created_at.isoformat() if order.created_at else "",
            ", ".join(item.product_name for item in order.items),
            sum(item.quantity for item in order.items), str(order.total_amount or 0),
            order.payment_status, order.status,
        ])
    info = workbook.create_sheet("Export Information")
    info.append(["Store Name", store.name])
    info.append(["Export Date", datetime.now(timezone.utc).isoformat()])
    info.append(["Exported By Seller ID", store.seller_id])
    info.append(["Customer Creation Date Filter", created_range])
    info.append(["Customer Type Filter", customer_type or "all"])
    info.append(["Customers Exported", len(filtered)])
    for sheet in workbook.worksheets:
        for row in sheet.iter_rows():
            for cell in row:
                cell.value = _xlsx_safe(cell.value)
    output = io.BytesIO()
    workbook.save(output)
    response = make_response(output.getvalue())
    response.headers["Content-Type"] = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    response.headers["Content-Disposition"] = 'attachment; filename="customers.xlsx"'
    return response
