"""Carrier capability reporting and documented India Post integrations."""
import json
import re
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from decimal import Decimal
from urllib.parse import urlparse
from zoneinfo import ZoneInfo

import requests
from flask import current_app

PROVIDERS = {
    "dtdc": {
        "name": "DTDC",
        "website": "https://www.dtdc.com/in/",
        "tracking_page": "https://www.dtdc.com/track-your-shipment/",
    },
    "indiapost": {
        "name": "India Post",
        "website": "https://www.indiapost.gov.in/",
        "tracking_page": "https://www.indiapost.gov.in/",
    },
}
INDIAPOST_SERVICES = {"SP", "BP", "RL", "RP", "FD", "FM", "FL", "FP", "FT"}
INDIAPOST_TRACKING_EVENTS = {
    "ITEM_BOOK": "label_created",
    "ITEM_PICKUP": "picked_up",
    "ITEM_DISPATCH": "in_transit",
    "ITEM_DELIVERY": "delivered",
    "ITEM_NONDELIVER": "delivery_issue",
    "ITEM_ONHOLD": "delivery_issue",
    "ITEM_RETURN": "returned_to_seller",
}


class ProviderIntegrationUnavailable(Exception):
    """Raised when an integration is not configured or its contract rejects a call."""


def _config(name, default=""):
    return str(current_app.config.get(name, default) or "").strip()


def _endpoint(name):
    value = _config(name)
    parsed = urlparse(value)
    if parsed.scheme != "https" or not parsed.netloc:
        raise ProviderIntegrationUnavailable(
            "India Post endpoint is not configured with a valid HTTPS URL"
        )
    return value


def _request_timeout():
    try:
        return max(1, min(int(current_app.config.get("INDIAPOST_API_TIMEOUT", 20)), 60))
    except (TypeError, ValueError):
        return 20


def _post_json(url_name, payload):
    url = _endpoint(url_name)
    try:
        response = requests.post(url, json=payload, timeout=_request_timeout())
        response.raise_for_status()
        return response.json()
    except requests.RequestException as exc:
        current_app.logger.warning("India Post request failed for %s: %s", url_name, exc)
        raise ProviderIntegrationUnavailable("India Post service request failed; check the configured endpoint and account access") from None
    except ValueError:
        raise ProviderIntegrationUnavailable("India Post returned an invalid JSON response") from None


def provider_status(provider):
    if provider not in PROVIDERS:
        raise ValueError("Unsupported shipping provider")
    details = PROVIDERS[provider]
    if provider == "indiapost":
        booking_configured = all(_config(name) for name in (
            "INDIAPOST_CUSTOMER_ID",
            "INDIAPOST_BOOKING_OFFICE_ID",
            "INDIAPOST_CONTRACT_NUMBER",
            "INDIAPOST_SERVICE_CODE",
        ))
        status_configured = bool(_config("INDIAPOST_CUSTOMER_ID"))
        pickup_configured = all(_config(name) for name in (
            "INDIAPOST_PICKUP_USERNAME",
            "INDIAPOST_PICKUP_PASSWORD",
        ))
        message = (
            "Documented PIN validation and tariff endpoints are wired. Manifest upload and "
            "status-file polling need your DoP account details; pickup GraphQL needs its separate "
            "credentials. Label generation and cancellation are not specified by the supplied document."
        )
        return {
            "id": provider,
            "name": details["name"],
            "status": "configured" if booking_configured else "partially_configured",
            "api_ready": booking_configured,
            "capabilities": {
                "pincode_validation": True,
                "tariff": True,
                "manifest_booking": booking_configured,
                "status_file_tracking": status_configured,
                "label_generation": False,
                "label_cancellation": False,
                "pickup_graphql": pickup_configured,
            },
            "website": details["website"],
            "tracking_page": details["tracking_page"],
            "message": message,
        }
    return {
        "id": provider,
        "name": details["name"],
        "status": "not_connected",
        "api_ready": False,
        "capabilities": {
            "booking": False,
            "tracking": False,
            "label_generation": False,
            "label_cancellation": False,
        },
        "website": details["website"],
        "tracking_page": details["tracking_page"],
        "message": (
            "DTDC booking, labels and tracking require your account-specific partner API contract "
            "and credentials."
        ),
    }


def validate_indiapost_pincode(pincode):
    query = str(pincode or "").strip()
    if not re.fullmatch(r"(?:\d{6}|[A-Za-z][A-Za-z .'-]{1,79})", query):
        raise ValueError("Enter a six-digit PIN code or a post office name")
    result = _post_json("INDIAPOST_PINCODE_URL", {"Input_Pincode": query})
    if not isinstance(result, list) or not result:
        raise ProviderIntegrationUnavailable("India Post returned no PIN code validation result")
    return result


