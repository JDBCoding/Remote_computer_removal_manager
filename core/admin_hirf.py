from django import forms
from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.shortcuts import redirect
from django.template.response import TemplateResponse
from django.urls import reverse
from .hirf import extract_text, replace_reference, refresh_saved_references, MAX_BYTES
from .models import COORDINATE_SYSTEMS


class HIRFUploadForm(forms.Form):
    coordinate_system = forms.ChoiceField(choices=COORDINATE_SYSTEMS)
    drawing = forms.CharField(max_length=64)
    sheet = forms.CharField(max_length=20)
    revision = forms.CharField(max_length=20)
    pdf = forms.FileField()
    confirm = forms.BooleanField(label="I have confirmed the applicable approved drawing and revision.")

    def clean_pdf(self):
        uploaded = self.cleaned_data["pdf"]
        if uploaded.size > MAX_BYTES:
            raise forms.ValidationError("File exceeds 20 MB.")
        return uploaded


def upload_reference(model_admin, request):
    if not request.user.is_active or not request.user.is_superuser:
        raise PermissionDenied
    if request.method == "POST" and request.POST.get("action") == "refresh_saved":
        try:
            counts = refresh_saved_references()
        except ValueError as exc:
            messages.error(request, str(exc))
        else:
            messages.success(request, "HIRF references refreshed; rechecked " + str(sum(counts.values())) +
                " connectors. " + str(counts.get("review", 0)) + " require administrator review.")
        return redirect(reverse("admin:core_hirfreference_changelist"))
    form = HIRFUploadForm(request.POST or None, request.FILES or None)
    if request.method == "POST" and form.is_valid():
        data = form.cleaned_data
        uploaded = data["pdf"]
        raw = uploaded.read()
        try:
            pages = extract_text(raw)
        except ValueError as exc:
            form.add_error("pdf", str(exc))
        else:
            counts = replace_reference(coordinate_system=data["coordinate_system"], drawing=data["drawing"].upper(),
                sheet=data["sheet"], revision=data["revision"].upper(), filename=uploaded.name, raw=raw, pages=pages)
            messages.success(request, "Reference replaced; rechecked " + str(sum(counts.values())) +
                " connectors. " + str(counts.get("review", 0)) + " require administrator review.")
            return redirect(reverse("admin:core_hirfreference_changelist"))
    return TemplateResponse(request, "admin/core/hirfreference/upload.html",
        {**model_admin.admin_site.each_context(request), "opts": model_admin.model._meta, "title": "Replace HIRF reference", "form": form})

