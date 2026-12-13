"""Store-scoped shipment preparation and verified manual tracking records."""
import re
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation
from urllib.parse import urlparse
from flask import Blueprint, current_app, jsonify, request
from flask_jwt_extended import get_jwt_identity, jwt_required
from sqlalchemy.orm import selectinload
from app.extensions import db
from app.models import (
    CustomerCommunication,
    Order,
    OrderActivity,
    Seller,
    Shipment,
    ShipmentParcel,
    ShipmentTrackingEvent,
    Store,
)
from app.services.shipping_providers import (
    PROVIDERS,
    ProviderIntegrationUnavailable,
    book_shipment,
    delete_label as provider_delete_label,
    fetch_tracking,
    prepare_indiapost_pickup,
    prepare_indiapost_manifest,
    quote_indiapost_tariff,
    provider_status,
    request_indiapost_pickup,
    submit_indiapost_manifest,
    validate_indiapost_pincode,
)

shipping_bp = Blueprint("shipping", __name__, url_prefix="/shipping")
TRACKING_STATUSES = (
    "label_created", "pickup_requested", "picked_up", "in_transit",
    "out_for_delivery", "delivered", "delivery_issue", "returned_to_seller",
)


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


def _body():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        raise ValueError("A JSON object is required")
    return data


def _text(value, field, limit, required=False):
    if value is None:
        value = ""
    if not isinstance(value, str):
        raise ValueError(f"{field} must be text")
    value = value.strip()
    if required and not value:
        raise ValueError(f"{field} is required")
    if len(value) > limit:
        raise ValueError(f"{field} must be at most {limit} characters")
    return value or None


def _weight(value):
    try:
        parsed = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        raise ValueError("parcel weight is required") from None
    if not parsed.is_finite() or parsed <= 0 or parsed > Decimal("500"):
        raise ValueError("parcel weight must be greater than 0 and no more than 500 kg")
    return parsed.quantize(Decimal("0.001"))


def _safe_url(value):
    if value in (None, ""):
        return None
    parsed = urlparse(str(value).strip())
    if parsed.scheme not in ("https", "http") or not parsed.netloc:
        raise ValueError("Tracking and label URLs must be valid HTTP or HTTPS links")
    return parsed.geturl()


def _json_shipment(shipment):
    order = shipment.order
    return {
        "id": shipment.id,
        "order_id": order.id,
        "order_number": order.order_number,
        "order_status": order.status,
        "customer": {
            "id": order.customer.id if order.customer else None,
            "name": order.customer.name if order.customer else order.shipping_name,
            "phone": order.customer.phone if order.customer else order.shipping_phone,
            "email": order.customer.email if order.customer else order.shipping_email,
        },
        "recipient": {
            "name": order.shipping_name,
            "phone": order.shipping_phone,
            "address": order.shipping_address,
            "city": order.shipping_city,
            "state": order.shipping_state,
            "pincode": order.shipping_pincode,
            "country": order.shipping_country,
        },
        "provider": shipment.provider,
        "courier_name": shipment.courier_name,
        "service_name": shipment.service_name,
        "booking_status": shipment.booking_status,
        "external_shipment_id": shipment.external_shipment_id,
        "shipment_reference": shipment.shipment_reference,
        "tracking_number": shipment.tracking_number,
        "tracking_url": shipment.tracking_url,
        "tracking_status": shipment.tracking_status,
        "label_id": shipment.label_id,
        "label_url": shipment.label_url,
        "shipping_charge": str(shipment.shipping_charge) if shipment.shipping_charge is not None else None,
        "booked_at": shipment.booked_at.isoformat() if shipment.booked_at else None,
        "last_tracking_update": shipment.last_tracking_update.isoformat() if shipment.last_tracking_update else None,
        "parcels": [{
            "id": parcel.id,
            "parcel_number": parcel.parcel_number,
            "weight": str(parcel.weight),
            "weight_unit": parcel.weight_unit,
            "length": str(parcel.length) if parcel.length is not None else None,
            "width": str(parcel.width) if parcel.width is not None else None,
            "height": str(parcel.height) if parcel.height is not None else None,
            "dimension_unit": parcel.dimension_unit,
            "package_type": parcel.package_type,
        } for parcel in shipment.parcels],
        "tracking_events": [{
            "id": event.id, "status": event.status,
            "description": event.description, "location": event.location,
            "source": event.source, "occurred_at": event.occurred_at.isoformat(),
        } for event in shipment.tracking_events],
    }