def lookup_pincode_location(pincode):
    query = str(pincode or "").strip()
    if not re.fullmatch(r"\d{6}", query):
        raise ValueError("Enter a valid six-digit PIN code")
    try:
        # api.postalpincode.in resets bare Python-UA connections; send a browser-like header.
        response = requests.get(
            f"https://api.postalpincode.in/pincode/{query}",
            timeout=_request_timeout(),
            headers={
                "User-Agent": (
                    "Mozilla/5.0 (compatible; SellerPlatform/1.0; "
                    "+https://localhost) AppleWebKit/537.36 "
                    "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
                ),
                "Accept": "application/json",
            },
        )
        response.raise_for_status()
        result = response.json()
    except requests.RequestException:
        current_app.logger.warning("PIN code location lookup request failed")
        raise ProviderIntegrationUnavailable("PIN code lookup service is unavailable") from None
    except ValueError:
        raise ProviderIntegrationUnavailable("PIN code lookup service returned an invalid response") from None
    if not isinstance(result, list) or not result or not isinstance(result[0], dict):
        raise ProviderIntegrationUnavailable("PIN code lookup service returned an unexpected response")
    offices = result[0].get("PostOffice")
    if result[0].get("Status") != "Success" or not isinstance(offices, list) or not offices:
        raise ValueError("No post offices were found for this PIN code")
    office = next((item for item in offices if isinstance(item, dict)), None)
    if not office:
        raise ValueError("No post offices were found for this PIN code")
    district = str(office.get("District") or "").strip()
    state = str(office.get("State") or "").strip()
    city = (
        str(office.get("Block") or "").strip()
        or str(office.get("Division") or "").strip()
        or str(office.get("Name") or "").strip()
        or district
    )
    if not district or not state:
        raise ProviderIntegrationUnavailable("PIN code lookup did not include district and state")
    return {"city": city, "district": district, "state": state}


def quote_indiapost_tariff(payload):
    required = ("service", "sourcepin", "destinationpin", "weight", "length", "breadth", "height")
    missing = [key for key in required if payload.get(key) in (None, "")]
    if missing:
        raise ValueError("Missing India Post tariff fields: " + ", ".join(missing))
    service = str(payload["service"]).upper()
    if service not in INDIAPOST_SERVICES:
        raise ValueError("Unsupported India Post service code")
    if not re.fullmatch(r"\d{6}", str(payload["sourcepin"])):
        raise ValueError("Source PIN code must contain six digits")
    destination = str(payload["destinationpin"]).upper()
    if not (re.fullmatch(r"\d{6}", destination) or re.fullmatch(r"[A-Z]{2}", destination)):
        raise ValueError("Destination must be a six-digit PIN code or two-letter country code")
    international = service in {"FD", "FM", "FL", "FP", "FT"}
    if international != bool(re.fullmatch(r"[A-Z]{2}", destination)):
        raise ValueError("International services require a two-letter destination country code; domestic services require a six-digit PIN")
    normalized = {"service": service, "sourcepin": str(payload["sourcepin"]), "destinationpin": destination}
    for key in ("weight", "length", "breadth", "height"):
        try:
            value = Decimal(str(payload[key]))
        except (ArithmeticError, TypeError, ValueError):
            raise ValueError(f"{key} must be a valid positive number") from None
        if not value.is_finite() or value <= 0:
            raise ValueError(f"{key} must be a valid positive number")
        normalized[key] = format(value, "f")
    dimensions = [Decimal(normalized[key]) for key in ("length", "breadth", "height")]
    if any(dimension > 150 for dimension in dimensions) or sum(dimensions) > 300:
        raise ValueError("India Post dimensions require each side to be at most 150 cm and the total to be at most 300 cm")
    result = _post_json("INDIAPOST_TARIFF_URL", normalized)
    if not isinstance(result, (list, dict)):
        raise ProviderIntegrationUnavailable("India Post returned an unexpected tariff response")
    return result


def _add(parent, tag, value, limit, required=True):
    text = str(value or "").strip()
    if required and not text:
        raise ValueError(f"India Post booking requires {tag}")
    if len(text) > limit:
        raise ValueError(f"India Post booking field {tag} must be at most {limit} characters")
    child = ET.SubElement(parent, tag)
    child.text = text
    return child


