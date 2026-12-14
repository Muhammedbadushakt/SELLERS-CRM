"""Seller-scoped product, inventory, and reporting API."""
import csv
from html import escape
import io
import os
import secrets
import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from pathlib import Path

from flask import Blueprint, current_app, jsonify, make_response, request, send_from_directory
from flask_jwt_extended import get_jwt_identity, jwt_required
from sqlalchemy import func, or_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import selectinload
from werkzeug.utils import secure_filename

from app.extensions import db
from app.models import (
    Category,
    Order,
    OrderItem,
    Product,
    ProductVariation,
    Seller,
    StockMovement,
    Store,
)
from app.routes.auth import resolve_current_store, store_setup_missing
from app.services.product_suggestions import (
    ProductSuggestionUnavailable,
    recommend_product_details,
)

product_bp = Blueprint("product", __name__, url_prefix="/product")

IMPORT_COLUMNS = [
    "Product Name", "Product Category", "Selling Price", "Initial Quantity",
    "Description", "Product Cost", "Keywords", "Supplier", "Remarks",
    "Variation Name", "Variation Value", "Variation Quantity",
    "Variation Price", "Variation Cost", "Existing SKU", "Barcode",
]
SOLD_ORDER_STATUSES = ("shipped", "delivered", "completed", "fulfilled")


def _store_for_current_seller():
    try:
        seller_id = int(get_jwt_identity())
    except (TypeError, ValueError):
        return None
    if not db.session.get(Seller, seller_id):
        return None
    return resolve_current_store(seller_id)


def _error(message, status=400, **extra):
    return jsonify(error=message, **extra), status


def _setup_error(store):
    missing = store_setup_missing(store)
    if missing:
        return jsonify(
            error="Complete your store setup to continue",
            setup_required=True,
            missing_fields=missing,
        ), 428
    return None


def _integer(value, field, minimum=0, maximum=2_147_483_647):
    if isinstance(value, bool):
        raise ValueError(f"{field} must be an integer")
    try:
        result = int(value)
    except (TypeError, ValueError, OverflowError):
        raise ValueError(f"{field} must be an integer") from None
    if isinstance(value, float):
        valid = value.is_integer()
    elif isinstance(value, int):
        valid = True
    elif isinstance(value, str):
        normalized = value.strip()
        digits = normalized[1:] if normalized.startswith(("+", "-")) else normalized
        valid = bool(digits) and digits.isdigit()
    else:
        valid = False
    if not valid:
        raise ValueError(f"{field} must be an integer")
    if result < minimum or result > maximum:
        raise ValueError(f"{field} must be between {minimum} and {maximum}")
    return result


def _money(value, field, required=False):
    if value is None or value == "":
        if required:
            raise ValueError(f"{field} is required")
        return None
    try:
        amount = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        raise ValueError(f"{field} must be a valid amount") from None
    if not amount.is_finite() or amount < 0 or amount > Decimal("9999999999.99"):
        raise ValueError(f"{field} must be between 0 and 9999999999.99")
    return amount.quantize(Decimal("0.01"))


def _measurement(value, field, places, maximum):
    if value is None or value == "":
        return None
    try:
        amount = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        raise ValueError(f"{field} must be a valid number") from None
    if not amount.is_finite() or amount <= 0 or amount > Decimal(str(maximum)):
        raise ValueError(f"{field} must be greater than 0 and no more than {maximum}")
    return amount.quantize(Decimal(1).scaleb(-places), rounding=ROUND_HALF_UP)


def _shipping_measurements(data, prefix="shipping_"):
    return {
        f"{prefix}weight": _measurement(data.get(f"{prefix}weight"), f"{prefix}weight", 3, 500),
        f"{prefix}length": _measurement(data.get(f"{prefix}length"), f"{prefix}length", 2, 150),
        f"{prefix}width": _measurement(data.get(f"{prefix}width"), f"{prefix}width", 2, 150),
        f"{prefix}height": _measurement(data.get(f"{prefix}height"), f"{prefix}height", 2, 150),
    }


def _text(data, key, max_length, required=False):
    value = data.get(key)
    if value is None:
        value = ""
    if not isinstance(value, str):
        raise ValueError(f"{key} must be text")
    value = value.strip()
    if required and not value:
        raise ValueError(f"{key} is required")
    if len(value) > max_length:
        raise ValueError(f"{key} must be at most {max_length} characters")
    return value or None


def _generate_sku(store_id):
    for _ in range(10):
        sku = f"SKU-{store_id}-{secrets.token_hex(4).upper()}"
        if not _sku_exists(store_id, sku):
            return sku
    raise RuntimeError("Unable to generate a unique SKU")


def _sku_exists(store_id, sku, exclude_product_id=None):
    product_query = Product.query.filter_by(store_id=store_id, sku=sku)
    if exclude_product_id is not None:
        product_query = product_query.filter(Product.id != exclude_product_id)
    if product_query.first():
        return True
    return ProductVariation.query.join(Product).filter(
        Product.store_id == store_id,
        ProductVariation.sku == sku,
    ).first() is not None


_PRODUCT_CODE39 = {
    "0": "nnnwwnwnn", "1": "wnnwnnnnw", "2": "nnwwnnnnw", "3": "wnwwnnnnn",
    "4": "nnnwwnnnw", "5": "wnnwwnnnn", "6": "nnwwwnnnn", "7": "nnnwnnwnw",
    "8": "wnnwnnwnn", "9": "nnwwnnwnn", "A": "wnnnnwnnw", "B": "nnwnnwnnw",
    "C": "wnwnnwnnn", "D": "nnnnwwnnw", "E": "wnnnwwnnn", "F": "nnwnwwnnn",
    "G": "nnnnnwwnw", "H": "wnnnnwwnn", "I": "nnwnnwwnn", "J": "nnnnwwwnn",
    "K": "wnnnnnnww", "L": "nnwnnnnww", "M": "wnwnnnnwn", "N": "nnnnwnnww",
    "O": "wnnnwnnwn", "P": "nnwnwnnwn", "Q": "nnnnnnwww", "R": "wnnnnnwwn",
    "S": "nnwnnnwwn", "T": "nnnnwnwwn", "U": "wwnnnnnnw", "V": "nwwnnnnnw",
    "W": "wwwnnnnnn", "X": "nwnnwnnnw", "Y": "wwnnwnnnn", "Z": "nwwnwnnnn",
    "-": "nwnnnnwnw", ".": "wwnnnnwnn", " ": "nwwnnnwnn", "$": "nwnwnwnnn",
    "/": "nwnwnnnwn", "+": "nwnnnwnwn", "%": "nnnwnwnwn", "*": "nwnnwnwnn",
}


def _require_code39_sku(value):
    if not value or any(character.upper() not in _PRODUCT_CODE39 or character == "*" for character in value):
        raise ValueError("SKU barcodes support letters, numbers, spaces, and - . $ / + % only")
    return value


def _product_barcode_svg(value):
    encoded = "".join(ch if ch in _PRODUCT_CODE39 and ch != "*" else "-" for ch in str(value or "0").upper()) or "0"
    x, bars, module, height = 8, [], 2, 48
    for index, character in enumerate("*" + encoded + "*"):
        for element_index, width in enumerate(_PRODUCT_CODE39[character]):
            bar_width = module * (3 if width == "w" else 1)
            if element_index % 2 == 0:
                bars.append(f'<rect x="{x}" y="0" width="{bar_width}" height="{height}"/>')
            x += bar_width
        if index < len(encoded) + 1:
            x += module
    return f'<svg class="product-barcode-svg" role="img" aria-label="Scannable Code 39 barcode {escape(encoded)}" viewBox="0 0 {x + 8} 52" xmlns="http://www.w3.org/2000/svg"><rect width="100%" height="100%" fill="white"/><g fill="#111">{"".join(bars)}</g></svg>'


def _backfill_product_barcodes(store_id, products=None):
    products = products if products is not None else Product.query.options(
        selectinload(Product.variations)
    ).filter_by(store_id=store_id, is_active=True).all()
    changed = False
    for product in products:
        if product.barcode != product.sku:
            product.barcode = product.sku
            changed = True
        for variation in product.variations:
            if variation.is_active and variation.barcode != variation.sku:
                variation.barcode = variation.sku
                changed = True
    if changed:
        db.session.commit()


def _category_for_store(store_id, category_id):
    if category_id in (None, ""):
        return None
    category_id = _integer(category_id, "category_id", minimum=1)
    category = Category.query.filter_by(
        id=category_id, store_id=store_id, is_active=True
    ).first()
    if not category:
        raise ValueError("category_id must identify an active category in your store")
    return category


def _stock_target(product, variation_id=None):
    if variation_id is None:
        if product.variations:
            raise ValueError("Select a variation for this product")
        return product
    variation_id = _integer(variation_id, "variation_id", minimum=1)
    variation = next(
        (item for item in product.variations if item.id == variation_id and item.is_active),
        None,
    )
    if not variation:
        raise ValueError("Variation not found for this product")
    return variation


def _available(item):
    return max(
        0,
        item.stock_quantity - item.reserved_quantity - item.damaged_quantity
        - item.missing_quantity - item.pending_inspection_quantity,
    )


