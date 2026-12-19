"""Background deletion-review notification using an explicitly configured approved SMTP relay."""
import logging
import os
from django.core.mail import get_connection, EmailMessage
from django.db import close_old_connections
from django.utils import timezone
from .models import Part

logger = logging.getLogger(__name__)


def deliver_pending():
    host = os.getenv("RM_SMTP_HOST")
    sender = os.getenv("RM_SMTP_FROM")
    recipient = os.getenv("RM_REVIEW_EMAIL")
    if not all((host, sender, recipient)):
        return
    with get_connection(backend="django.core.mail.backends.smtp.EmailBackend",
                        host=host, port=int(os.getenv("RM_SMTP_PORT", "587")),
                        username=os.getenv("RM_SMTP_USER", ""),
                        password=os.getenv("RM_SMTP_PASSWORD", ""),
                        use_tls=True, timeout=15) as connection:
        for part in Part.objects.filter(deletion_flagged_at__isnull=False, deletion_notified_at__isnull=True).order_by("deletion_flagged_at")[:50]:
            # Do not transmit aircraft part data or free-text reasons in email.
            message = EmailMessage("Removal Manager: deletion review requested",
                                   "A part has been flagged for deletion. Open Removal Manager's administrator dashboard to review it.",
                                   sender, [recipient], connection=connection)
            if message.send() == 1:
                Part.objects.filter(pk=part.pk, deletion_flagged_at=part.deletion_flagged_at,
                                    deletion_notified_at__isnull=True).update(deletion_notified_at=timezone.now())


def notification_worker(stop):
    while not stop.is_set():
        try:
            close_old_connections()
            deliver_pending()
        except Exception:
            logger.warning("Deletion notification delivery failed; pending requests will be retried.")
        finally:
            close_old_connections()
        stop.wait(300)
