"""Validation helpers for seller payment instructions and uploaded QR images."""
import base64
import binascii
import re


MAX_QR_IMAGE_BYTES = 1024 * 1024
_IMAGE_SIGNATURES = {
    "image/png": (b"\x89PNG\r\n\x1a\n",),
    "image/jpeg": (b"\xff\xd8\xff",),
    "image/webp": (b"RIFF",),
}


def validate_payment_setup(data, *, existing_image=None):
    """Return normalized payment fields or raise ValueError with a user-safe message."""
    details = data.get("payment_account_details", "")
    message = data.get("payment_request_message", "")
    if details is None:
        details = ""
    if message is None:
        message = ""
    if not isinstance(details, str) or len(details.strip()) > 4000:
        raise ValueError("Payment account details must be text up to 4000 characters")
    if not isinstance(message, str) or len(message.strip()) > 2000:
        raise ValueError("Payment request message must be text up to 2000 characters")

    image = data.get("payment_qr_image", existing_image)
    if image in (None, ""):
        image = None
    elif not isinstance(image, str):
        raise ValueError("Payment QR image must be an uploaded image")
    else:
        match = re.fullmatch(r"data:(image/(?:png|jpeg|webp));base64,([A-Za-z0-9+/]+={0,2})", image)
        if len(image) > (MAX_QR_IMAGE_BYTES * 4 // 3) + 128 or not match:
            raise ValueError("Upload a PNG, JPEG, or WebP QR image no larger than 1 MB")
        mime_type, encoded = match.groups()
        try:
            content = base64.b64decode(encoded, validate=True)
        except (binascii.Error, ValueError):
            raise ValueError("The payment QR image is invalid") from None
        if not content or len(content) > MAX_QR_IMAGE_BYTES:
            raise ValueError("Payment QR images must be no larger than 1 MB")
        if mime_type == "image/webp":
            valid_signature = content.startswith(b"RIFF") and content[8:12] == b"WEBP"
        else:
            valid_signature = any(content.startswith(signature) for signature in _IMAGE_SIGNATURES[mime_type])
        if not valid_signature:
            raise ValueError("The selected file does not match its image format")

    return {
        "payment_account_details": details.strip() or None,
        "payment_qr_image": image,
        "payment_request_message": message.strip() or None,
    }
