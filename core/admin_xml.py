"""Admin-only local XML upload, preview and confirmation."""
import secrets

from django import forms
from django.conf import settings
from django.contrib import messages
from django.core.cache import cache
from django.core.exceptions import PermissionDenied
from django.db import DatabaseError
from django.shortcuts import redirect
from django.template.response import TemplateResponse
from django.urls import reverse

from . import parts_xml_import as importer

TTL = 15 * 60


class UploadForm(forms.Form):
    coordinate_mode = forms.ChoiceField(
        label="Part coordinate system", widget=forms.RadioSelect,
        choices=[("airplane", "Airplane Parts — use XYZ midpoint directly"),
                 ("boom", "Boom Parts — apply boom coordinate conversion")],
    )
    xml_file = forms.FileField(label="SpreadsheetML XML file", widget=forms.ClearableFileInput(attrs={"accept": ".xml"}))

    def clean_xml_file(self):
        uploaded = self.cleaned_data["xml_file"]
        if uploaded.size > importer.MAX_BYTES:
            raise forms.ValidationError("File exceeds 20 MB.")
        return uploaded


def mapping_form(headers, data=None, initial_mapping=None):
    form = forms.Form(data=data)
    choices = [("", "Not mapped")] + [(str(i), f"{i + 1}: {header or '(blank header)'}") for i, header in enumerate(headers)]
    for i, field in enumerate(importer.FIELDS):
        value = (initial_mapping or {}).get(field)
        form.fields[f"col_{i}"] = forms.ChoiceField(
            label=field, required=field not in importer.OPTIONAL,
            choices=choices, initial="" if value is None else str(value),
        )
    return form


def xml_import_view(model_admin, request):
    if not request.user.is_superuser or not model_admin.has_add_permission(request):
        raise PermissionDenied
    if request.method not in ("GET", "POST"):
        from django.http import HttpResponseNotAllowed
        return HttpResponseNotAllowed(["GET", "POST"])

    key = f"parts-xml:{request.user.pk}:{request.session.session_key}"
    state = cache.get(key)
    # Invalidate uploads from before the coordinate selector was introduced.
    if state and state.get("coordinate_mode") not in importer.COORDINATE_MODES:
        cache.delete(key)
        state = None
    context = {
        **model_admin.admin_site.each_context(request),
        "opts": model_admin.model._meta,
        "title": "Import parts from XML",
        "conversion_validated": settings.RM_BOOM_CONVERSION_VALIDATED,
        "upload_form": UploadForm(),
        "return_url": reverse("admin:core_part_changelist"),
    }
    action = request.POST.get("action") if request.method == "POST" else None
    if action == "upload":
        form = UploadForm(request.POST, request.FILES)
        context["upload_form"] = form
        cache.delete(key)
        state = None
        if form.is_valid():
            try:
                raw = form.cleaned_data["xml_file"].read(importer.MAX_BYTES + 1)
                headers, _ = importer.read_rows(raw)
                state = {"raw": raw, "headers": headers, "mapping": importer.detect(headers),
                         "token": secrets.token_urlsafe(24), "reviewed": False,
                         "coordinate_mode": form.cleaned_data["coordinate_mode"]}
                cache.set(key, state, TTL)
            except (ValueError, OverflowError) as exc:
                form.add_error("xml_file", str(exc))
    elif action in ("preview", "confirm", "cancel"):
        if not state or not secrets.compare_digest(state["token"], request.POST.get("token", "")):
            messages.warning(request, "The upload expired or changed. Please upload the XML again.")
            return redirect("admin:core_part_import_xml")
        if action == "cancel":
            cache.delete(key)
            return redirect("admin:core_part_changelist")
        if action == "confirm":
            if not state["reviewed"] or (state["coordinate_mode"] == "boom" and not settings.RM_BOOM_CONVERSION_VALIDATED and request.POST.get("coordinate_review") != "yes"):
                messages.error(request, "Review the preview and, for provisional boom coordinates, acknowledge the conversion before importing.")
                return redirect("admin:core_part_import_xml")
            try:
                report = importer.analyze(state["raw"], state["mapping"], coordinate_mode=state["coordinate_mode"])
                if report["errors"] or not report["records"]:
                    raise ValueError("A nonempty, error-free preview is required.")
                counts = importer.import_records(report)
            except (ValueError, DatabaseError):
                messages.error(request, "Import failed. No changes were committed. Review the file and try again.")
                return redirect("admin:core_part_import_xml")
            cache.delete(key)
            messages.success(request, f"XML import complete: {counts['parts']} new parts, {counts['locations']} new {state['coordinate_mode']} locations, {counts['repaired']} previous XML locations corrected, {counts['unchanged']} unchanged, {counts['drawings']} new drawing references.")
            return redirect("admin:core_part_changelist")

    if state:
        form = mapping_form(state["headers"], request.POST if action == "preview" else None, state["mapping"])
        report = None
        if action == "preview":
            state["reviewed"] = False
            if form.is_valid():
                state["mapping"] = {
                    field: int(form.cleaned_data[f"col_{i}"]) if form.cleaned_data[f"col_{i}"] else None
                    for i, field in enumerate(importer.FIELDS)
                }
        if action != "preview" or form.is_valid():
            try:
                report = importer.analyze(state["raw"], state["mapping"], coordinate_mode=state["coordinate_mode"])
                changes, conflicts = importer.preview_locations(report)
                context.update(location_changes=changes, location_conflicts=conflicts[:50], conflict_count=len(conflicts))
                state["reviewed"] = bool(report["records"]) and not report["errors"] and not conflicts
            except (ValueError, OverflowError) as exc:
                context["mapping_error"] = str(exc)
                state["reviewed"] = False
        if action == "preview":
            # A changed mapping invalidates any other open confirmation form.
            state["token"] = secrets.token_urlsafe(24)
        cache.set(key, state, TTL)
        context.update(mapping_form=form, token=state["token"], report=report,
                       coordinate_mode=state["coordinate_mode"],
                       sample=report["records"][:25] if report else [],
                       errors=report["errors"][:50] if report else [],
                       warnings=report["warnings"][:50] if report else [],
                       can_import=state["reviewed"])
    return TemplateResponse(request, "admin/core/part/xml_import.html", context)