def _manifest_xml(shipment):
    order = shipment.order
    article_number = str(shipment.shipment_reference or "").strip()
    if not re.fullmatch(r"[A-Za-z0-9]{1,13}", article_number):
        raise ValueError("Set the India Post article number (up to 13 letters or digits) before booking")
    if (order.shipping_country or "").casefold() not in ("india", "in"):
        raise ValueError("India Post domestic manifest booking requires an India recipient address")
    if not re.fullmatch(r"\d{6}", str(order.shipping_pincode or "")):
        raise ValueError("India Post requires a valid six-digit recipient PIN code")

    root = ET.Element("BookingManifest")
    detail = ET.SubElement(root, "manifestDetail")
    address = ET.SubElement(detail, "consigneeAddress")
    _add(address, "name", order.shipping_name, 50)
    address_lines = [
        part.strip()
        for line in (order.shipping_address or "").splitlines()
        for part in line.split(",")
        if part.strip()
    ]
    if not address_lines:
        raise ValueError("India Post booking requires recipient address")
    _add(address, "address1", address_lines[0], 100)
    _add(address, "address2", address_lines[1] if len(address_lines) > 1 else "", 100, required=False)
    _add(address, "address3", address_lines[2] if len(address_lines) > 2 else "", 100, required=False)
    _add(address, "city", order.shipping_city, 50)
    _add(address, "pincode", order.shipping_pincode, 6)
    _add(address, "CountryCode", "IN", 2)
    mobile = re.sub(r"\D", "", str(order.shipping_phone or ""))[-15:]
    _add(address, "MobileNo", mobile, 15, required=False)

    package_info = ET.SubElement(detail, "shipmentPackageInfo")
    _add(package_info, "articleNumber", article_number, 13)
    _add(package_info, "referenceNumber", order.order_number, 50)
    is_cod = (order.payment_method or "").casefold() == "cod"
    _add(package_info, "ShipmentMethodOfPayment", "COD" if is_cod else "CONTRACT", 10)
    cod = ET.SubElement(package_info, "CashOnDeliveryCharge")
    _add(cod, "chargeOrAllowance", "CHARGE", 10)
    cod_value = Decimal(order.total_amount or 0) if is_cod else Decimal("0")
    amount = ET.SubElement(cod, "monetaryAmount", {"currencyISOCode": "INR"})
    amount.text = f"{cod_value:.2f}"
    if not shipment.parcels:
        raise ValueError("India Post booking requires at least one parcel")
    weight_kg = sum(
        (Decimal(parcel.weight) / Decimal("1000") if parcel.weight_unit == "g" else Decimal(parcel.weight)
         for parcel in shipment.parcels),
        Decimal("0"),
    )
    if weight_kg <= 0 or weight_kg > Decimal("999.999"):
        raise ValueError("India Post article weight must be greater than 0 and no more than 999.999 kg")
    gross_weight = ET.SubElement(package_info, "shipmentPackageActualGrossWeight")
    weight = ET.SubElement(gross_weight, "weightValue", {"unitOfMeasure": "KG"})
    weight.text = f"{weight_kg:.3f}"
    _add(package_info, "insuredValue", "0.00", 13)
    _add(package_info, "ProofOfDelivery", "N", 1)
    return ET.tostring(root, encoding="utf-8", xml_declaration=True), article_number


def prepare_indiapost_manifest(shipment):
    required = {
        "INDIAPOST_CUSTOMER_ID": "India Post Customer ID",
        "INDIAPOST_BOOKING_OFFICE_ID": "India Post booking office ID",
        "INDIAPOST_CONTRACT_NUMBER": "India Post contract number",
        "INDIAPOST_SERVICE_CODE": "India Post service code",
    }
    missing = [label for key, label in required.items() if not _config(key)]
    if missing:
        raise ProviderIntegrationUnavailable("Configure " + ", ".join(missing) + " to enable India Post manifest booking")
    if not re.fullmatch(r"\d{10}", _config("INDIAPOST_CUSTOMER_ID")):
        raise ProviderIntegrationUnavailable("India Post Customer ID must be the assigned 10-digit ID")
    if not re.fullmatch(r"[A-Za-z0-9]{1,13}", _config("INDIAPOST_BOOKING_OFFICE_ID")):
        raise ProviderIntegrationUnavailable("India Post booking office ID must be 1 to 13 letters or digits")
    if not re.fullmatch(r"[A-Za-z0-9]{1,13}", _config("INDIAPOST_CONTRACT_NUMBER")):
        raise ProviderIntegrationUnavailable("India Post contract number must be 1 to 13 letters or digits")
    service = _config("INDIAPOST_SERVICE_CODE").upper()
    if service not in INDIAPOST_SERVICES:
        raise ProviderIntegrationUnavailable("India Post service code must be one of: " + ", ".join(sorted(INDIAPOST_SERVICES)))

    xml_data, article_number = _manifest_xml(shipment)
    reference = re.sub(r"[^A-Za-z0-9-]", "", str(shipment.order.order_number))[:50] or str(shipment.id)
    file_date = datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S")
    filename = "_".join((
        _config("INDIAPOST_BOOKING_OFFICE_ID"),
        _config("INDIAPOST_CUSTOMER_ID"),
        _config("INDIAPOST_CONTRACT_NUMBER"),
        service,
        reference,
        file_date,
    )) + ".xml"
    url = _endpoint("INDIAPOST_BOOKING_URL")
    return {
        "article_number": article_number,
        "filename": filename,
        "url": url,
        "xml": xml_data,
    }