def _load_shipment(store_id, shipment_id, lock=False):
    query = Shipment.query.join(Order).options(
        selectinload(Shipment.order).selectinload(Order.customer),
        selectinload(Shipment.parcels),
        selectinload(Shipment.tracking_events),
    ).filter(Shipment.id == shipment_id, Order.store_id == store_id)
    if lock:
        query = query.with_for_update()
    return query.first()


def _activity(order, activity_type, description, details=None):
    db.session.add(OrderActivity(
        order_id=order.id,
        activity_type=activity_type,
        description=description,
        details=details,
        created_by=int(get_jwt_identity()),
    ))


@shipping_bp.route("/", methods=["GET"])
@jwt_required()
def shipping_dashboard():
    store = _store()
    if not store:
        return _error("Store not found", 404)
    rows = Shipment.query.join(Order).options(
        selectinload(Shipment.order).selectinload(Order.customer),
        selectinload(Shipment.parcels),
        selectinload(Shipment.tracking_events),
    ).filter(Order.store_id == store.id).order_by(Shipment.created_at.desc()).limit(500).all()
    groups = {status: 0 for status in TRACKING_STATUSES}
    for shipment in rows:
        if shipment.tracking_status in groups:
            groups[shipment.tracking_status] += 1
    return jsonify(
        providers=[provider_status(provider) for provider in PROVIDERS],
        shipments=[_json_shipment(row) for row in rows],
        summary=groups,
    )


@shipping_bp.route("/providers", methods=["GET"])
@jwt_required()
def shipping_providers():
    if not _store():
        return _error("Store not found", 404)
    return jsonify(providers=[provider_status(provider) for provider in PROVIDERS])


@shipping_bp.route("/indiapost/pincode", methods=["POST"])
@jwt_required()
def indiapost_pincode():
    if not _store():
        return _error("Store not found", 404)
    try:
        data = _body()
        result = validate_indiapost_pincode(data.get("pincode"))
    except ValueError as exc:
        return _error(str(exc))
    except ProviderIntegrationUnavailable as exc:
        return _error(str(exc), 503)
    return jsonify(results=result)


@shipping_bp.route("/indiapost/tariff", methods=["POST"])
@jwt_required()
def indiapost_tariff():
    if not _store():
        return _error("Store not found", 404)
    try:
        data = _body()
        if not data.get("sourcepin"):
            data["sourcepin"] = current_app.config.get("INDIAPOST_SOURCE_PINCODE", "")
        result = quote_indiapost_tariff(data)
    except ValueError as exc:
        return _error(str(exc))
    except ProviderIntegrationUnavailable as exc:
        return _error(str(exc), 503)
    return jsonify(results=result)


@shipping_bp.route("/orders/<int:order_id>/shipments", methods=["POST"])
@jwt_required()
def create_shipment_draft(order_id):
    store = _store()
    if not store:
        return _error("Store not found", 404)
    order = Order.query.filter_by(id=order_id, store_id=store.id).with_for_update().first()
    if not order:
        return _error("Order not found", 404)
    try:
        data = _body()
        provider = _text(data.get("provider"), "provider", 30, required=True).lower()
        if provider not in PROVIDERS:
            raise ValueError("provider must be dtdc or indiapost")
        if order.delivery_method != "delivery":
            raise ValueError("Courier shipments are only available for delivery orders")
        if not all((order.shipping_name, order.shipping_phone, order.shipping_address, order.shipping_city, order.shipping_state, order.shipping_pincode)):
            raise ValueError("Complete the recipient address and PIN code before preparing a shipment")
        parcels = data.get("parcels")
        if not isinstance(parcels, list) or not parcels:
            raise ValueError("Add at least one parcel and its actual packed weight")
        if len(parcels) > 20:
            raise ValueError("A shipment can include at most 20 parcels")
        existing_active = Shipment.query.filter(
            Shipment.order_id == order.id,
            Shipment.booking_status.in_(("booking_requested", "pickup_requested", "booked", "manual_confirmed")),
        ).first()
        if existing_active:
            raise ValueError("An active shipment already exists for this order",)
        shipment = Shipment(
            order_id=order.id,
            provider=provider,
            courier_name=PROVIDERS[provider]["name"],
            booking_status="not_booked",
            tracking_status="pending",
            shipment_reference=_text(data.get("shipment_reference"), "shipment reference", 150),
        )
        db.session.add(shipment)
        db.session.flush()
        for index, raw in enumerate(parcels, start=1):
            if not isinstance(raw, dict):
                raise ValueError("Each parcel must be an object")
            dimension_unit = raw.get("dimension_unit", "cm")
            weight_unit = raw.get("weight_unit", "kg")
            if weight_unit not in ("kg", "g") or dimension_unit not in ("cm", "in"):
                raise ValueError("Use kg or g for weight and cm or in for dimensions")
            dimensions = {}
            for key in ("length", "width", "height"):
                value = raw.get(key)
                if value in (None, ""):
                    dimensions[key] = None
                    continue
                try:
                    dimension = Decimal(str(value))
                except (InvalidOperation, TypeError, ValueError):
                    raise ValueError(f"{key} must be a positive number") from None
                if not dimension.is_finite() or dimension <= 0 or dimension > 500:
                    raise ValueError(f"{key} must be greater than 0 and no more than 500")
                dimensions[key] = dimension
            db.session.add(ShipmentParcel(
                shipment_id=shipment.id,
                parcel_number=index,
                weight=_weight(raw.get("weight")),
                weight_unit=weight_unit,
                length=dimensions["length"],
                width=dimensions["width"],
                height=dimensions["height"],
                dimension_unit=dimension_unit,
                package_type=_text(raw.get("package_type"), "package type", 50),
            ))
        _activity(order, "shipment_draft_created", f"{provider.upper()} shipment draft prepared; not booked.", {"shipment_id": shipment.id})
        db.session.commit()
    except ValueError as exc:
        db.session.rollback()
        return _error(str(exc))
    return jsonify(
        shipment=_json_shipment(shipment),
        provider=provider_status(provider),
        message="Shipment draft saved. No courier booking or label has been created.",
    ), 201


