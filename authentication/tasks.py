import logging
import threading
import requests
from django.conf import settings
from django.core.mail import send_mail

try:
    from celery import shared_task
except ImportError:
    # Graceful fallback if celery is not installed yet
    def shared_task(func):
        func.delay = lambda *args, **kwargs: func(*args, **kwargs)
        return func

logger = logging.getLogger(__name__)


def _deliver_otp_email(email, otp):
    """
    Delivers login OTP via:
    1. Brevo HTTP API (if BREVO_API_KEY is configured) - works on Render Free Tier
    2. Resend HTTP API (if RESEND_API_KEY is configured) - works on Render Free Tier
    3. Django SMTP send_mail fallback (uses EMAIL_TIMEOUT=10)
    Never raises to caller so HTTP login requests never hang or crash.
    """
    subject = "Your Login OTP - Hotel CRM"
    message = (
        f"Hello,\n\n"
        f"Your One-Time Password (OTP) for login is: {otp}\n\n"
        f"This OTP is valid for 5 minutes. Please do not share it with anyone.\n\n"
        f"Best regards,\n"
        f"Hotel CRM Team"
    )
    from_email = getattr(settings, "DEFAULT_FROM_EMAIL", settings.EMAIL_HOST_USER)

    try:
        brevo_key = getattr(settings, "BREVO_API_KEY", "")
        resend_key = getattr(settings, "RESEND_API_KEY", "")

        if brevo_key:
            resp = requests.post(
                "https://api.brevo.com/v3/smtp/email",
                headers={
                    "api-key": brevo_key,
                    "Content-Type": "application/json",
                },
                json={
                    "sender": {"name": "Hotel CRM", "email": from_email},
                    "to": [{"email": email}],
                    "subject": subject,
                    "textContent": message,
                },
                timeout=10,
            )
            resp.raise_for_status()
            logger.info(f"OTP sent via Brevo HTTP API to: {email}")
            return True

        if resend_key:
            resp = requests.post(
                "https://api.resend.com/emails",
                headers={
                    "Authorization": f"Bearer {resend_key}",
                    "Content-Type": "application/json",
                },
                json={
                    "from": from_email,
                    "to": [email],
                    "subject": subject,
                    "text": message,
                },
                timeout=10,
            )
            resp.raise_for_status()
            logger.info(f"OTP sent via Resend HTTP API to: {email}")
            return True

        send_mail(
            subject=subject,
            message=message,
            from_email=from_email,
            recipient_list=[email],
            fail_silently=False,
        )
        logger.info(f"OTP sent via SMTP to email: {email}")
        return True
    except Exception as exc:
        logger.error(f"Failed to send OTP email to {email}: {str(exc)}")
        return False


@shared_task
def send_otp_email_task(email, otp):
    """
    Sends login OTP to the user's email without blocking the HTTP request.
    When CELERY_TASK_ALWAYS_EAGER=True, dispatches in a background daemon thread
    so Render's free tier never buffers/times out waiting on SMTP.
    """
    if getattr(settings, "CELERY_TASK_ALWAYS_EAGER", False):
        threading.Thread(
            target=_deliver_otp_email,
            args=(email, otp),
            daemon=True,
        ).start()
        return True

    return _deliver_otp_email(email, otp)