def submit_indiapost_manifest(manifest):
    try:
        response = requests.post(
            manifest["url"],
            data=manifest["xml"],
            headers={
                "Content-Type": "application/xml; charset=utf-8",
                "Accept": "application/xml, text/xml",
                "Content-Disposition": f'attachment; filename="{manifest["filename"]}"',
            },
            timeout=_request_timeout(),
        )
        response.raise_for_status()
    except requests.RequestException as exc:
        current_app.logger.warning("India Post manifest upload failed: %s", exc)
        raise ProviderIntegrationUnavailable(
            "India Post did not accept the manifest upload; verify the URL, public-IP whitelist and onboarding requirements"
        ) from None
    return {
        "article_number": manifest["article_number"],
        "filename": manifest["filename"],
        "response_status": response.status_code,
        "message": "Manifest accepted for processing; wait for India Post booking confirmation in a status file.",
    }


def book_shipment(provider, shipment):
    if provider != "indiapost":
        provider_status(provider)
        raise ProviderIntegrationUnavailable(
            "Carrier booking is unavailable until the provider's official account-specific API contract and credentials are configured"
        )
    return submit_indiapost_manifest(prepare_indiapost_manifest(shipment))


def prepare_indiapost_pickup(article_number):
    username = _config("INDIAPOST_PICKUP_USERNAME")
    password = _config("INDIAPOST_PICKUP_PASSWORD")
    if not username or not password:
        raise ProviderIntegrationUnavailable(
            "Configure India Post pickup username and password to request a pickup"
        )
    article_number = str(article_number or "").strip()
    if not re.fullmatch(r"[A-Za-z0-9]{1,13}", article_number):
        raise ValueError("India Post article number is required")
    url = _endpoint("INDIAPOST_PICKUP_URL")
    return {
        "article_number": article_number,
        "url": url,
        "username": username,
        "password": password,
        "client_id": _config("INDIAPOST_PICKUP_CLIENT_ID"),
        "client_secret": _config("INDIAPOST_PICKUP_CLIENT_SECRET"),
        "scope": _config("INDIAPOST_PICKUP_SCOPE"),
    }