@shipping_bp.route("/<int:shipment_id>", methods=["GET"])
@jwt_required()
def shipment_detail(shipment_id):
    store = _store()
    shipment = _load_shipment(store.id, shipment_id) if store else None
    if not shipment:
        return _error("Shipment not found", 404)
    return jsonify(shipment=_json_shipment(shipment), provider=provider_status(shipment.provider))


@shipping_bp.route("/<int:shipment_id>/book", methods=["POST"])
@jwt_required()
def book_label(shipment_id):
    store = _store()
    shipment = _load_shipment(store.id, shipment_id, lock=True) if store else None
    if not shipment:
        return _error("Shipment not found", 404)
    if shipment.booking_status in ("booking_requested", "pickup_requested", "booked", "manual_confirmed"):
        return _error("Shipment already has a booking. Duplicate booking was prevented.", 409)
    if shipment.provider == "indiapost":
        try:
            manifest = prepare_indiapost_manifest(shipment)
        except ValueError as exc:
            return _error(str(exc))
        except ProviderIntegrationUnavailable as exc:
            return _error(str(exc), 503, provider_status=provider_status(shipment.provider))
        shipment.booking_status = "booking_requested"
        shipment.tracking_number = manifest["article_number"]
        activity = OrderActivity(
            order_id=shipment.order.id,
            activity_type="shipment_manifest_submitted",
            description="India Post manifest submission started; await status-file confirmation before retrying.",
            details={"shipment_id": shipment.id, "manifest_filename": manifest["filename"]},
            created_by=int(get_jwt_identity()),
        )
        db.session.add(activity)
        db.session.commit()
        try:
            result = submit_indiapost_manifest(manifest)
        except ProviderIntegrationUnavailable as exc:
            current_app.logger.error(
                "India Post manifest submission outcome is uncertain for shipment %s: %s",
                shipment.id,
                exc,
            )
            return _error(
                "Manifest submission may have reached India Post; do not submit it again. "
                "Check the latest-event status file. " + str(exc),
                503,
                submission_status="booking_requested",
            )
        activity.description = "India Post manifest accepted for processing; booking awaits status-file confirmation."
        db.session.commit()
        return jsonify(
            shipment=_json_shipment(shipment),
            message=result["message"],
            manifest_filename=result["filename"],
            booking_confirmed=False,
        ), 202
    try:
        result = book_shipment(shipment.provider, shipment)
    except ValueError as exc:
        db.session.rollback()
        return _error(str(exc))
    except ProviderIntegrationUnavailable as exc:
        return _error(str(exc), 503, provider_status=provider_status(shipment.provider))
    return _error("Provider did not return a confirmed booking", 502)