def _stock_totals(product):
    items = [v for v in product.variations if v.is_active] if product.variations else [product]
    return {
        "physical": sum(item.stock_quantity for item in items),
        "reserved": sum(item.reserved_quantity for item in items),
        "damaged": sum(item.damaged_quantity for item in items),
        "missing": sum(item.missing_quantity for item in items),
        "pending_inspection": sum(item.pending_inspection_quantity for item in items),
        "available": sum(_available(item) for item in items),
    }


def _stock_status(product, totals=None):
    totals = totals or _stock_totals(product)
    if totals["available"] == 0:
        if totals["pending_inspection"]:
            return "Needs Inspection"
        return "Out of Stock"
    if any(
        0 < _available(item) < (item.low_stock_alert or 0)
        for item in (product.variations if product.variations else [product])
        if item.is_active
    ):
        return "Low Stock"
    return "In Stock"


def _product_json(product, last_sale=None, units_sold=0):
    totals = _stock_totals(product)
    return {
        "id": product.id,
        "name": product.name,
        "sku": product.sku,
        "barcode": product.sku,
        "description": product.description,
        "image_url": product.image_url,
        "product_type": product.product_type,
        "shipping_weight": str(product.shipping_weight) if product.shipping_weight is not None else None,
        "shipping_length": str(product.shipping_length) if product.shipping_length is not None else None,
        "shipping_width": str(product.shipping_width) if product.shipping_width is not None else None,
        "shipping_height": str(product.shipping_height) if product.shipping_height is not None else None,
        "category": (
            {
                "id": product.category.id,
                "name": product.category.name,
            }
            if product.category else None
        ),
        "selling_price": str(product.selling_price),
        "cost_price": str(product.cost_price) if product.cost_price is not None else None,
        "additional_costs": (
            str(product.additional_costs) if product.additional_costs is not None else None
        ),
        "currency": product.currency,
        "keywords": product.keywords,
        "remarks": product.remarks,
        "supplier_name": product.supplier_name,
        "supplier_contact": product.supplier_contact,
        "stock": totals,
        "low_stock_alert": product.low_stock_alert,
        "stock_status": _stock_status(product, totals),
        "variation_count": sum(1 for v in product.variations if v.is_active),
        "variations": [_variation_json(v) for v in product.variations if v.is_active],
        "units_sold": units_sold,
        "last_sale_at": last_sale.isoformat() if last_sale else None,
        "is_active": product.is_active,
        "created_at": product.created_at.isoformat() if product.created_at else None,
        "updated_at": product.updated_at.isoformat() if product.updated_at else None,
    }


def _variation_json(variation):
    return {
        "id": variation.id,
        "name": variation.name,
        "value": variation.value,
        "sku": variation.sku,
        "barcode": variation.sku,
        "selling_price": (
            str(variation.selling_price) if variation.selling_price is not None else None
        ),
        "cost_price": str(variation.cost_price) if variation.cost_price is not None else None,
        "stock": {
            "physical": variation.stock_quantity,
            "available": _available(variation),
            "reserved": variation.reserved_quantity,
            "damaged": variation.damaged_quantity,
            "missing": variation.missing_quantity,
            "pending_inspection": variation.pending_inspection_quantity,
        },
        "low_stock_alert": variation.low_stock_alert,
        "stock_status": (
            "Needs Inspection" if _available(variation) == 0 and variation.pending_inspection_quantity
            else "Out of Stock" if _available(variation) == 0
            else "Low Stock" if _available(variation) < (variation.low_stock_alert or 0)
            else "In Stock"
        ),
    }


def _get_product(store_id, product_id):
    return Product.query.options(
        selectinload(Product.variations),
        selectinload(Product.category),
    ).filter_by(id=product_id, store_id=store_id, is_active=True).with_for_update().first()


def _last_sales(store_id):
    rows = db.session.query(
        OrderItem.product_id,
        func.max(Order.created_at),
        func.sum(OrderItem.quantity),
    ).join(Order, Order.id == OrderItem.order_id).filter(
        Order.store_id == store_id,
        func.lower(Order.status).in_(SOLD_ORDER_STATUSES),
        func.lower(Order.payment_status).notin_(("cancelled", "canceled", "refunded")),
    ).group_by(OrderItem.product_id).all()
    return {
        product_id: (sold_at, int(quantity or 0))
        for product_id, sold_at, quantity in rows
        if product_id is not None
    }


def _summary(store_id, dead_stock_days=90):
    products = Product.query.options(
        selectinload(Product.variations)
    ).filter_by(store_id=store_id, is_active=True).all()
    sales = _last_sales(store_id)
    now = datetime.now(timezone.utc)
    cutoff = now - timedelta(days=dead_stock_days)
    totals = {
        "total_products": len(products),
        "total_variations": 0,
        "physical_stock": 0,
        "available_stock": 0,
        "reserved_stock": 0,
        "damaged_stock": 0,
        "missing_stock": 0,
        "pending_inspection_stock": 0,
        "low_stock_products": 0,
        "out_of_stock_products": 0,
        "dead_stock_products": 0,
    }
    for product in products:
        product_totals = _stock_totals(product)
        totals["total_variations"] += sum(1 for v in product.variations if v.is_active)
        totals["physical_stock"] += product_totals["physical"]
        totals["available_stock"] += product_totals["available"]
        totals["reserved_stock"] += product_totals["reserved"]
        totals["damaged_stock"] += product_totals["damaged"]
        totals["missing_stock"] += product_totals["missing"]
        totals["pending_inspection_stock"] += product_totals["pending_inspection"]
        status = _stock_status(product, product_totals)
        if status == "Out of Stock":
            totals["out_of_stock_products"] += 1
        elif status == "Low Stock":
            totals["low_stock_products"] += 1
        last_sale = sales.get(product.id, (None, 0))[0]
        if product.created_at and product.created_at.replace(tzinfo=timezone.utc) <= cutoff and (
            last_sale is None or last_sale.replace(tzinfo=timezone.utc) <= cutoff
        ):
            totals["dead_stock_products"] += 1
    return totals


def _safe_spreadsheet_cell(value):
    if isinstance(value, str) and value.startswith(("=", "+", "-", "@")):
        return "'" + value
    return value


def _make_csv(filename, headings, rows, metadata=None):
    output = io.StringIO()
    writer = csv.writer(output)
    if metadata:
        for key, value in metadata.items():
            writer.writerow([key, value])
        writer.writerow([])
    writer.writerow([_safe_spreadsheet_cell(value) for value in headings])
    writer.writerows([
        [_safe_spreadsheet_cell(value) for value in row]
        for row in rows
    ])
    response = make_response("\ufeff" + output.getvalue())
    response.headers["Content-Type"] = "text/csv; charset=utf-8"
    response.headers["Content-Disposition"] = f'attachment; filename="{filename}"'
    return response


def _make_xlsx(filename, title, store_name, headings, rows, filters=None, metadata=None):
    try:
        from openpyxl import Workbook
    except ImportError:
        return _error("XLSX support is unavailable; install the openpyxl dependency", 503)
    generated_at = datetime.now(timezone.utc).isoformat()
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Report"
    sheet.append(["Report Title", title])
    sheet.append(["Store Name", store_name])
    sheet.append(["Generated At", generated_at])
    sheet.append(["Applied Filters", filters or "None"])
    for key, value in (metadata or {}).items():
        sheet.append([key, value])
    sheet.append([])
    sheet.append([_safe_spreadsheet_cell(value) for value in headings])
    for row in rows:
        sheet.append([_safe_spreadsheet_cell(value) for value in row])
    output = io.BytesIO()
    workbook.save(output)
    response = make_response(output.getvalue())
    response.headers["Content-Type"] = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    response.headers["Content-Disposition"] = f'attachment; filename="{filename}"'
    return response


def _load_upload():
    file = request.files.get("file")
    if not file or not file.filename:
        raise ValueError("Upload a CSV or XLSX file in the 'file' field")
    filename = secure_filename(file.filename)
    extension = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    if extension not in ("csv", "xlsx"):
        raise ValueError("Only .csv and .xlsx files are supported")
    raw = file.read(10 * 1024 * 1024 + 1)
    if len(raw) > 10 * 1024 * 1024:
        raise ValueError("File must be 10 MB or smaller")
    if not raw:
        raise ValueError("The uploaded file is empty")
    if extension == "csv":
        try:
            content = raw.decode("utf-8-sig")
        except UnicodeDecodeError:
            raise ValueError("CSV file must use UTF-8 encoding") from None
        reader = csv.DictReader(io.StringIO(content))
        if not reader.fieldnames:
            raise ValueError("The CSV file must include a header row")
        return list(reader), filename
    try:
        from openpyxl import load_workbook
        workbook = load_workbook(io.BytesIO(raw), read_only=True, data_only=True)
    except (ImportError, ValueError, OSError):
        raise ValueError("The XLSX file is invalid or could not be read") from None
    sheet = workbook.active
    values = sheet.iter_rows(values_only=True)
    headers = next(values, None)
    if not headers:
        raise ValueError("The spreadsheet must include a header row")
    keys = [str(value or "").strip() for value in headers]
    rows = [
        {keys[index]: value for index, value in enumerate(row) if index < len(keys)}
        for row in values if any(value is not None for value in row)
    ]
    workbook.close()
    return rows, filename


def _normal_key(value):
    return " ".join(str(value or "").strip().casefold().replace("_", " ").split())


