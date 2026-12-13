import logging
import smtplib

from email.message import EmailMessage
from html import escape

from app.config import Config


logger = logging.getLogger("email")


def send_email_otp(email, otp,store_name):
    """Send password-reset OTP through SMTP."""

    try:
        # Read SMTP settings from config.py
        smtp_server = Config.MAIL_SERVER
        smtp_port = Config.MAIL_PORT
        smtp_username = Config.MAIL_USERNAME
        smtp_password = Config.MAIL_PASSWORD
        sender = Config.MAIL_DEFAULT_SENDER

        # Create email
        message = EmailMessage()

        message["Subject"] = f"{store_name.upper()} - Password Reset OTP"
        message["From"] = sender
        message["To"] = email

        # Plain text version
        message.set_content(
            f"""
Hello,

We received a request to reset your {store_name.upper()} account password.

Your OTP is: {otp}

This OTP expires in 10 minutes.

If you did not request this password reset, please ignore this email.

Regards,
{store_name.upper()} Team
"""
        )

        # HTML version
        message.add_alternative(
            f"""
            <html>
                <body style="font-family: Arial, sans-serif;">
                    <h2>Venwey Password Reset</h2>

                    <p>Hello,</p>

                    <p>
                        Use the following OTP to reset your password:
                    </p>

                    <h1 style="letter-spacing: 8px;">
                        {escape(str(otp))}
                    </h1>

                    <p>This OTP expires in 10 minutes.</p>

                    <p>
                        If you did not request this, ignore this email.
                    </p>

                    <p>Regards,<br>{escape(str(store_name.upper()))} Team</p>
                </body>
            </html>
            """,
            subtype="html"
        )

        # Connect to SMTP server
        if smtp_port == 465:
            with smtplib.SMTP_SSL(
                smtp_server, smtp_port, timeout=10
            ) as server:
                server.login(smtp_username, smtp_password)
                server.send_message(message)

        else:
            with smtplib.SMTP(
                smtp_server, smtp_port, timeout=10
            ) as server:
                server.ehlo()
                server.starttls()
                server.ehlo()

                server.login(smtp_username, smtp_password)
                server.send_message(message)

        logger.info("OTP email sent successfully to %s", email)

        return True

    except Exception:
        logger.exception("Failed to send OTP email to %s", email)
        return False