@shipping_bp.route("/<int:shipment_id>/pickup", methods=["POST"])
@jwt_required()
def request_pickup(shipment_id):
    store = _store()
    shipment = _load_shipment(store.id, shipment_id, lock=True) if store else None
    if not shipment:
        return _error("Shipment not found", 404)
    if shipment.provider != "indiapost":
        return _error("Pickup API is only implemented for India Post", 400)
    if shipment.booking_status != "not_booked":
        return _error("This shipment already has a manifest or pickup request; duplicate booking was prevented.", 409)
    article_number = shipment.tracking_number or shipment.shipment_reference
    if not article_number:
        return _error("Set the India Post article number before requesting pickup", 409)
    try:
        prepared = prepare_indiapost_pickup(article_number)
    except ValueError as exc:
        return _error(str(exc))
    except ProviderIntegrationUnavailable as exc:
        return _error(str(exc), 503, provider_status=provider_status(shipment.provider))
    shipment.booking_status = "pickup_requested"
    shipment.tracking_number = prepared["article_number"]
    activity = OrderActivity(
        order_id=shipment.order.id,
        activity_type="shipment_pickup_requested",
        description="India Post pickup request started; await status-file confirmation before retrying.",
        details={"shipment_id": shipment.id, "article_number": prepared["article_number"]},
        created_by=int(get_jwt_identity()),
    )
    db.session.add(activity)
    db.session.commit()
    try:
        result = request_indiapost_pickup(article_number, prepared=prepared)
    except ProviderIntegrationUnavailable as exc:
        current_app.logger.error(
            "India Post pickup request outcome is uncertain for shipment %s: %s",
            shipment.id,
            exc,
        )
        return _error(
            "Pickup request may have reached India Post; do not submit it again. "
            "Check the latest-event status file. " + str(exc),
            503,
            submission_status="pickup_requested",
        )
    activity.description = "India Post accepted the article pickup request; collection is not yet confirmed."
    db.session.commit()
    return jsonify(
        shipment=_json_shipment(shipment),
        message="India Post accepted the pickup request. This is not confirmation that the article was collected.",
        pickup_confirmed=False,
    ), 202


@shipping_bp.route("/<int:shipment_id>/manual-confirmation", methods=["POST"])
@jwt_required()
def record_manual_booking(shipment_id):
    store = _store()
    shipment = _load_shipment(store.id, shipment_id, lock=True) if store else None
    if not shipment:
        return _error("Shipment not found", 404)
    if shipment.booking_status in ("booked", "manual_confirmed"):
        return _error("A booking is already recorded for this shipment", 409)
    try:
        data = _body()
        tracking_number = _text(data.get("tracking_number"), "AWB/tracking number", 150, required=True)
        tracking_url = _safe_url(data.get("tracking_url"))
        label_url = _safe_url(data.get("label_url"))
        shipment.tracking_number = tracking_number
        shipment.tracking_url = tracking_url
        shipment.label_url = label_url
        shipment.label_id = _text(data.get("label_id"), "label ID", 150)
        shipment.external_shipment_id = _text(data.get("external_shipment_id"), "provider shipment ID", 150)
        shipment.booking_status = "manual_confirmed"
        shipment.tracking_status = "label_created"
        shipment.booked_at = datetime.now(timezone.utc)
        db.session.add(ShipmentTrackingEvent(
            shipment_id=shipment.id,
            status="label_created",
            description="Seller recorded a courier booking made outside this application.",
            source="seller_manual",
            created_by=int(get_jwt_identity()),
        ))
        _activity(shipment.order, "shipment_manually_recorded", "Seller recorded an externally booked shipment.", {"shipment_id": shipment.id})
        db.session.commit()
    except ValueError as exc:
        db.session.rollback()
        return _error(str(exc))
    return jsonify(
        shipment=_json_shipment(shipment),
        message="External booking recorded by the seller. It was not booked through this application.",
    )