def _row_value(row, *names):
    normalized = {_normal_key(key): value for key, value in row.items()}
    for name in names:
        key = _normal_key(name)
        if key in normalized:
            value = normalized[key]
            return "" if value is None else str(value).strip()
    return ""


def _row_raw(row, *names):
    normalized = {_normal_key(key): value for key, value in row.items()}
    for name in names:
        key = _normal_key(name)
        if key in normalized:
            return normalized[key] if normalized[key] is not None else ""
    return ""


def _validate_import(rows, store_id):
    categories = {
        category.name.casefold(): category
        for category in Category.query.filter_by(store_id=store_id, is_active=True).all()
    }
    seen_skus = set()
    products = {}
    errors = []
    for row_number, row in enumerate(rows, start=2):
        product_name = _row_value(row, "Product Name", "name")
        category_name = _row_value(row, "Product Category", "Category", "category")
        price_raw = _row_raw(row, "Selling Price", "selling_price")
        quantity_raw = _row_raw(row, "Initial Quantity", "Quantity", "stock_quantity")
        variation_name = _row_value(row, "Variation Name", "variation_name")
        variation_value = _row_value(row, "Variation Value", "variation_value")
        sku = _row_value(row, "Existing SKU", "SKU", "sku")
        row_errors = []
        if sku:
            try:
                _require_code39_sku(sku)
            except ValueError as exc:
                row_errors.append(str(exc))
        if not product_name:
            row_errors.append("Product name is required")
        if not category_name:
            row_errors.append("Product category is required")
        category = categories.get(category_name.casefold()) if category_name else None
        if category_name and not category:
            row_errors.append(f"Category '{category_name}' does not exist in this store")
        try:
            price = _money(price_raw, "Selling Price", required=True)
        except ValueError as exc:
            row_errors.append(str(exc))
            price = None
        try:
            if quantity_raw == "":
                raise ValueError("Initial Quantity is required")
            quantity = _integer(quantity_raw, "Initial Quantity")
        except ValueError as exc:
            row_errors.append(str(exc))
            quantity = None
        if bool(variation_name) != bool(variation_value):
            row_errors.append("Variation name and value must both be provided")
        variation_quantity = None
        if variation_name and variation_value:
            try:
                variation_quantity = _integer(
                    _row_raw(row, "Variation Quantity") or quantity_raw or 0,
                    "Variation Quantity",
                )
            except ValueError as exc:
                row_errors.append(str(exc))
        for value, label, seen in ((sku, "SKU", seen_skus),):
            if value:
                if value.casefold() in seen:
                    row_errors.append(f"Duplicate {label} in uploaded file")
                elif (
                    Product.query.filter_by(store_id=store_id, **{label.lower(): value}).first()
                    or ProductVariation.query.join(Product).filter(
                        Product.store_id == store_id,
                        getattr(ProductVariation, label.lower()) == value,
                    ).first()
                ):
                    row_errors.append(f"{label} already exists in this store")
                seen.add(value.casefold())

        try:
            cost_price = _money(_row_raw(row, "Product Cost", "Cost Price"), "Product Cost")
        except ValueError as exc:
            row_errors.append(str(exc))
            cost_price = None
        variation_price = variation_cost = None
        if variation_name and variation_value:
            try:
                variation_price = _money(
                    _row_raw(row, "Variation Price"), "Variation Price"
                )
                variation_cost = _money(
                    _row_raw(row, "Variation Cost"), "Variation Cost"
                )
            except ValueError as exc:
                row_errors.append(str(exc))
        if row_errors:
            errors.append({"row": row_number, "errors": row_errors})
            continue
        group_key = product_name.casefold()
        entry = products.setdefault(group_key, {
            "name": product_name,
            "category_id": category.id,
            "selling_price": price,
            "quantity": quantity or 0,
            "sku": (sku or None) if not variation_name else None,
            "description": _row_value(row, "Description") or None,
            "cost_price": cost_price,
            "keywords": _row_value(row, "Keywords") or None,
            "supplier_name": _row_value(row, "Supplier") or None,
            "remarks": _row_value(row, "Remarks") or None,
            "variations": [],
        })
        if variation_name and variation_value:
            entry["variations"].append({
                "name": variation_name,
                "value": variation_value,
                "quantity": variation_quantity or 0,
                "sku": sku or None,
                "selling_price": variation_price,
                "cost_price": variation_cost,
            })
        elif not entry["variations"]:
            entry["quantity"] = quantity or 0
    for product in products.values():
        variation_keys = set()
        for variation in product["variations"]:
            key = (variation["name"].casefold(), variation["value"].casefold())
            if key in variation_keys:
                errors.append({
                    "row": None,
                    "errors": [f"Duplicate variation '{variation['name']}: {variation['value']}'"],
                })
                break
            variation_keys.add(key)
    return list(products.values()), errors


def _create_product(store_id, data, create_initial_movements=True):
    name = _text(data, "name", 255, required=True)
    selling_price = _money(data.get("selling_price"), "selling_price", required=True)
    cost_price = _money(data.get("cost_price"), "cost_price")
    additional_costs = _money(data.get("additional_costs"), "additional_costs")
    variations_data = data.get("variations") or []
    if not isinstance(variations_data, list):
        raise ValueError("variations must be a list")
    quantity_key = "initial_quantity" if "initial_quantity" in data else "stock_quantity"
    if quantity_key not in data and not variations_data:
        raise ValueError("initial_quantity is required")
    initial_quantity = _integer(data.get(quantity_key, 0), "initial_quantity")
    category = _category_for_store(store_id, data.get("category_id"))
    measurements = _shipping_measurements(data)
    if not category:
        raise ValueError("category_id is required")
    if variations_data and initial_quantity:
        raise ValueError("Set initial stock on variations instead of the parent product")
    sku = _text(data, "sku", 100) or _generate_sku(store_id)
    _require_code39_sku(sku)
    barcode = sku
    if _sku_exists(store_id, sku):
        raise ValueError("SKU already exists in this store")
    low_stock_alert = _integer(data.get("low_stock_alert", 5), "low_stock_alert")
    product = Product(
        store_id=store_id,
        name=name,
        sku=sku,
        barcode=barcode,
        description=_text(data, "description", 10000),
        image_url=_text(data, "image_url", 500),
        product_type=_text(data, "product_type", 50),
        **measurements,
        category_id=category.id if category else None,
        cost_price=cost_price,
        selling_price=selling_price,
        additional_costs=additional_costs,
        currency=(_text(data, "currency", 3) or "INR").upper(),
        keywords=_text(data, "keywords", 2000),
        remarks=_text(data, "remarks", 5000),
        supplier_name=_text(data, "supplier_name", 150),
        supplier_contact=_text(data, "supplier_contact", 50),
        stock_quantity=initial_quantity if not variations_data else 0,
        low_stock_alert=low_stock_alert,
    )
    if len(product.currency) != 3 or not product.currency.isalpha():
        raise ValueError("currency must be a three-letter currency code")
    db.session.add(product)
    db.session.flush()
    if variations_data:
        for item in variations_data:
            if not isinstance(item, dict):
                raise ValueError("Each variation must be an object")
            variation_name = _text(item, "name", 100, required=True)
            variation_value = _text(item, "value", 150, required=True)
            if "initial_quantity" not in item and "stock_quantity" not in item:
                raise ValueError("initial_quantity is required for every variation")
            variation_sku = _text(item, "sku", 100) or _generate_sku(store_id)
            _require_code39_sku(variation_sku)
            variation_barcode = variation_sku
            if _sku_exists(store_id, variation_sku):
                raise ValueError(f"Variation SKU '{variation_sku}' already exists")
            quantity = _integer(item.get("initial_quantity", item.get("stock_quantity")),
                                "variation initial_quantity")
            variation = ProductVariation(
                store_id=store_id,
                product=product,
                name=variation_name,
                value=variation_value,
                sku=variation_sku,
                barcode=variation_barcode,
                selling_price=_money(item.get("selling_price"), "variation selling_price"),
                cost_price=_money(item.get("cost_price"), "variation cost_price"),
                stock_quantity=quantity,
                low_stock_alert=_integer(item.get("low_stock_alert", low_stock_alert),
                                         "variation low_stock_alert"),
            )
            db.session.add(variation)
            db.session.flush()
            if create_initial_movements and quantity:
                db.session.add(StockMovement(
                    store_id=store_id,
                    product_id=product.id,
                    variation_id=variation.id,
                    movement_type="initial_stock",
                    quantity=quantity,
                    previous_quantity=0,
                    updated_quantity=quantity,
                    reason="Initial stock",
                ))
    elif create_initial_movements and initial_quantity:
        db.session.add(StockMovement(
            store_id=store_id,
            product_id=product.id,
            movement_type="initial_stock",
            quantity=initial_quantity,
            previous_quantity=0,
            updated_quantity=initial_quantity,
            reason="Initial stock",
        ))
    return product