def request_indiapost_pickup(article_number, prepared=None):
    prepared = prepared or prepare_indiapost_pickup(article_number)
    article_number = prepared["article_number"]
    url = prepared["url"]
    login_query = (
        "query Login($password: String!, $username: String!, $scope: String = \"\", "
        "$client_secret: String = \"\", $client_id: String = \"\") { "
        "login(password: $password, username: $username, client_id: $client_id, "
        "client_secret: $client_secret, scope: $scope) { access_token refresh_token "
        "error user_id expires_in token_type } }"
    )
    variables = {
        "username": prepared["username"],
        "password": prepared["password"],
        "client_id": prepared["client_id"],
        "client_secret": prepared["client_secret"],
        "scope": prepared["scope"],
    }
    try:
        response = requests.post(
            url,
            json={"query": login_query, "variables": variables},
            timeout=_request_timeout(),
        )
        response.raise_for_status()
        login_data = (response.json().get("data") or {}).get("login") or {}
    except (requests.RequestException, ValueError, AttributeError, TypeError):
        current_app.logger.warning("India Post pickup authentication failed")
        raise ProviderIntegrationUnavailable("India Post pickup authentication failed; verify the account credentials and GraphQL contract") from None
    access_token = login_data.get("access_token")
    login_id = login_data.get("user_id")
    if login_data.get("error") or not access_token or login_id is None:
        raise ProviderIntegrationUnavailable(
            str(login_data.get("error") or "India Post did not return a pickup access token and user ID")
        )
    token_type = login_data.get("token_type") or "Bearer"

    mutation = (
        "mutation { insert_Pickup(objects: [{ArticleID: "
        + json.dumps(article_number)
        + ", LoginID: "
        + json.dumps(str(login_id))
        + "}]) { returning { ArticleID } } }"
    )
    try:
        response = requests.post(
            url,
            json={"query": mutation},
            headers={"Authorization": f"{token_type} {access_token}"},
            timeout=_request_timeout(),
        )
        response.raise_for_status()
        body = response.json()
    except (requests.RequestException, ValueError, AttributeError, TypeError):
        current_app.logger.warning("India Post pickup mutation failed")
        raise ProviderIntegrationUnavailable("India Post pickup request failed; verify the GraphQL mutation contract") from None
    errors = body.get("errors") if isinstance(body, dict) else None
    if errors:
        messages = [str(error.get("message", "India Post GraphQL error")) for error in errors if isinstance(error, dict)]
        raise ProviderIntegrationUnavailable("; ".join(messages) or "India Post rejected the pickup request")
    returning = (((body.get("data") or {}).get("insert_Pickup") or {}).get("returning") or [])
    if not any(str(row.get("ArticleID", "")).casefold() == article_number.casefold() for row in returning):
        raise ProviderIntegrationUnavailable("India Post did not confirm the requested article in its pickup response")
    return {"article_number": article_number, "pickup_requested": True}


def fetch_tracking(provider, tracking_number, event_date=None):
    if provider != "indiapost":
        provider_status(provider)
        raise ProviderIntegrationUnavailable(
            "Live carrier tracking is unavailable until the provider's official tracking API contract and credentials are configured"
        )
    customer_id = _config("INDIAPOST_CUSTOMER_ID")
    if not customer_id:
        raise ProviderIntegrationUnavailable("Configure the India Post Customer ID to download status files")
    article_number = str(tracking_number or "").strip()
    if not article_number:
        raise ValueError("India Post article number is required")
    when = event_date or datetime.now(ZoneInfo("Asia/Kolkata")).date()
    if isinstance(when, datetime):
        when = when.date()
    url = _endpoint("INDIAPOST_STATUS_URL")
    params = {
        "Cust_Id": customer_id,
        "Event_Code": "LE",
        "Event_Date": when.strftime("%d%m%Y"),
    }
    try:
        response = requests.get(url, params=params, timeout=_request_timeout())
        response.raise_for_status()
    except requests.RequestException as exc:
        current_app.logger.warning("India Post status-file download failed: %s", exc)
        raise ProviderIntegrationUnavailable(
            "India Post status file could not be downloaded; verify account access and the configured public-IP whitelist"
        ) from None
    try:
        root = ET.fromstring(response.content)
    except ET.ParseError:
        raise ProviderIntegrationUnavailable("India Post status endpoint did not return a valid XML file") from None
    requested = article_number.casefold()
    events = []
    for article in root.iter():
        if article.tag.rsplit("}", 1)[-1].casefold() != "articledetails":
            continue
        values = {
            child.tag.rsplit("}", 1)[-1].casefold(): (child.text or "").strip()
            for child in list(article)
        }
        returned_number = values.get("articlenumber", "")
        if returned_number.casefold() != requested:
            continue
        code = values.get("eventcode", "").upper()
        occurred_at = _india_event_datetime(values.get("eventdate"), values.get("eventtime"))
        events.append({
            "article_number": returned_number,
            "event_code": code,
            "status": INDIAPOST_TRACKING_EVENTS.get(code),
            "description": values.get("eventdescription") or code or "India Post status update",
            "location": values.get("eventofficename") or None,
            "occurred_at": occurred_at,
        })
    return events


def _india_event_datetime(event_date, event_time):
    try:
        parsed_date = datetime.strptime(event_date, "%d%m%Y").date()
        parsed_time = datetime.strptime(event_time or "000000", "%H%M%S").time()
        return datetime.combine(parsed_date, parsed_time, ZoneInfo("Asia/Kolkata"))
    except (TypeError, ValueError):
        return datetime.now(timezone.utc)


def delete_label(provider, label_id):
    if provider == "indiapost":
        provider_status(provider)
        raise ProviderIntegrationUnavailable(
            "The supplied India Post document does not define a label-generation or label-cancellation API"
        )
    provider_status(provider)
    raise ProviderIntegrationUnavailable(
        "Carrier label cancellation is unavailable until the provider's official label API contract and credentials are configured"
    )
