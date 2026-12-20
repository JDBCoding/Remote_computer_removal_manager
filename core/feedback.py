"""Store software feedback locally and email it through an explicitly configured relay."""
import json
import logging
import os
import time
import subprocess
import sys
from pathlib import Path

from django import forms
from django.contrib import messages
from django.core.exceptions import ValidationError
from django.core.mail import EmailMessage, get_connection
from django.core.validators import validate_email
from django.db import DatabaseError
from django.shortcuts import redirect, render
from django.views.decorators.http import require_http_methods

from .models import SoftwareFeedback

logger = logging.getLogger(__name__)
CATEGORIES = SoftwareFeedback.CATEGORY_CHOICES


class FeedbackForm(forms.Form):
    category = forms.ChoiceField(label="Feedback type", choices=CATEGORIES,
                                 widget=forms.Select(attrs={"class": "form-select"}))
    subject = forms.CharField(label="Subject", max_length=120,
                              widget=forms.TextInput(attrs={"class": "form-control"}))
    message = forms.CharField(label="What would you like us to know?", max_length=2000,
                              widget=forms.Textarea(attrs={"class": "form-control", "rows": 6}))
    reply_email = forms.EmailField(label="Your email (optional, for a reply)", required=False, max_length=254,
                                  widget=forms.EmailInput(attrs={"class": "form-control", "autocomplete": "email"}))


def feedback_configuration():
    mode = os.getenv("RM_FEEDBACK_TRANSPORT", "smtp").strip().lower()
    if mode == "outlook":
        recipient = os.getenv("RM_FEEDBACK_EMAIL", "").strip()
        try:
            validate_email(recipient)
        except ValidationError:
            return None
        return ("outlook", recipient) if sys.platform == "win32" else None
    if mode != "smtp":
        return None
    host = os.getenv("RM_SMTP_HOST", "").strip()
    sender = os.getenv("RM_SMTP_FROM", "").strip()
    recipient = os.getenv("RM_FEEDBACK_EMAIL", "").strip()
    if not all((host, sender, recipient)):
        return None
    try:
        validate_email(sender)
        validate_email(recipient)
        port = int(os.getenv("RM_SMTP_PORT", "587"))
        if not 1 <= port <= 65535:
            return None
    except (ValidationError, ValueError):
        return None
    return host, port, sender, recipient


def send_feedback_email(feedback, config):
    body = (f"Feedback ID: {feedback.pk}\n"
            f"Feedback type: {feedback.get_category_display()}\n"
            f"Subject: {feedback.subject}\n\n"
            f"{feedback.message}")
    if feedback.reply_email:
        body += f"\n\nReply email: {feedback.reply_email}"
    if len(config) == 2 and config[0] == "outlook":
        send_outlook(config[1], body)
        return
    host, port, sender, recipient = config
    with get_connection(backend="django.core.mail.backends.smtp.EmailBackend",
                        host=host, port=port,
                        username=os.getenv("RM_SMTP_USER", ""),
                        password=os.getenv("RM_SMTP_PASSWORD", ""),
                        use_tls=True, timeout=10) as connection:
        email = EmailMessage("Removal Manager: software feedback", body, sender,
                             [recipient], connection=connection,
                             reply_to=[feedback.reply_email] if feedback.reply_email else None)
        if email.send() != 1:
            raise OSError("Feedback delivery did not complete")



class DeliveryUncertain(OSError):
    """The mail client may have accepted the message; do not retry blindly."""


# Fixed script; all message data travels as JSON on stdin, never as executable code.
OUTLOOK_SCRIPT = r"""
$ErrorActionPreference = 'Stop'
try {
    $data = [Console]::In.ReadToEnd() | ConvertFrom-Json
    $outlook = New-Object -ComObject Outlook.Application
    $mail = $outlook.CreateItem(0)
    $mail.To = $data.recipient
    $mail.Subject = 'Removal Manager: software feedback'
    $mail.Body = $data.body
    if (-not $mail.Recipients.ResolveAll()) { throw 'Recipient not resolved' }
} catch { exit 2 }
try { $mail.Send() } catch { exit 3 }
exit 0
"""


def send_outlook(recipient, body):
    executable = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe"
    try:
        result = subprocess.run(
            [str(executable), "-NoLogo", "-NoProfile", "-NonInteractive", "-Command", OUTLOOK_SCRIPT],
            input=json.dumps({"recipient": recipient, "body": body}, ensure_ascii=True),
            encoding="ascii", errors="replace", capture_output=True, timeout=30,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except subprocess.TimeoutExpired as exc:
        raise DeliveryUncertain("Outlook submission timed out") from exc
    if result.returncode == 2:
        raise OSError("Outlook could not prepare the message")
    if result.returncode != 0:
        raise DeliveryUncertain("Outlook submission could not be confirmed")


@require_http_methods(["GET", "POST"])
def contact(request):
    config = feedback_configuration()
    form = FeedbackForm(request.POST if request.method == "POST" else None)
    error = ""
    status = 200
    if request.method == "POST":
        if not form.is_valid():
            status = 400
        # Preserve the per-session cooldown for accidental repeat submissions.
        elif time.time() - request.session.get("feedback_sent_at", 0) < 30:
            error = "Please wait 30 seconds before sending another message."
            status = 429
        else:
            # Save first. Email availability must never prevent local feedback collection.
            try:
                feedback = SoftwareFeedback.objects.create(
                    **form.cleaned_data, email_status="pending" if config else "not_configured")
            except DatabaseError:
                logger.warning("Software feedback could not be saved.")
                error = "Your feedback could not be saved. Please try again later."
                status = 503
            else:
                request.session["feedback_sent_at"] = time.time()
                if not config:
                    messages.success(request, f"Your feedback was saved (#{feedback.pk}). Thank you!")
                else:
                    try:
                        send_feedback_email(feedback, config)
                    except DeliveryUncertain:
                        logger.warning("Software feedback email submission could not be confirmed.")
                        email_status = "pending"
                        messages.warning(request, f"Your feedback was saved (#{feedback.pk}), but email submission could not be confirmed. No need to submit again.")
                    except (OSError, ValueError):
                        logger.warning("Software feedback email delivery failed.")
                        email_status = "failed"
                        messages.warning(request, f"Your feedback was saved (#{feedback.pk}), but the email could not be sent. No need to submit again.")
                    else:
                        email_status = "sent"
                        messages.success(request, f"Your feedback was saved and emailed (#{feedback.pk}). Thank you!")
                    try:
                        SoftwareFeedback.objects.filter(pk=feedback.pk).update(email_status=email_status)
                    except DatabaseError:
                        logger.warning("Software feedback email status could not be recorded.")
                return redirect("contact")
    return render(request, "core/contact.html",
                  {"form": form, "feedback_available": config is not None, "error": error}, status=status)
