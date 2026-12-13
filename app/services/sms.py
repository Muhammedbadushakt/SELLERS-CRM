import logging

from app.config import Config

logger = logging.getLogger("sms")


def send_sms_otp(phone, otp):
    """Plug in your SMS provider here (MSG91, Twilio, Fast2SMS...)."""
    if getattr(Config, "DEBUG", False):
        # Dev only: no SMS provider yet, so the OTP is printed in the server console.
        logger.warning("DEV SMS OTP for %s: %s", phone, otp)
    # TODO: call provider
    return True
