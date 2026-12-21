"""Administrator-only upload, validation preview, and explicit confirmation."""
import secrets
from django import forms
from django.contrib import messages
from django.core.cache import cache
from django.core.exceptions import PermissionDenied
from django.db import DatabaseError
from django.shortcuts import redirect
from django.template.response import TemplateResponse
from django.urls import reverse

from . import connector_xml_import as importer
from .models import COORDINATE_SYSTEMS


class UploadForm(forms.Form):
    mode = forms.ChoiceField(label="Coordinate system", choices=COORDINATE_SYSTEMS)
    xml = forms.FileField(label="Connector SpreadsheetML XML")


def connector_xml_view(model_admin, request):
    if not request.user.is_active or not request.user.is_superuser:
        raise PermissionDenied
    key = f"connector-xml:{request.user.pk}:{request.session.session_key}"
    form = UploadForm()
    context = {**model_admin.admin_site.each_context(request), "opts": model_admin.model._meta,
               "title": "Import connectors from XML", "form": form}
    if request.method == "POST":
        action = request.POST.get("action")
        if action == "confirm":
            state = cache.get(key)
            if not state or not secrets.compare_digest(state["token"], request.POST.get("token", "")):
                messages.error(request, "Upload and review the XML again.")
            else:
                try:
                    report = importer.analyze(state["raw"], state["mode"])
                    counts = importer.import_records(report)
                except (ValueError, DatabaseError):
                    messages.error(request, "Import failed; no changes were committed.")
                else:
                    cache.delete(key)
                    messages.success(request, f"Imported {counts['created']} new and updated {counts['updated']} existing connectors; excluded {len(report['excluded_ids'])} jack IDs ({report['excluded_rows']} rows).")
                    return redirect("admin:core_connector_changelist")
        elif action == "upload":
            cache.delete(key)
            form = UploadForm(request.POST, request.FILES)
            context["form"] = form
            if form.is_valid():
                if form.cleaned_data["xml"].size > importer.MAX_BYTES:
                    form.add_error("xml", "File exceeds 20 MB.")
                else:
                    raw = form.cleaned_data["xml"].read()
                    mode = form.cleaned_data["mode"]
                    try:
                        report = importer.analyze(raw, mode)
                    except ValueError as exc:
                        form.add_error("xml", str(exc))
                    else:
                        context.update(report=report, sample=report["records"], errors=report["errors"][:100])
                        if report["records"] and not report["errors"]:
                            token = secrets.token_urlsafe(24)
                            cache.set(key, {"token": token, "raw": raw, "mode": mode}, 15*60)
                            context["token"] = token
    return TemplateResponse(request, "admin/core/connector/xml_import.html", context)