@shipping_bp.route("/<int:shipment_id>/tracking", methods=["POST"])
@jwt_required()
def update_tracking(shipment_id):
    store = _store()
    shipment = _load_shipment(store.id, shipment_id, lock=True) if store else None
    if not shipment:
        return _error("Shipment not found", 404)
    try:
        data = _body()
        status = _text(data.get("status"), "tracking status", 50, required=True).lower()
        if status not in TRACKING_STATUSES:
            raise ValueError("Unsupported tracking status")
        description = _text(data.get("description"), "description", 1000)
        location = _text(data.get("location"), "location", 255)
        raw_date = data.get("occurred_at")
        if raw_date:
            if not isinstance(raw_date, str):
                raise ValueError("occurred_at must be an ISO date/time")
            try:
                occurred = datetime.fromisoformat(raw_date.replace("Z", "+00:00"))
            except ValueError:
                raise ValueError("occurred_at must be an ISO date/time") from None
            if occurred.tzinfo is None:
                raise ValueError("occurred_at must include a timezone")
        else:
            occurred = datetime.now(timezone.utc)
        event = ShipmentTrackingEvent(
            shipment_id=shipment.id, status=status,
            description=description,
            location=location,
            source="seller_manual",
            occurred_at=occurred,
            created_by=int(get_jwt_identity()),
        )
        shipment.tracking_status = status
        shipment.last_tracking_update = datetime.now(timezone.utc)
        db.session.add(event)
        _activity(shipment.order, "shipment_tracking_updated", f"Shipment tracking updated to {status}.", {"shipment_id": shipment.id, "status": status, "source": "seller_manual"})
        db.session.commit()
    except ValueError as exc:
        db.session.rollback()
        return _error(str(exc))
    return jsonify(shipment=_json_shipment(shipment), message="Seller-entered tracking update saved.")


@shipping_bp.route("/<int:shipment_id>/refresh-tracking", methods=["POST"])
@jwt_required()
def refresh_tracking(shipment_id):
    store = _store()
    shipment = _load_shipment(store.id, shipment_id) if store else None
    if not shipment:
        return _error("Shipment not found", 404)
    tracking_number = shipment.tracking_number or shipment.shipment_reference
    if not tracking_number:
        return _error("No AWB or tracking number is recorded", 409)
    data = request.get_json(silent=True) or {}
    event_date = data.get("event_date")
    if event_date:
        if not isinstance(event_date, str):
            return _error("event_date must be an ISO date (YYYY-MM-DD)")
        try:
            event_date = date.fromisoformat(event_date)
        except ValueError:
            return _error("event_date must be an ISO date (YYYY-MM-DD)")
    try:
        events = fetch_tracking(shipment.provider, tracking_number, event_date=event_date)
    except (ProviderIntegrationUnavailable, ValueError) as exc:
        return _error(str(exc), 503, provider_status=provider_status(shipment.provider))
    added = 0
    for event_data in events:
        status = event_data["status"] or shipment.tracking_status or "pending"
        occurred_at = event_data["occurred_at"]
        description = f'{event_data["description"]} [{event_data["event_code"]}]'.strip()
        duplicate = ShipmentTrackingEvent.query.filter_by(
            shipment_id=shipment.id,
            status=status,
            description=description,
            occurred_at=occurred_at,
            source="indiapost",
        ).first()
        if duplicate:
            continue
        db.session.add(ShipmentTrackingEvent(
            shipment_id=shipment.id,
            status=status,
            description=description,
            location=event_data["location"],
            source="indiapost",
            occurred_at=occurred_at,
            created_by=int(get_jwt_identity()),
        ))
        added += 1
        if event_data["status"]:
            shipment.tracking_status = status
            shipment.last_tracking_update = datetime.now(timezone.utc)
            if shipment.booking_status in ("booking_requested", "pickup_requested"):
                shipment.booking_status = "booked"
                shipment.booked_at = shipment.booked_at or occurred_at
        if event_data["event_code"] == "ITEM_BOOK":
            shipment.booking_status = "booked"
            shipment.booked_at = shipment.booked_at or datetime.now(timezone.utc)
    if events:
        shipment.tracking_number = events[-1]["article_number"]
    db.session.commit()
    return jsonify(
        shipment=_json_shipment(shipment),
        updates_found=len(events),
        updates_added=added,
        message=(
            "India Post latest-event file processed."
            if events else "No matching article event was present in the India Post latest-event file."
        ),
    )


@shipping_bp.route("/<int:shipment_id>/label", methods=["DELETE"])
@jwt_required()
def cancel_label(shipment_id):
    store = _store()
    shipment = _load_shipment(store.id, shipment_id) if store else None
    if not shipment:
        return _error("Shipment not found", 404)
    if not shipment.label_id:
        return _error("No provider label is recorded", 409)
    try:
        provider_delete_label(shipment.provider, shipment.label_id)
    except (ProviderIntegrationUnavailable, ValueError) as exc:
        return _error(str(exc), 503, provider_status=provider_status(shipment.provider))
    return _error("Provider did not confirm label cancellation", 502)
