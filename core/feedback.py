"""Contact form: email software feedback only through an explicitly configured relay."""
import logging
import os
import time

from django import forms
from django.contrib import messages
from django.core.exceptions import ValidationError
from django.core.mail import EmailMessage, get_connection
from django.core.validators import validate_email
from django.shortcuts import redirect, render
from django.views.decorators.http import require_http_methods

logger = logging.getLogger(__name__)
CATEGORIES = (
    ("bug", "Something isn't working"),
    ("idea", "Improvement or feature idea"),
    ("other", "General feedback"),
)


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


@require_http_methods(["GET", "POST"])
def contact(request):
    config = feedback_configuration()
    form = FeedbackForm(request.POST if request.method == "POST" else None)
    error = ""
    status = 200
    if request.method == "POST":
        if config is None:
            error = "Feedback email is not configured on this installation."
            status = 503
        elif form.is_valid():
            # A small per-session cooldown prevents accidental repeat sends.
            # Keep the host restricted to the approved shop network.
            last_sent = request.session.get("feedback_sent_at", 0)
            if time.time() - last_sent < 30:
                error = "Please wait 30 seconds before sending another message."
                status = 429
            else:
                host, port, sender, recipient = config
                data = form.cleaned_data
                category = dict(CATEGORIES)[data["category"]]
                # Use a fixed header and configured recipient. User text is plain-text body only.
                body = (f"Feedback type: {category}\n"
                        f"Subject: {data['subject']}\n\n"
                        f"{data['message']}")
                if data["reply_email"]:
                    body += f"\n\nReply email: {data['reply_email']}"
                try:
                    with get_connection(backend="django.core.mail.backends.smtp.EmailBackend",
                                        host=host, port=port,
                                        username=os.getenv("RM_SMTP_USER", ""),
                                        password=os.getenv("RM_SMTP_PASSWORD", ""),
                                        use_tls=True, timeout=10) as connection:
                        email = EmailMessage("Removal Manager: software feedback", body, sender,
                                             [recipient], connection=connection,
                                             reply_to=[data["reply_email"]] if data["reply_email"] else None)
                        if email.send() != 1:
                            raise OSError("Feedback delivery did not complete")
                except (OSError, ValueError):
                    # Do not log addresses or submitted content.
                    logger.warning("Software feedback delivery failed.")
                    error = "Your message was not sent. Please try again later."
                    status = 503
                else:
                    request.session["feedback_sent_at"] = time.time()
                    messages.success(request, "Your feedback was sent. Thank you!")
                    return redirect("contact")
        else:
            status = 400
    return render(request, "core/contact.html",
                  {"form": form, "feedback_available": config is not None, "error": error}, status=status)
