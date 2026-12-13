"""Central SMTP sender for seller-to-customer order updates."""
import logging
import smtplib
from email.message import EmailMessage
from html import escape
from flask import current_app

logger = logging.getLogger("order_email")


def send_order_update_email(recipient, subject, body, store_name, attachment=None):
    """Send an order update using dedicated ORDER_MAIL_* credentials."""
    config = current_app.config
    username = config.get("ORDER_MAIL_USERNAME")
    password = config.get("ORDER_MAIL_PASSWORD")
    sender = config.get("ORDER_MAIL_DEFAULT_SENDER")
    if not username or not password or not sender:
        return False, "Central order-email SMTP credentials are not configured"

    message = EmailMessage()
    message["Subject"] = subject
    message["From"] = sender
    message["To"] = recipient
    message.set_content(body)
    html_body = (
        "<html><body style=\"font-family:Arial,sans-serif\">"
        f"<p>{escape(body).replace(chr(10), '<br>')}</p>"
        f"<p>{escape(store_name)}</p>"
        "</body></html>"
    )
    message.add_alternative(html_body, subtype="html")
    if attachment:
        content, filename, maintype, subtype = attachment
        message.add_attachment(
            content,
            maintype=maintype,
            subtype=subtype,
            filename=filename,
        )

    host = config.get("ORDER_MAIL_SERVER", "smtp.gmail.com")
    port = int(config.get("ORDER_MAIL_PORT", 587))
    try:
        if config.get("ORDER_MAIL_USE_SSL") or port == 465:
            with smtplib.SMTP_SSL(host, port, timeout=15) as server:
                server.login(username, password)
                server.send_message(message)
        else:
            with smtplib.SMTP(host, port, timeout=15) as server:
                server.ehlo()
                server.starttls()
                server.ehlo()
                server.login(username, password)
                server.send_message(message)
    except (smtplib.SMTPException, OSError, ValueError) as exc:
        logger.exception("Order update email failed for %s", recipient)
        return False, str(exc)[:500]
    return True, None
