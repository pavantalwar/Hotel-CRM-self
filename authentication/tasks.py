import logging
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


@shared_task
def send_otp_email_task(email, otp):
    """
    Celery task to send login OTP to the user's email asynchronously.
    """
    subject = "Your Login OTP - Hotel CRM"
    message = (
        f"Hello,\n\n"
        f"Your One-Time Password (OTP) for login is: {otp}\n\n"
        f"This OTP is valid for 5 minutes. Please do not share it with anyone.\n\n"
        f"Best regards,\n"
        f"Hotel CRM Team"
    )
    from_email = settings.EMAIL_HOST_USER
    recipient_list = [email]

    try:
        send_mail(
            subject=subject,
            message=message,
            from_email=from_email,
            recipient_list=recipient_list,
            fail_silently=False,
        )
        logger.info(f"OTP sent successfully to email: {email}")
        return True
    except Exception as exc:
        logger.error(f"Failed to send OTP email to {email}: {str(exc)}")
        raise exc