@product_bp.route("/", methods=["GET", "POST"])
@jwt_required()
def product_dashboard():
    store = _store_for_current_seller()
    if not store:
        return _error("Store not found", 404)
    if request.method == "POST":
        setup_error = _setup_error(store)
        if setup_error:
            return setup_error
        data = request.get_json(silent=True)
        if not isinstance(data, dict):
            return _error("A JSON product object is required")
        try:
            product = _create_product(store.id, data)
            db.session.commit()
        except ValueError as exc:
            db.session.rollback()
            return _error(str(exc))
        except IntegrityError:
            db.session.rollback()
            return _error("SKU or barcode already exists in this store", 409)
        return jsonify(product=_product_json(product), message="Product created"), 201

    try:
        page = _integer(request.args.get("page", 1), "page", minimum=1)
        per_page = _integer(request.args.get("per_page", 25), "per_page", minimum=1, maximum=100)
        dead_days = _integer(request.args.get("dead_stock_days", 90), "dead_stock_days", minimum=1, maximum=3650)
    except ValueError as exc:
        return _error(str(exc))
    _backfill_product_barcodes(store.id)
    query = Product.query.options(
        selectinload(Product.variations),
        selectinload(Product.category),
    ).filter_by(store_id=store.id, is_active=True)
    search = (request.args.get("search") or "").strip()
    if search:
        term = f"%{search}%"
        query = query.outerjoin(Category).filter(or_(
            Product.name.ilike(term),
            Product.sku.ilike(term),
            Product.barcode.ilike(term),
            Product.description.ilike(term),
            Product.keywords.ilike(term),
            Category.name.ilike(term),
        ))
    category_id = request.args.get("category_id")
    if category_id:
        try:
            category_id = _integer(category_id, "category_id", minimum=1)
        except ValueError as exc:
            return _error(str(exc))
        query = query.filter(Product.category_id == category_id)
    product_type = (request.args.get("product_type") or "").strip()
    if product_type:
        query = query.filter(Product.product_type.ilike(product_type))
    supplier = (request.args.get("supplier") or "").strip()
    if supplier:
        query = query.filter(Product.supplier_name.ilike(f"%{supplier}%"))
    has_variations = request.args.get("has_variations")
    if has_variations in ("true", "1"):
        query = query.filter(Product.variations.any(ProductVariation.is_active.is_(True)))
    elif has_variations in ("false", "0"):
        query = query.filter(~Product.variations.any(ProductVariation.is_active.is_(True)))
    if request.args.get("recently_added", "").lower() in ("1", "true", "yes"):
        query = query.filter(Product.created_at >= datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(days=30))
    products = query.order_by(Product.created_at.desc(), Product.id.desc()).all()
    sales = _last_sales(store.id)
    records = [
        _product_json(product, *(sales.get(product.id, (None, 0))))
        for product in products
    ]
    status_filter = (request.args.get("status") or "").strip().casefold()
    if status_filter == "low_stock":
        records = [row for row in records if row["stock_status"] == "Low Stock"]
    elif status_filter in ("out_of_stock", "out of stock"):
        records = [row for row in records if row["stock_status"] == "Out of Stock"]
    elif status_filter == "dead_stock":
        cutoff = datetime.now(timezone.utc) - timedelta(days=dead_days)
        records = [
            row for row in records
            if row["created_at"] and datetime.fromisoformat(row["created_at"]).replace(tzinfo=timezone.utc) <= cutoff
            and (
                not row["last_sale_at"]
                or datetime.fromisoformat(row["last_sale_at"]).replace(tzinfo=timezone.utc) <= cutoff
            )
        ]
    elif status_filter in ("in_stock", "in stock"):
        records = [row for row in records if row["stock_status"] == "In Stock"]
    elif status_filter and status_filter != "all":
        return _error("Unsupported stock status filter")
    stock_metric = request.args.get("stock_metric")
    if stock_metric:
        if stock_metric not in ("physical", "available", "reserved"):
            return _error("Unsupported stock metric filter")
        records = [row for row in records if row["stock"][stock_metric] > 0]
    if request.args.get("sort") == "lowest_stock":
        records.sort(key=lambda row: row["stock"]["available"])
    elif request.args.get("sort") == "highest_selling":
        records.sort(key=lambda row: row["units_sold"], reverse=True)
    elif request.args.get("sort") == "lowest_selling":
        records.sort(key=lambda row: row["units_sold"])
    elif request.args.get("sort") == "dead_stock":
        records.sort(key=lambda row: row["last_sale_at"] or row["created_at"] or "")
    elif request.args.get("sort") == "highest_stock":
        records.sort(key=lambda row: row["stock"]["available"], reverse=True)
    elif request.args.get("sort") not in (None, "", "recently_added"):
        return _error("Unsupported sort option")
    total = len(records)
    start = (page - 1) * per_page
    return jsonify(
        products=records[start:start + per_page],
        pagination={"page": page, "per_page": per_page, "total": total,
                    "pages": (total + per_page - 1) // per_page},
        summary=_summary(store.id, dead_days),
    )


@product_bp.route("/categories", methods=["GET", "POST"])
@jwt_required()
def product_categories():
    store = _store_for_current_seller()
    if not store:
        return _error("Store not found", 404)
    if request.method == "POST":
        setup_error = _setup_error(store)
        if setup_error:
            return setup_error
        data = request.get_json(silent=True)
        if not isinstance(data, dict):
            return _error("A JSON category object is required")
        try:
            name = _text(data, "name", 100, required=True)
            category = Category(store_id=store.id, name=name,
                                description=_text(data, "description", 2000))
            db.session.add(category)
            db.session.commit()
        except ValueError as exc:
            db.session.rollback()
            return _error(str(exc))
        except IntegrityError:
            db.session.rollback()
            return _error("Category already exists in this store", 409)
        return jsonify(category={"id": category.id, "name": category.name,
                                 "description": category.description}), 201
    categories = Category.query.filter_by(
        store_id=store.id, is_active=True
    ).order_by(Category.name).all()
    return jsonify(categories=[
        {
            "id": item.id,
            "name": item.name,
            "description": item.description,
        }
        for item in categories
    ])


@product_bp.route("/suggestions", methods=["POST"])
@jwt_required()
def product_suggestions():
    store = _store_for_current_seller()
    if not store:
        return _error("Store not found", 404)
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return _error("A JSON product suggestion request is required")
    try:
        name = _text(data, "name", 255, required=True)
        category = _category_for_store(store.id, data.get("category_id"))
        categories = Category.query.filter_by(
            store_id=store.id, is_active=True,
        ).order_by(Category.name).all()
        category_context = category.name if category else None
        suggestions = recommend_product_details(
            name,
            categories,
            category_context=category_context,
        )
    except ValueError as exc:
        return _error(str(exc))
    except ProductSuggestionUnavailable as exc:
        return _error(str(exc), 503)
    return jsonify(suggestions=suggestions)


ALLOWED_PRODUCT_IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp", ".gif"}
ALLOWED_PRODUCT_IMAGE_MIME = {
    "image/jpeg",
    "image/png",
    "image/webp",
    "image/gif",
}


def _product_upload_root():
    root = Path(current_app.config["PRODUCT_UPLOAD_FOLDER"]).resolve()
    root.mkdir(parents=True, exist_ok=True)
    return root


def _store_upload_dir(store_id):
    path = _product_upload_root() / str(store_id)
    path.mkdir(parents=True, exist_ok=True)
    return path


@product_bp.route("/image", methods=["POST"])
@jwt_required()
def upload_product_image():
    store = _store_for_current_seller()
    if not store:
        return _error("Store not found", 404)
    setup = _setup_error(store)
    if setup:
        return setup
    upload = request.files.get("image") or request.files.get("file")
    if upload is None or not upload.filename:
        return _error("Choose an image file to upload")
    filename = secure_filename(upload.filename)
    extension = Path(filename).suffix.lower()
    if extension not in ALLOWED_PRODUCT_IMAGE_EXTENSIONS:
        return _error("Use a JPG, PNG, WEBP, or GIF image")
    mime = (upload.mimetype or "").lower()
    if mime and mime not in ALLOWED_PRODUCT_IMAGE_MIME:
        return _error("Use a JPG, PNG, WEBP, or GIF image")
    upload.stream.seek(0, os.SEEK_END)
    size = upload.stream.tell()
    upload.stream.seek(0)
    max_bytes = int(current_app.config.get("PRODUCT_UPLOAD_MAX_BYTES", 2 * 1024 * 1024))
    if size <= 0:
        return _error("The uploaded file is empty")
    if size > max_bytes:
        return _error("Image must be 2 MB or smaller")
    stored_name = f"{uuid.uuid4().hex}{extension}"
    destination = _store_upload_dir(store.id) / stored_name
    upload.save(destination)
    image_url = f"{request.host_url.rstrip('/')}/product/media/{store.id}/{stored_name}"
    return jsonify(image_url=image_url, filename=stored_name), 201


@product_bp.route("/media/<int:store_id>/<path:filename>", methods=["GET"])
def product_media(store_id, filename):
    safe_name = secure_filename(filename)
    if not safe_name or safe_name != Path(filename).name:
        return _error("Image not found", 404)
    folder = _product_upload_root() / str(store_id)
    if not folder.is_dir():
        return _error("Image not found", 404)
    path = folder / safe_name
    if not path.is_file():
        return _error("Image not found", 404)
    return send_from_directory(folder, safe_name)


@product_bp.route("/summary", methods=["GET"])
@jwt_required()
def product_summary():
    store = _store_for_current_seller()
    if not store:
        return _error("Store not found", 404)
    try:
        days = _integer(request.args.get("dead_stock_days", 90),
                        "dead_stock_days", minimum=1, maximum=3650)
    except ValueError as exc:
        return _error(str(exc))
    return jsonify(summary=_summary(store.id, days))


@product_bp.route("/barcode/<path:barcode>", methods=["GET"])
@jwt_required()
def lookup_barcode(barcode):
    store = _store_for_current_seller()
    if not store:
        return _error("Store not found", 404)
    product = Product.query.options(
        selectinload(Product.variations), selectinload(Product.category)
    ).filter(
        Product.store_id == store.id, func.upper(Product.barcode) == barcode.upper(),
        Product.is_active.is_(True),
    ).first()
    variation = None
    if not product:
        variation = ProductVariation.query.join(Product).options(
            selectinload(ProductVariation.product).selectinload(Product.variations),
            selectinload(ProductVariation.product).selectinload(Product.category),
        ).filter(
            Product.store_id == store.id,
            Product.is_active.is_(True),
            func.upper(ProductVariation.barcode) == barcode.upper(),
            ProductVariation.is_active.is_(True),
        ).first()
        product = variation.product if variation else None
    if not product:
        return _error("Barcode not found in this store", 404)
    return jsonify(
        product=_product_json(product),
        variation=_variation_json(variation) if variation else None,
    )


@product_bp.route("/<int:product_id>", methods=["GET", "PATCH", "DELETE"])
@jwt_required()
def product_detail(product_id):
    store = _store_for_current_seller()
    if not store:
        return _error("Store not found", 404)
    product = _get_product(store.id, product_id)
    if not product:
        return _error("Product not found", 404)
    if request.method == "DELETE":
        product.is_active = False
        for variation in product.variations:
            variation.is_active = False
        db.session.commit()
        return jsonify(message="Product archived")
    if request.method == "PATCH":
        data = request.get_json(silent=True)
        if not isinstance(data, dict):
            return _error("A JSON product object is required")
        try:
            if "name" in data:
                product.name = _text(data, "name", 255, required=True)
            for key, column, max_length in (
                ("description", "description", 10000),
                ("image_url", "image_url", 500),
                ("product_type", "product_type", 50),
                ("keywords", "keywords", 2000),
                ("remarks", "remarks", 5000),
                ("supplier_name", "supplier_name", 150),
                ("supplier_contact", "supplier_contact", 50),
            ):
                if key in data:
                    setattr(product, column, _text(data, key, max_length))
            if "selling_price" in data:
                product.selling_price = _money(data["selling_price"], "selling_price", required=True)
            if "cost_price" in data:
                product.cost_price = _money(data["cost_price"], "cost_price")
            if "additional_costs" in data:
                product.additional_costs = _money(data["additional_costs"], "additional_costs")
            if "low_stock_alert" in data:
                product.low_stock_alert = _integer(data["low_stock_alert"], "low_stock_alert")
            category = product.category
            if "category_id" in data:
                category = _category_for_store(store.id, data["category_id"])
                product.category_id = category.id if category else None
            if any(key in data for key in ("shipping_weight", "shipping_length", "shipping_width", "shipping_height")):
                for key, value in _shipping_measurements(data).items():
                    setattr(product, key, value)
            if "sku" in data:
                sku = _text(data, "sku", 100, required=True)
                _require_code39_sku(sku)
                if _sku_exists(store.id, sku, exclude_product_id=product.id):
                    raise ValueError("SKU already exists in this store")
                product.sku = sku
                product.barcode = sku
            elif "barcode" in data:
                raise ValueError("Barcode is generated from the product SKU")
            db.session.commit()
        except ValueError as exc:
            db.session.rollback()
            return _error(str(exc))
        except IntegrityError:
            db.session.rollback()
            return _error("SKU or barcode already exists in this store", 409)
        return jsonify(product=_product_json(product), message="Product updated")

    sales = _last_sales(store.id)
    movements = StockMovement.query.filter_by(
        store_id=store.id, product_id=product.id
    ).order_by(StockMovement.created_at.desc(), StockMovement.id.desc()).limit(100).all()
    order_rows = db.session.query(OrderItem, Order).join(
        Order, Order.id == OrderItem.order_id
    ).filter(
        Order.store_id == store.id,
        OrderItem.product_id == product.id,
        func.lower(Order.status).in_(SOLD_ORDER_STATUSES),
        func.lower(Order.payment_status).notin_(("cancelled", "canceled", "refunded")),
    ).order_by(Order.created_at.desc()).limit(20).all()
    sales_value = db.session.query(func.sum(OrderItem.line_total)).join(
        Order, Order.id == OrderItem.order_id
    ).filter(
        Order.store_id == store.id,
        OrderItem.product_id == product.id,
        func.lower(Order.status).in_(SOLD_ORDER_STATUSES),
        func.lower(Order.payment_status).notin_(("cancelled", "canceled", "refunded")),
    ).scalar() or Decimal(0)
    result = _product_json(product, *(sales.get(product.id, (None, 0))))
    result["sales"] = {
        "units_sold": sales.get(product.id, (None, 0))[1],
        "sales_value": str(sales_value),
        "orders": len({order.id for _, order in order_rows}),
        "recent": [{
            "order_id": order.id,
            "order_number": order.order_number,
            "date": order.created_at.isoformat() if order.created_at else None,
            "quantity": item.quantity,
            "line_total": str(item.line_total),
            "status": order.status,
        } for item, order in order_rows],
        "returns_and_refunds_available": False,
    }
    result["stock_history"] = [{
        "id": movement.id,
        "date": movement.created_at.isoformat(),
        "action": movement.movement_type,
        "variation_id": movement.variation_id,
        "quantity": movement.quantity,
        "previous_quantity": movement.previous_quantity,
        "updated_quantity": movement.updated_quantity,
        "reason": movement.reason,
        "related_order_id": movement.related_order_id,
    } for movement in movements]
    return jsonify(product=result)


@product_bp.route("/bulk-update", methods=["PATCH"])
@jwt_required()
def bulk_update_products():
    store = _store_for_current_seller()
    if not store:
        return _error("Store not found", 404)
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return _error("A JSON bulk update object is required")
    raw_ids = data.get("product_ids")
    if not isinstance(raw_ids, list) or not raw_ids:
        return _error("Select at least one product")
    if len(raw_ids) > 100:
        return _error("Bulk edit supports at most 100 products at a time")
    try:
        product_ids = [_integer(value, "product_ids", minimum=1) for value in raw_ids]
    except ValueError as exc:
        return _error(str(exc))
    if len(set(product_ids)) != len(product_ids):
        return _error("Product selection contains duplicates")

    fields = {"category_id", "product_type", "low_stock_alert"}
    unknown = set(data) - fields - {"product_ids"}
    if unknown:
        return _error("Unsupported bulk field(s): " + ", ".join(sorted(unknown)))
    changes = {key: value for key, value in data.items() if key in fields}
    if not changes:
        return _error("Choose at least one product field to update")

    try:
        products = Product.query.filter(
            Product.store_id == store.id,
            Product.is_active.is_(True),
            Product.id.in_(product_ids),
        ).order_by(Product.id).with_for_update().all()
        if len(products) != len(product_ids):
            db.session.rollback()
            return _error("One or more selected products were not found in your store", 404)

        category = None
        if "category_id" in changes:
            category = _category_for_store(store.id, changes["category_id"])
        product_type = None
        if "product_type" in changes:
            product_type = _text({"product_type": changes["product_type"]}, "product_type", 50)
        low_stock_alert = None
        if "low_stock_alert" in changes:
            low_stock_alert = _integer(changes["low_stock_alert"], "low_stock_alert")

        for product in products:
            if "category_id" in changes:
                product.category_id = category.id if category else None
            if "product_type" in changes:
                product.product_type = product_type
            if "low_stock_alert" in changes:
                product.low_stock_alert = low_stock_alert
        db.session.commit()
    except ValueError as exc:
        db.session.rollback()
        return _error(str(exc))
    return jsonify(
        message=f"Updated {len(products)} product(s)",
        updated_count=len(products),
        product_ids=product_ids,
    )


@product_bp.route("/bulk-delete", methods=["POST"])
@jwt_required()
def bulk_delete_products():
    store = _store_for_current_seller()
    if not store:
        return _error("Store not found", 404)
    data = request.get_json(silent=True)
    raw_ids = data.get("product_ids") if isinstance(data, dict) else None
    if not isinstance(raw_ids, list) or not raw_ids:
        return _error("Select at least one product")
    if len(raw_ids) > 100:
        return _error("Bulk delete supports at most 100 products at a time")
    try:
        product_ids = [_integer(value, "product_ids", minimum=1) for value in raw_ids]
    except ValueError as exc:
        return _error(str(exc))
    if len(set(product_ids)) != len(product_ids):
        return _error("Product selection contains duplicates")

    products = Product.query.filter(
        Product.store_id == store.id,
        Product.is_active.is_(True),
        Product.id.in_(product_ids),
    ).order_by(Product.id).with_for_update().all()
    if len(products) != len(product_ids):
        db.session.rollback()
        return _error("One or more selected products were not found in your store", 404)
    for product in products:
        product.is_active = False
        for variation in product.variations:
            variation.is_active = False
    db.session.commit()
    return jsonify(message=f"Deleted {len(products)} product(s)", deleted_count=len(products))


@product_bp.route(
    "/<int:product_id>/variations",
    methods=["POST"],
)
@product_bp.route(
    "/<int:product_id>/variations/<int:variation_id>",
    methods=["PATCH", "DELETE"],
)
@jwt_required()
def product_variations(product_id, variation_id=None):
    store = _store_for_current_seller()
    if not store:
        return _error("Store not found", 404)
    product = _get_product(store.id, product_id)
    if not product:
        return _error("Product not found", 404)
    variation = next(
        (item for item in product.variations if item.id == variation_id and item.is_active),
        None,
    ) if variation_id is not None else None
    if variation_id is not None and not variation:
        return _error("Variation not found", 404)
    if request.method == "DELETE":
        if any((
            variation.stock_quantity,
            variation.reserved_quantity,
            variation.damaged_quantity,
            variation.missing_quantity,
            variation.pending_inspection_quantity,
        )):
            return _error("A variation with recorded stock cannot be removed", 409)
        variation.is_active = False
        db.session.commit()
        return jsonify(message="Variation archived")

    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return _error("A JSON variation object is required")
    try:
        if request.method == "POST":
            setup_error = _setup_error(store)
            if setup_error:
                return setup_error
            name = _text(data, "name", 100, required=True)
            value = _text(data, "value", 150, required=True)
            sku = _text(data, "sku", 100) or _generate_sku(store.id)
            _require_code39_sku(sku)
            barcode = sku
            if _sku_exists(store.id, sku):
                raise ValueError("SKU already exists in this store")
            if "initial_quantity" not in data:
                raise ValueError("initial_quantity is required")
            quantity = _integer(data["initial_quantity"], "initial_quantity")
            variation = ProductVariation(
                store_id=store.id,
                product=product,
                name=name,
                value=value,
                sku=sku,
                barcode=barcode,
                selling_price=_money(data.get("selling_price"), "selling_price"),
                cost_price=_money(data.get("cost_price"), "cost_price"),
                stock_quantity=quantity,
                low_stock_alert=_integer(data.get("low_stock_alert", product.low_stock_alert or 5),
                                         "low_stock_alert"),
            )
            db.session.add(variation)
            db.session.flush()
            if quantity:
                db.session.add(StockMovement(
                    store_id=store.id,
                    product_id=product.id,
                    variation_id=variation.id,
                    movement_type="initial_stock",
                    quantity=quantity,
                    previous_quantity=0,
                    updated_quantity=quantity,
                    reason="Initial stock",
                ))
        else:
            for key, maximum in (("name", 100), ("value", 150)):
                if key in data:
                    setattr(variation, key, _text(data, key, maximum, required=True))
            if "sku" in data:
                sku = _text(data, "sku", 100, required=True)
                _require_code39_sku(sku)
                if _sku_exists(store.id, sku, exclude_product_id=product.id):
                    raise ValueError("SKU already exists in this store")
                if sku != variation.sku and ProductVariation.query.filter(
                    ProductVariation.product_id == product.id,
                    ProductVariation.sku == sku,
                    ProductVariation.id != variation.id,
                ).first():
                    raise ValueError("SKU already exists in this product")
                variation.sku = sku
                variation.barcode = sku
            elif "barcode" in data:
                raise ValueError("Barcode is generated from the variation SKU")
            if "selling_price" in data:
                variation.selling_price = _money(data["selling_price"], "selling_price")
            if "cost_price" in data:
                variation.cost_price = _money(data["cost_price"], "cost_price")
            if "low_stock_alert" in data:
                variation.low_stock_alert = _integer(data["low_stock_alert"], "low_stock_alert")
        db.session.commit()
    except ValueError as exc:
        db.session.rollback()
        return _error(str(exc))
    except IntegrityError:
        db.session.rollback()
        return _error("SKU or barcode already exists", 409)
    return jsonify(variation=_variation_json(variation)), 201 if request.method == "POST" else 200


@product_bp.route("/<int:product_id>/stock", methods=["POST"])
@jwt_required()
def update_stock(product_id):
    store = _store_for_current_seller()
    if not store:
        return _error("Store not found", 404)
    product = _get_product(store.id, product_id)
    if not product:
        return _error("Product not found", 404)
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return _error("A JSON stock action is required")
    try:
        action = _text(data, "action", 40, required=True).lower()
        quantity = _integer(data.get("quantity"), "quantity", minimum=1)
        reason = _text(data, "reason", 255)
        target = _stock_target(product, data.get("variation_id"))
        idempotency_key = _text(data, "idempotency_key", 100)
        if idempotency_key and StockMovement.query.filter_by(
            store_id=store.id, idempotency_key=idempotency_key
        ).first():
            return _error("This stock action was already processed", 409)
        available = _available(target)
        previous = target.stock_quantity
        updated = previous
        if action == "add":
            target.stock_quantity += quantity
            movement_type = "stock_added"
        elif action == "reduce":
            if quantity > available:
                raise ValueError("Cannot reduce more than the available stock")
            target.stock_quantity -= quantity
            movement_type = "stock_reduced"
        elif action in ("damaged", "missing"):
            if quantity > available:
                raise ValueError("Quantity exceeds available stock")
            field = "damaged_quantity" if action == "damaged" else "missing_quantity"
            setattr(target, field, getattr(target, field) + quantity)
            movement_type = f"stock_{action}"
        elif action in ("return_good", "return_damaged", "return_inspection"):
            target.stock_quantity += quantity
            if action == "return_damaged":
                target.damaged_quantity += quantity
            elif action == "return_inspection":
                target.pending_inspection_quantity += quantity
            movement_type = action
        elif action in ("inspect_good", "inspect_damaged"):
            if quantity > target.pending_inspection_quantity:
                raise ValueError("Quantity exceeds stock awaiting inspection")
            target.pending_inspection_quantity -= quantity
            if action == "inspect_damaged":
                target.damaged_quantity += quantity
            movement_type = action
        elif action == "reserve":
            if quantity > available:
                raise ValueError("Cannot reserve more than the available stock")
            target.reserved_quantity += quantity
            movement_type = "stock_reserved"
        elif action == "release":
            if quantity > target.reserved_quantity:
                raise ValueError("Cannot release more than the reserved stock")
            target.reserved_quantity -= quantity
            movement_type = "reservation_released"
        elif action == "sale":
            if quantity > available + target.reserved_quantity:
                raise ValueError("Sale quantity exceeds available and reserved stock")
            target.reserved_quantity -= min(quantity, target.reserved_quantity)
            target.stock_quantity -= quantity
            movement_type = "stock_sold"
        else:
            raise ValueError("Unsupported stock action")
        updated = target.stock_quantity
        related_order_id = data.get("related_order_id")
        if related_order_id is not None:
            related_order_id = _integer(related_order_id, "related_order_id", minimum=1)
            if not Order.query.filter_by(id=related_order_id, store_id=store.id).first():
                raise ValueError("related_order_id must belong to this store")
        movement = StockMovement(
            store_id=store.id,
            product_id=product.id,
            variation_id=target.id if isinstance(target, ProductVariation) else None,
            movement_type=movement_type,
            quantity=quantity,
            previous_quantity=previous,
            updated_quantity=updated,
            reason=reason,
            related_order_id=related_order_id,
            idempotency_key=idempotency_key,
        )
        db.session.add(movement)
        db.session.commit()
    except ValueError as exc:
        db.session.rollback()
        return _error(str(exc))
    except IntegrityError:
        db.session.rollback()
        return _error("Duplicate stock action or invalid stock reference", 409)
    return jsonify(
        message="Stock updated",
        stock={
            "physical": target.stock_quantity,
            "available": _available(target),
            "reserved": target.reserved_quantity,
            "damaged": target.damaged_quantity,
            "missing": target.missing_quantity,
            "pending_inspection": target.pending_inspection_quantity,
        },
        movement={
            "id": movement.id,
            "action": movement.movement_type,
            "quantity": movement.quantity,
            "previous_quantity": movement.previous_quantity,
            "updated_quantity": movement.updated_quantity,
            "reason": movement.reason,
            "date": movement.created_at.isoformat(),
        },
    )


@product_bp.route("/report", methods=["GET"])
@jwt_required()
def stock_report():
    store = _store_for_current_seller()
    if not store:
        return _error("Store not found", 404)
    try:
        days = _integer(request.args.get("dead_stock_days", 90),
                        "dead_stock_days", minimum=1, maximum=3650)
    except ValueError as exc:
        return _error(str(exc))
    products = Product.query.options(
        selectinload(Product.variations), selectinload(Product.category)
    ).filter_by(store_id=store.id, is_active=True).order_by(Product.name).all()
    sales = _last_sales(store.id)
    result = [_product_json(item, *(sales.get(item.id, (None, 0)))) for item in products]
    cost_value = Decimal(0)
    available_selling_value = Decimal(0)
    excluded_cost_products = 0
    excluded_price_products = 0
    for item in products:
        stock_items = [v for v in item.variations if v.is_active] if item.variations else [item]
        for stock_item in stock_items:
            cost = stock_item.cost_price if isinstance(stock_item, ProductVariation) and stock_item.cost_price is not None else item.cost_price
            price = stock_item.selling_price if isinstance(stock_item, ProductVariation) and stock_item.selling_price is not None else item.selling_price
            if cost is None:
                excluded_cost_products += 1
            else:
                cost_value += Decimal(cost) * stock_item.stock_quantity
            if price is None:
                excluded_price_products += 1
            else:
                available_selling_value += Decimal(price) * _available(stock_item)
    estimated_values = {
        "total_stock_cost": str(cost_value),
        "available_selling_value": str(available_selling_value),
        "excluded_stock_items_missing_cost": excluded_cost_products,
        "excluded_stock_items_missing_price": excluded_price_products,
        "is_estimate": True,
    }
    summary = _summary(store.id, days)
    export_format = request.args.get("format", "").lower()
    if export_format in ("csv", "xlsx"):
        headings = [
            "Product Name", "SKU", "Barcode", "Category", "Variation",
            "Physical Quantity", "Available Quantity", "Reserved Quantity",
            "Damaged Quantity", "Missing Quantity", "Pending Inspection Quantity",
            "Selling Price", "Product Cost", "Stock Status", "Last Sale Date",
        ]
        export_rows = []
        for item, data in zip(products, result):
            variations = [v for v in item.variations if v.is_active]
            stock_items = variations or [item]
            for stock_item in stock_items:
                is_variation = isinstance(stock_item, ProductVariation)
                price = stock_item.selling_price if is_variation and stock_item.selling_price is not None else item.selling_price
                cost = stock_item.cost_price if is_variation and stock_item.cost_price is not None else item.cost_price
                export_rows.append([
                    item.name,
                    stock_item.sku if is_variation else item.sku,
                    stock_item.sku if is_variation else item.sku,
                    item.category.name if item.category else "",
                    f"{stock_item.name}: {stock_item.value}" if is_variation else "",
                    stock_item.stock_quantity,
                    _available(stock_item),
                    stock_item.reserved_quantity,
                    stock_item.damaged_quantity,
                    stock_item.missing_quantity,
                    stock_item.pending_inspection_quantity,
                    price,
                    cost,
                    data["stock_status"],
                    data["last_sale_at"] or "",
                ])
        filters = f"Dead stock period: {days} days"
        report_title = "Complete Stock Report"
        generated_at = datetime.now(timezone.utc).isoformat()
        if export_format == "csv":
            return _make_csv(
                "complete-stock-report.csv",
                headings,
                export_rows,
                {
                    "Store Name": store.name,
                    "Report Title": report_title,
                    "Report Generation Date": generated_at,
                    "Applied Filters": filters,
                    "Total Physical Stock": summary["physical_stock"],
                    "Total Available Stock": summary["available_stock"],
                },
            )
        return _make_xlsx(
            "complete-stock-report.xlsx",
            report_title,
            store.name,
            headings,
            export_rows,
            filters,
            {
                "Total Physical Stock": summary["physical_stock"],
                "Total Available Stock": summary["available_stock"],
                "Total Reserved Stock": summary["reserved_stock"],
                "Total Damaged Stock": summary["damaged_stock"],
                "Total Missing Stock": summary["missing_stock"],
                "Estimated Stock Cost Value": str(cost_value),
                "Estimated Available Selling Value": str(available_selling_value),
                "Stock Items Excluded For Missing Cost": excluded_cost_products,
                "Stock Items Excluded For Missing Price": excluded_price_products,
            },
        )
    return jsonify(
        store_name=store.name,
        generated_at=datetime.now(timezone.utc).isoformat(),
        summary=summary,
        estimated_stock_value=estimated_values,
        products=result,
    )


@product_bp.route("/report/movements", methods=["GET"])
@jwt_required()
def stock_movement_report():
    store = _store_for_current_seller()
    if not store:
        return _error("Store not found", 404)
    query = StockMovement.query.join(Product).options(
        selectinload(StockMovement.product),
        selectinload(StockMovement.variation),
    ).filter(StockMovement.store_id == store.id)
    for key, column in (("product_id", StockMovement.product_id),
                        ("type", StockMovement.movement_type)):
        value = request.args.get(key)
        if value:
            if key == "product_id":
                try:
                    value = _integer(value, key, minimum=1)
                except ValueError as exc:
                    return _error(str(exc))
            query = query.filter(column == value)
    for key, operator in (("start", "start"), ("end", "end")):
        value = request.args.get(key)
        if value:
            try:
                date_value = datetime.fromisoformat(value.replace("Z", "+00:00"))
                if date_value.tzinfo is None:
                    date_value = date_value.replace(tzinfo=timezone.utc)
            except ValueError:
                return _error(f"{key} must be an ISO-8601 date or datetime")
            query = query.filter(
                StockMovement.created_at >= date_value if operator == "start"
                else StockMovement.created_at <= date_value
            )
    movements = query.order_by(
        StockMovement.created_at.desc(), StockMovement.id.desc()
    ).limit(1000).all()
    rows = [{
        "id": item.id,
        "date": item.created_at.isoformat(),
        "product_id": item.product_id,
        "product_name": item.product.name,
        "sku": item.variation.sku if item.variation else item.product.sku,
        "variation": (
            f"{item.variation.name}: {item.variation.value}" if item.variation else None
        ),
        "type": item.movement_type,
        "quantity": item.quantity,
        "previous_quantity": item.previous_quantity,
        "updated_quantity": item.updated_quantity,
        "reason": item.reason,
        "related_order_id": item.related_order_id,
    } for item in movements]
    export_format = request.args.get("format", "").lower()
    if export_format in ("csv", "xlsx"):
        headings = ["Date", "Product", "SKU", "Variation", "Type", "Quantity",
                    "Previous Quantity", "Updated Quantity", "Reason", "Related Order ID"]
        export_rows = [[
            row["date"], row["product_name"], row["sku"], row["variation"], row["type"],
            row["quantity"], row["previous_quantity"], row["updated_quantity"],
            row["reason"], row["related_order_id"],
        ] for row in rows]
        filters = ", ".join(
            f"{key}={value}" for key, value in request.args.items() if key != "format"
        ) or "All dates and products"
        if export_format == "csv":
            return _make_csv(
                "stock-movements.csv",
                headings,
                export_rows,
                {
                    "Store Name": store.name,
                    "Report Title": "Stock Movement History",
                    "Report Generation Date": datetime.now(timezone.utc).isoformat(),
                    "Applied Filters": filters,
                },
            )
        return _make_xlsx(
            "stock-movements.xlsx", "Stock Movement History", store.name,
            headings, export_rows, filters,
        )
    if export_format:
        return _error("format must be csv or xlsx")
    return jsonify(movements=rows, store_name=store.name, limit=1000)


@product_bp.route("/price-suggestion", methods=["POST"])
@jwt_required()
def price_suggestion():
    if not _store_for_current_seller():
        return _error("Store not found", 404)
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return _error("A JSON price calculation object is required")
    try:
        names = {
            "product_cost": "Product Cost",
            "packaging_cost": "Packaging Cost",
            "shipping_cost": "Shipping Cost",
            "additional_costs": "Additional Costs",
        }
        costs = {}
        missing = []
        for key, label in names.items():
            if key not in data or data[key] in (None, ""):
                if key == "product_cost":
                    raise ValueError("product_cost is required")
                costs[key] = Decimal(0)
                missing.append(label)
            else:
                costs[key] = _money(data[key], key, required=True)
        total_cost = sum(costs.values(), Decimal(0))
        fee_percent = _money(data.get("platform_fee_percent", 0), "platform_fee_percent")
        fee_rate = fee_percent / Decimal(100)
        if fee_rate >= Decimal(1):
            raise ValueError("platform_fee_percent must be less than 100")
        method = data.get("calculation_method", "desired_profit")
        if method == "desired_profit":
            desired_profit = _money(data.get("desired_profit"), "desired_profit", required=True)
            price = (total_cost + desired_profit) / (Decimal(1) - fee_rate)
        elif method == "desired_margin":
            margin_percent = _money(data.get("desired_margin_percent"),
                                    "desired_margin_percent", required=True)
            margin_rate = margin_percent / Decimal(100)
            if margin_rate >= 1 or margin_rate + fee_rate >= 1:
                raise ValueError("Desired margin plus platform fees must be less than 100%")
            price = total_cost / (Decimal(1) - fee_rate - margin_rate)
        else:
            raise ValueError("calculation_method must be desired_profit or desired_margin")
        suggested_price = price.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

        def result_for(compare_price):
            final_price = _money(compare_price, "compare_prices")
            profit = final_price * (Decimal(1) - fee_rate) - total_cost
            margin = (profit / final_price * Decimal(100)) if final_price else Decimal(0)
            return {
                "selling_price": str(final_price),
                "estimated_profit_per_unit": str(profit.quantize(Decimal("0.01"))),
                "estimated_profit_margin_percent": str(margin.quantize(Decimal("0.01"))),
            }

        comparison_prices = data.get("compare_prices", [])
        if not isinstance(comparison_prices, list) or len(comparison_prices) > 20:
            raise ValueError("compare_prices must be a list of up to 20 prices")
        return jsonify(
            is_estimate=True,
            missing_inputs=missing,
            cost_breakdown={key: str(value) for key, value in costs.items()},
            total_estimated_cost=str(total_cost.quantize(Decimal("0.01"))),
            suggested_selling_price=str(suggested_price),
            estimated_profit_per_unit=result_for(suggested_price)["estimated_profit_per_unit"],
            estimated_profit_margin_percent=result_for(suggested_price)["estimated_profit_margin_percent"],
            comparisons=[result_for(value) for value in comparison_prices],
        )
    except ValueError as exc:
        return _error(str(exc))


@product_bp.route("/import/template", methods=["GET"])
@jwt_required()
def import_template():
    file_format = request.args.get("format", "csv").lower()
    if file_format == "csv":
        return _make_csv("product-import-template.csv", IMPORT_COLUMNS, [])
    if file_format != "xlsx":
        return _error("format must be csv or xlsx")
    try:
        from openpyxl import Workbook
    except ImportError:
        return _error("XLSX support is unavailable; install the openpyxl dependency", 503)
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Products"
    sheet.append(IMPORT_COLUMNS)
    output = io.BytesIO()
    workbook.save(output)
    response = make_response(output.getvalue())
    response.headers["Content-Type"] = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    response.headers["Content-Disposition"] = 'attachment; filename="product-import-template.xlsx"'
    return response


@product_bp.route("/import/preview", methods=["POST"])
@jwt_required()
def import_preview():
    store = _store_for_current_seller()
    if not store:
        return _error("Store not found", 404)
    try:
        rows, filename = _load_upload()
        products, errors = _validate_import(rows, store.id)
    except ValueError as exc:
        return _error(str(exc))
    return jsonify(
        filename=filename,
        rows_detected=len(rows),
        valid_rows=len(rows) - len(errors),
        invalid_rows=len(errors),
        products_ready_to_import=len(products),
        variations_detected=sum(len(item["variations"]) for item in products),
        errors=errors,
        can_import=bool(rows) and not errors,
    )


@product_bp.route("/import/errors", methods=["POST"])
@jwt_required()
def import_error_report():
    store = _store_for_current_seller()
    if not store:
        return _error("Store not found", 404)
    try:
        rows, _filename = _load_upload()
        _products, errors = _validate_import(rows, store.id)
    except ValueError as exc:
        return _error(str(exc))
    return _make_csv(
        "product-import-errors.csv",
        ["Spreadsheet Row", "Validation Errors"],
        [[item["row"] or "", "; ".join(item["errors"])] for item in errors],
    )


@product_bp.route("/import/commit", methods=["POST"])
@jwt_required()
def import_commit():
    store = _store_for_current_seller()
    if not store:
        return _error("Store not found", 404)
    setup_error = _setup_error(store)
    if setup_error:
        return setup_error
    try:
        rows, filename = _load_upload()
        products, errors = _validate_import(rows, store.id)
        if errors:
            return _error(
                "Import was not applied because the file contains validation errors",
                400,
                rows_detected=len(rows),
                errors=errors,
            )
        if not products:
            return _error("The file contains no products to import")
        created = []
        for row in products:
            if row.get("variations"):
                row["initial_quantity"] = 0
                variation_rows = row.pop("variations")
                row["variations"] = [{
                    "name": v["name"], "value": v["value"],
                    "initial_quantity": v["quantity"], "sku": v["sku"],
                    "barcode": v["barcode"], "selling_price": v["selling_price"],
                    "cost_price": v["cost_price"],
                } for v in variation_rows]
            else:
                row["initial_quantity"] = row.pop("quantity")
            row["name"] = row.pop("name")
            row["selling_price"] = row.pop("selling_price")
            row["cost_price"] = row.get("cost_price") or None
            created.append(_create_product(store.id, row))
        db.session.commit()
    except ValueError as exc:
        db.session.rollback()
        return _error(str(exc))
    except IntegrityError:
        db.session.rollback()
        return _error("Import conflicts with existing product identifiers; no rows were imported", 409)
    return jsonify(
        message="Products imported",
        filename=filename,
        imported_products=len(created),
        variations_created=sum(len(item.variations) for item in created),
        product_ids=[item.id for item in created],
        rows_skipped=0,
    ), 201


@product_bp.route("/export", methods=["GET"])
@jwt_required()
def product_export():
    store = _store_for_current_seller()
    if not store:
        return _error("Store not found", 404)
    products = Product.query.options(
        selectinload(Product.variations), selectinload(Product.category)
    ).filter_by(store_id=store.id, is_active=True).order_by(Product.name).all()
    headings = [
        "Product Name", "Product Category", "Selling Price", "Product Cost",
        "Initial Quantity", "Available Quantity", "Reserved Quantity", "Damaged Quantity",
        "Missing Quantity", "Pending Inspection Quantity", "SKU", "Barcode",
        "Variation Name", "Variation Value", "Variation SKU", "Variation Barcode",
        "Supplier", "Description", "Keywords", "Remarks",
    ]
    rows = []
    for item in products:
        variations = [v for v in item.variations if v.is_active]
        if not variations:
            stock = _stock_totals(item)
            rows.append([
                item.name, item.category.name if item.category else "", item.selling_price,
                item.cost_price, stock["physical"], stock["available"], stock["reserved"],
                stock["damaged"], stock["missing"], stock["pending_inspection"], item.sku,
                item.sku, "", "", "", "", item.supplier_name, item.description,
                item.keywords, item.remarks,
            ])
        for variation in variations:
            rows.append([
                item.name, item.category.name if item.category else "",
                variation.selling_price or item.selling_price,
                variation.cost_price if variation.cost_price is not None else item.cost_price,
                variation.stock_quantity, _available(variation), variation.reserved_quantity,
                variation.damaged_quantity, variation.missing_quantity,
                variation.pending_inspection_quantity, item.sku, item.barcode,
                variation.name, variation.value, variation.sku, variation.sku,
                item.supplier_name, item.description, item.keywords, item.remarks,
            ])
    export_format = request.args.get("format", "csv").lower()
    if export_format == "csv":
        return _make_csv(
            "products-export.csv",
            headings,
            rows,
            {
                "Store Name": store.name,
                "Report Title": "Product and Inventory Export",
                "Report Generation Date": datetime.now(timezone.utc).isoformat(),
            },
        )
    if export_format == "xlsx":
        return _make_xlsx(
            "products-export.xlsx", "Product and Inventory Export", store.name,
            headings, rows,
        )
    return _error("format must be csv or xlsx")


@product_bp.route("/barcodes/download", methods=["GET"])
@jwt_required()
def product_barcodes_download():
    store = _store_for_current_seller()
    if not store:
        return _error("Store not found", 404)
    products = Product.query.options(
        selectinload(Product.variations), selectinload(Product.category)
    ).filter_by(store_id=store.id, is_active=True).order_by(Product.name, Product.id).all()
    _backfill_product_barcodes(store.id, products)
    groups = {}
    for product in products:
        category = product.category.name if product.category else "Uncategorized"
        labels = groups.setdefault(category, [])
        labels.append((product.name, "", product.sku, product.sku))
        for variation in sorted((v for v in product.variations if v.is_active), key=lambda v: (v.name, v.value, v.id)):
            labels.append((product.name, f"{variation.name}: {variation.value}", variation.sku, variation.sku))
    cards = []
    for category, labels in sorted(groups.items(), key=lambda item: item[0].casefold()):
        cards.append(f'<h2 class="category">{escape(category)}</h2>')
        for name, variation, sku, barcode in labels:
            title = escape(name + (f" — {variation}" if variation else ""))
            cards.append(
                '<article class="label"><strong>' + title + '</strong>'
                + (f'<span class="variation">{escape(variation)}</span>' if variation else '')
                + _product_barcode_svg(barcode)
                + f'<code>{escape(barcode)}</code><small>SKU {escape(sku or "—")}</small></article>'
            )
    html = '''<!doctype html><html><head><meta charset="utf-8"><title>Product barcodes</title>
<style>body{font:14px Arial,sans-serif;color:#111;margin:24px}.toolbar{display:flex;justify-content:space-between;align-items:center;margin-bottom:20px}.grid{display:grid;grid-template-columns:repeat(3,1fr);gap:12px}.category{grid-column:1/-1;margin:18px 0 0;padding-bottom:6px;border-bottom:1px solid #aaa}.label{border:1px solid #aaa;border-radius:6px;padding:12px;min-height:125px;display:flex;flex-direction:column;align-items:center;justify-content:center;gap:4px;break-inside:avoid}.label strong{font-size:13px;text-align:center}.variation{font-size:11px;color:#444}.product-barcode-svg{width:100%;height:62px}.label code{font-size:12px;letter-spacing:1px}.label small{font-size:10px;color:#444}button{padding:9px 16px;cursor:pointer}@media print{body{margin:8mm}.toolbar{display:none}.grid{grid-template-columns:repeat(3,1fr);gap:5mm}.category{break-after:avoid}.label{border-color:#777;border-radius:0;min-height:32mm;padding:4mm}.product-barcode-svg{height:18mm}}</style></head>
<body><header class="toolbar"><div><h1>Product barcodes</h1><div>''' + escape(store.name or "Store") + f' · {len(products)} products</div></div><button onclick="window.print()">Print / Save as PDF</button></header><main class="grid">' + "".join(cards) + '</main></body></html>'
    response = make_response(html)
    response.headers["Content-Type"] = "text/html; charset=utf-8"
    response.headers["Content-Disposition"] = 'attachment; filename="product-barcodes.html"'
    return response
