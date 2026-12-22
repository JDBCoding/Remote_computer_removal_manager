from .models import uppercase_manufacturing_text
"""Manage user-curated historical part groupings, never engineering sequences."""
from django import forms
from django.contrib import messages
from django.core.paginator import Paginator
from django.db import IntegrityError, transaction
from django.db.models import Count, Q
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_http_methods, require_safe

from .models import Part, Connector, RemovalPackage, RemovalPackageRevision

MAX_PACKAGE_PARTS = 100


class PackageForm(forms.Form):
    name = forms.CharField(label="Package name", max_length=100,
                           widget=forms.TextInput(attrs={"class": "form-control", "placeholder": "Enter a reusable package name"}))
    keywords = forms.CharField(label="Search keywords", required=False, max_length=240,
                               widget=forms.TextInput(attrs={"class": "form-control", "placeholder": "Optional searchable terms"}))
    description = forms.CharField(label="Package notes", required=False, max_length=2000,
                                  widget=forms.Textarea(attrs={"class": "form-control", "rows": 3}))
    parts = forms.ModelMultipleChoiceField(queryset=Part.objects.all(), required=False)
    connectors = forms.ModelMultipleChoiceField(queryset=Connector.objects.all(), required=False)
    revision = forms.IntegerField(required=False, min_value=1, widget=forms.HiddenInput)

    def __init__(self, *args, package=None, **kwargs):
        self.package = package
        super().__init__(*args, **kwargs)

    def clean_keywords(self):
        return uppercase_manufacturing_text(self.cleaned_data["keywords"])

    def clean_description(self):
        return uppercase_manufacturing_text(self.cleaned_data["description"])

    def clean_name(self):
        name = uppercase_manufacturing_text(self.cleaned_data["name"].strip())
        existing = RemovalPackage.objects.filter(name__iexact=name)
        if self.package:
            existing = existing.exclude(pk=self.package.pk)
        if existing.exists():
            raise forms.ValidationError("A package with this name already exists.")
        return name

    def clean(self):
        data = super().clean()
        if "parts" in data and "connectors" in data:
            count = len(data["parts"]) + len(data["connectors"])
            if count < 1:
                raise forms.ValidationError("Select at least one part or connector.")
            if count > MAX_PACKAGE_PARTS:
                raise forms.ValidationError(f"Select no more than {MAX_PACKAGE_PARTS} parts and connectors combined.")
        return data


@require_safe
def package_list(request):
    query = request.GET.get("q", "").strip()[:100]
    packages = RemovalPackage.objects.annotate(part_count=Count("parts", distinct=True), connector_count=Count("connectors", distinct=True))
    if query:
        packages = packages.filter(Q(name__icontains=query) | Q(keywords__icontains=query)
                                   | Q(description__icontains=query)
                                   | Q(parts__part_number__icontains=query)
                                   | Q(parts__description__icontains=query) | Q(connectors__connector_id__icontains=query)
                                   | Q(connectors__mating_part_number__icontains=query)).distinct()
    page = Paginator(packages.order_by("name", "pk"), 24).get_page(request.GET.get("page"))
    return render(request, "core/package_list.html", {"packages": page, "query": query})


@require_safe
def package_detail(request, pk):
    package = get_object_or_404(RemovalPackage, pk=pk)
    parts = package.parts.sorted_for_planning().prefetch_related("installations")
    # Materialize once to preserve the display snapshot for this request.
    parts = list(parts)
    return render(request, "core/package_detail.html", {"package": package, "parts": parts, "connectors": list(package.connectors.all())})


@require_safe
def package_history(request, pk):
    package = get_object_or_404(RemovalPackage, pk=pk)
    page = Paginator(package.revisions.all(), 20).get_page(request.GET.get("page"))
    return render(request, "core/package_history.html", {"package": package, "revisions": page})


def _editor_context(form, package, selected_parts, selected_connectors, conflict=False):
    return {"form": form, "package": package, "all_parts": Part.objects.sorted_for_planning(),
            "selected_parts": selected_parts, "selected_connectors": selected_connectors, "all_connectors": Connector.objects.all(), "conflict": conflict, "max_parts": MAX_PACKAGE_PARTS}


def _record_revision(package, numbers, connectors, user):
    RemovalPackageRevision.objects.create(
        package=package, number=package.revision, name=package.name,
        keywords=package.keywords, description=package.description,
        part_numbers=sorted(numbers), connector_ids=sorted(c.connector_id for c in connectors),
        changed_by=user.get_username()[:150] if user.is_authenticated else "",
    )


@require_http_methods(["GET", "POST"])
def package_edit(request, pk=None):
    if request.method == "GET":
        package = get_object_or_404(RemovalPackage, pk=pk) if pk is not None else None
        selected = set(package.parts.values_list("pk", flat=True)) if package else set()
        selected_connectors = {str(pk) for pk in package.connectors.values_list("pk", flat=True)} if package else set()
        # A link on the part detail page can preselect that part for a new package.
        if package is None and request.GET.get("part"):
            part = get_object_or_404(Part, pk=request.GET["part"])
            selected.add(part.pk)
        initial = {"parts": selected, "connectors": selected_connectors}
        if package:
            initial.update(name=package.name, keywords=package.keywords,
                           description=package.description, revision=package.revision)
        return render(request, "core/package_form.html",
                      _editor_context(PackageForm(initial=initial, package=package), package, selected, selected_connectors))

    selected = set(request.POST.getlist("parts"))
    selected_connectors = set(request.POST.getlist("connectors"))
    conflict = False
    status = 400
    try:
        # SQLite is configured for IMMEDIATE transactions. Read current members and
        # revision only after the transaction starts, so concurrent edits serialize.
        with transaction.atomic():
            package = get_object_or_404(RemovalPackage.objects.select_for_update(), pk=pk) if pk is not None else None
            form = PackageForm(request.POST, package=package)
            if form.is_valid():
                data = form.cleaned_data
                if package and data["revision"] != package.revision:
                    conflict = True
                    status = 409
                    form.add_error(None, "This package changed while you were editing. Reload the latest version before saving.")
                else:
                    numbers = {part.pk for part in data["parts"]}
                    current = set(package.parts.values_list("pk", flat=True)) if package else set()
                    chosen_connectors = {c.pk for c in data["connectors"]}
                    current_connectors = set(package.connectors.values_list("pk", flat=True)) if package else set()
                    changed = (package is None or current != numbers or current_connectors != chosen_connectors or
                               any(getattr(package, field) != data[field] for field in ("name", "keywords", "description")))
                    if changed:
                        if package is None:
                            package = RemovalPackage.objects.create(name=data["name"], keywords=data["keywords"],
                                                                     description=data["description"])
                        else:
                            package.name = data["name"]
                            package.keywords = data["keywords"]
                            package.description = data["description"]
                            package.revision += 1
                            package.save(update_fields=["name", "keywords", "description", "revision", "updated_at"])
                        package.parts.set(numbers)
                        package.connectors.set(chosen_connectors)
                        _record_revision(package, numbers, data["connectors"], request.user)
                    messages.success(request, "Removal package saved." if changed else "No changes to save.")
                    return redirect("package_detail", pk=package.pk)
    except IntegrityError:
        # A duplicate name or disappearing referenced record must never leave a partial save.
        package = get_object_or_404(RemovalPackage, pk=pk) if pk is not None else None
        form = PackageForm(request.POST, package=package)
        form.is_valid()
        form.add_error(None, "The package could not be saved because a name or part changed. Check the details and try again.")
        status = 409
    return render(request, "core/package_form.html",
                  _editor_context(form, package, selected, selected_connectors, conflict), status=status)
