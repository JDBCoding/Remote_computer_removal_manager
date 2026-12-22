import logging
from django.db import IntegrityError, connection, transaction

logger = logging.getLogger(__name__)
from django.shortcuts import render, redirect, get_object_or_404
from django.http import JsonResponse
from django.urls import reverse
from urllib.parse import urlencode
from django.views.decorators.http import require_POST, require_http_methods
from django.db.models import Case, When, Value, IntegerField, Q
from .models import uppercase_manufacturing_text
from .models import (
    Part,
    PartInstallation,
    DrawingReference,
    InstallationRequirement,
    PlanningRequest,
    PlanningRequestItem,
    RemovalPackageMember,
    Connector,
)
from .ivt import locator_for_part, location_frame
from .removal_refs import connector_lookup, connector_token, operation_key
from .location_names import refresh_location_names, names_in_reference_frame, display_name, location_version
from .forms import (
    PartForm,
    PartEditForm,
    PartInstallationForm,
    PartInstallationFormSet,
    PartInstallationCreateFormSet,
    DrawingReferenceFormSet,
    InstallationRequirementForm,
    PlanningRequestForm,
    PlanningRequestItemFormSet,
    InstallationRequirementCreateForm,
    PrimaryDrawingReferenceForm,
)

logger = logging.getLogger(__name__)

from django.forms.models import inlineformset_factory

# from django.forms import modelformset_factory
from .forms import UnifiedRemovalForm
from django.http import HttpResponseBadRequest, HttpResponse

InstallationRequirementFormSet = inlineformset_factory(
    Part,
    InstallationRequirement,
    form=InstallationRequirementForm,
    extra=1,
    can_delete=True,
)


def home(request):
    total_parts = Part.objects.count()
    query = request.GET.get("q", "").strip()[:100]
    parts = Part.objects.sorted_for_planning()
    if query:
        description_match = Q()
        for word in query.split():
            description_match &= Q(description__icontains=word)
        parts = parts.filter(
            Q(part_number__icontains=query) |
            Q(installations__drawing_refs__dwg__icontains=query) |
            description_match
        ).distinct()
    selected_part = None
    requirements = []
    installations = []
    related_packages = []
    part_number = request.GET.get("part_number")
    if part_number:
        selected_part = get_object_or_404(Part, part_number=part_number)
        requirements = selected_part.requirements.all()
        related_packages = selected_part.removal_packages.order_by("name", "pk")
        installations = selected_part.installations.prefetch_related(
            "drawing_refs"
        ).order_by("id")
        installations = list(installations)
        names = names_in_reference_frame([(loc.sta, loc.bl, loc.wl) for loc in installations],
                                         [location_version(loc) for loc in installations])
        for loc, calculated in zip(installations, names):
            loc.ivt_url = locator_for_part(loc)
            loc.display_frame = location_frame(loc)
            loc.relative_name = display_name(loc.name, calculated)
            loc.name_needs_review = calculated is None
    return render(
        request,
        "core/home.html",
        {
            "parts": parts,
            "selected_part": selected_part,
            "requirements": requirements,
            "installations": installations,
            "related_packages": related_packages,
            "total_parts": total_parts,
            "query": query,
        },
    )


def how_to_use(request):
    return render(request, "core/how_to_use.html")


@transaction.atomic
def add_part(request):
    from .forms import CreatePartLocationForm
    create_location_form = CreatePartLocationForm(request.POST if request.method == "POST" else None, prefix="location_0")
    if request.method == "POST":
        submitted_part_number = request.POST.get("part_number", "").strip().upper()
        existing_part = None
        if submitted_part_number:
            existing_part = Part.objects.filter(
                part_number__iexact=submitted_part_number
            ).first()
        if existing_part:
            from django.contrib import messages
            messages.info(request, "Part already exists. Add an installation location if needed.")
            return redirect(reverse("home") + "?" + urlencode({"part_number": existing_part.pk}))
        part_form = PartForm(request.POST)
        formsset = InstallationRequirementFormSet(request.POST, prefix="form")
        if part_form.is_valid() and formsset.is_valid() and create_location_form.is_valid():
            try:
                location_count = int(request.POST.get('location_count', '1') or '1')
                if location_count != 1:
                    raise ValueError
                drawing_counts = [int(request.POST.get(f'location_{i}_dwg_count', '1') or '1') for i in range(location_count)]
                if any(not 0 <= count <= 100 for count in drawing_counts):
                    raise ValueError
            except ValueError:
                return HttpResponseBadRequest('Invalid location or drawing count.')
            coordinate_system = create_location_form.cleaned_data["coordinate_system"]
            if coordinate_system not in ("", "airplane", "boom"):
                return HttpResponseBadRequest("Invalid coordinate system.")
            part = part_form.save()
            default_installation = part.ensure_default_installation()
            for location_index in range(location_count):
                location_name = request.POST.get(
                    f"location_{location_index}_name", ""
                ).strip()
                sta, bl, wl = (create_location_form.cleaned_data[axis] for axis in ("sta", "bl", "wl"))
                notes = request.POST.get(f"location_{location_index}_notes", "").strip()
                if location_index == 0:
                    installation = default_installation
                    installation.name = location_name or "DEFAULT"
                    installation.coordinate_system = coordinate_system
                    installation.sta = sta
                    installation.bl = bl
                    installation.wl = wl
                    installation.notes = notes
                    installation.ivt_limits_data = create_location_form.instance.ivt_limits_data
                    installation.save()
                else:
                    installation = PartInstallation.objects.create(
                        part=part,
                        name=location_name or f"LOCATION {location_index + 1}",
                        sta=sta,
                        bl=bl,
                        wl=wl,
                        notes=notes,
                    )
                dwg_count = drawing_counts[location_index]
                for dwg_index in range(dwg_count):
                    dwg = request.POST.get(
                        f"location_{location_index}_dwg_{dwg_index}", ""
                    ).strip()
                    sht = request.POST.get(
                        f"location_{location_index}_sht_{dwg_index}", ""
                    ).strip()
                    rev = request.POST.get(
                        f"location_{location_index}_rev_{dwg_index}", ""
                    ).strip()
                    note = request.POST.get(
                        f"location_{location_index}_dwg_note_{dwg_index}", ""
                    ).strip()
                    if dwg:
                        DrawingReference.objects.create(
                            installation=installation,
                            dwg=dwg,
                            sht=sht,
                            rev=rev,
                            note=note,
                        )
            refresh_location_names(part)
            formsset.instance = part
            formsset.save()
            return redirect(reverse("home") + "?" + urlencode({"part_number": part.pk}))
        else:
            logger.warning("Part Form Errors: %s", part_form.errors)
            logger.warning("Requirement Formset Errors: %s", formsset.errors)
    else:
        part_form = PartForm()
        formsset = InstallationRequirementFormSet(prefix="form")
    return render(
        request,
        "core/part_form.html",
        {
            "part_form": part_form,
            "formset": formsset,
            "installation_formset": None,
            "drawing_formsets": [],
            "primary_drawing_form": None,
            "action": "Create",
            "create_location_form": create_location_form,
            "show_location_name": False,
        },
    )


def _rename_part_number(old_number, new_number):
    """Rename the SQLite primary key and all live references inside the edit transaction."""
    if old_number == new_number:
        return
    # Django's SQLite foreign keys are deferred until commit. Move the existing
    # row (rather than inserting a copy), then retarget every live FK in place.
    if Part.objects.filter(pk=old_number).update(part_number=new_number) != 1:
        raise IntegrityError("The original part no longer exists.")
    for model in (PartInstallation, InstallationRequirement, PlanningRequestItem,
                  PlanningRequest.parts.through, RemovalPackageMember):
        model.objects.filter(part_id=old_number).update(part_id=new_number)
    # Fail inside the edit savepoint if a reference was not moved. Historical
    # package revision snapshots deliberately retain their original identifiers.
    Connector.objects.filter(mating_part_number__iexact=old_number).update(mating_part_number=new_number)
    connection.check_constraints()


@transaction.atomic
def edit_part(request, pk):
    part = get_object_or_404(Part, pk=pk)
    data = request.POST if request.method == "POST" else None
    part_form = PartEditForm(data, instance=part)
    formsset = InstallationRequirementFormSet(data, instance=part, prefix="form")
    installation_formset = PartInstallationFormSet(
        data, instance=part, prefix="install",
        form_kwargs={"allow_imported_location_edit": request.user.is_active and request.user.is_superuser},
    )
    drawing_formsets = [
        (form.instance.pk, DrawingReferenceFormSet(
            data, instance=form.instance, prefix=f"dwg-{form.prefix}"
        ))
        for form in installation_formset.forms
    ]
    if request.method == "POST":
        valid = [part_form.is_valid(), formsset.is_valid(), installation_formset.is_valid()]
        active = []
        for form, (_, drawings) in zip(installation_formset.forms, drawing_formsets):
            if not getattr(form, "cleaned_data", {}).get("DELETE"):
                active.append(drawings)
                valid.append(drawings.is_valid())
        if not active:
            installation_formset._non_form_errors = installation_formset.error_class(
                ["At least one installation location is required."]
            )
            valid.append(False)
        if all(valid):
            new_number = part_form.cleaned_data["part_number"]
            try:
                with transaction.atomic():
                    edited_part = part_form.save(commit=False)
                    edited_part.description = edited_part.description.upper()
                    edited_part.save(update_fields=["description", "notes"])
                    formsset.save()
                    installation_formset.save()
                    for drawings in active:
                        drawings.save()
                    refresh_location_names(part)
                    _rename_part_number(pk, new_number)
            except IntegrityError:
                part_form.add_error("part_number", "The part could not be saved safely. No changes were saved. Reload and try again.")
            else:
                if request.POST.get("add_location") == "1":
                    return redirect("add_install_location", pk=new_number)
                return redirect(reverse("home") + "?" + urlencode({"part_number": new_number}))
    return render(request, "core/part_form.html", {
        "part_form": part_form,
        "formset": formsset,
        "installation_formset": installation_formset,
        "drawing_formsets": drawing_formsets,
        "action": "Save",
        "part": part,
        "show_location_name": len(installation_formset.forms) > 1,
    })


@require_http_methods(["GET", "POST"])
@transaction.atomic
def add_install_location(request, pk):
    part = get_object_or_404(Part, pk=pk)
    location = PartInstallation(part=part, name="")
    data = request.POST if request.method == "POST" else None
    form = PartInstallationForm(data, instance=location)
    drawings = DrawingReferenceFormSet(data, instance=location, prefix="drawings")
    if request.method == "POST" and form.is_valid() and drawings.is_valid():
        location = form.save(commit=False)
        location.part = part
        location.name = location.name or "DEFAULT"
        location.save()
        drawings.instance = location
        drawings.save()
        refresh_location_names(part)
        return redirect(reverse("home") + "?" + urlencode({"part_number": part.pk}))
    return render(request, "core/add_location.html", {
        "part": part, "form": form, "drawings": drawings,
    })



@require_POST
def delete_part(request, pk):
    from django.core.exceptions import PermissionDenied
    if not request.user.is_active or not request.user.is_superuser:
        raise PermissionDenied
    get_object_or_404(Part, pk=pk).delete()
    return redirect("home")


@require_http_methods(["GET", "POST"])
def flag_part(request, pk):
    from django.utils import timezone
    from django.contrib import messages
    part = get_object_or_404(Part, pk=pk)
    if request.method == "POST":
        reason = request.POST.get("reason", "").strip()
        if not reason or len(reason) > 2000:
            return render(request, "core/flag_part.html", {"part": part, "error": "Enter a reason of up to 2000 characters.", "reason": reason}, status=400)
        created = Part.objects.filter(pk=pk, deletion_flagged_at__isnull=True).update(
            deletion_reason=uppercase_manufacturing_text(reason), deletion_flagged_at=timezone.now(), deletion_notified_at=None)
        messages.info(request, "Deletion review requested." if created else "This part is already awaiting review.")
        return redirect(reverse("home") + "?" + urlencode({"part_number": pk}))
    return render(request, "core/flag_part.html", {"part": part})



@transaction.atomic
def add_requirement(request, pk):
    part = get_object_or_404(Part, pk=pk)

    if request.method == "POST":
        formset = InstallationRequirementFormSet(
            request.POST, instance=part, queryset=InstallationRequirement.objects.filter(part=part)
        )
        if formset.is_valid():
            formset.save()
            return redirect("home")  # Redirect to home or another appropriate page
    else:
        formset = InstallationRequirementFormSet(
            instance=part, queryset=InstallationRequirement.objects.filter(part=part)
        )

    return render(
        request,
        "core/requirement_form.html",
        {
            "formset": formset,
            "part": part,
        },
    )


def edit_requirements(request, part_number):
    part = get_object_or_404(Part, pk=part_number)
    if request.method == "POST" and "delete" in request.POST:
        req_id = request.POST.get("delete", "")
        if not req_id.isascii() or not req_id.isdigit() or len(req_id) > 18:
            return HttpResponseBadRequest("Invalid requirement.")
        get_object_or_404(InstallationRequirement, pk=req_id, part=part).delete()
        return redirect("edit_requirements", part_number=part.pk)
    if request.method == "POST":
        form = InstallationRequirementCreateForm(request.POST)
        if form.is_valid():
            req = form.save(commit=False)
            req.part = part
            req.save()
            return redirect("edit_requirements", part_number=part.part_number)
    else:
        form = InstallationRequirementCreateForm()
    requirements = InstallationRequirement.objects.filter(part=part)
    return render(
        request,
        "core/edit_requirements.html",
        {"part": part, "requirements": requirements, "form": form},
    )


def requirement_edit(request, pk):
    req = get_object_or_404(InstallationRequirement, pk=pk)
    part = req.part
    if request.method == "POST":
        form = InstallationRequirementCreateForm(request.POST, instance=req)
        if form.is_valid():
            form.save()
            return redirect("edit_requirements", part_number=part.part_number)
    else:
        form = InstallationRequirementCreateForm(instance=req)
    return render(
        request,
        "core/requirement_edit.html",
        {
            "form": form,
            "requirement": req,  # ← THIS LINE
        },
    )


@require_http_methods(["GET", "POST"])
def planning_request_create(request, package_id=None):
    parts = Part.objects.sorted_for_planning().prefetch_related("requirements")
    if request.method == "POST":
        job_number = request.POST.get("job_number", "").strip()
        notes = request.POST.get("notes", "").strip()
        selected = request.POST.getlist("parts")
        operations = [op.strip() for op in request.POST.getlist("operations")]
        if not selected or len(selected) != len(operations) or len(selected) > 500:
            return HttpResponseBadRequest("Enter between 1 and 500 complete planning entries.")
        if any(not op or len(op) > 10 or "\n" in op or "\r" in op for op in operations):
            return HttpResponseBadRequest("Enter an operation of up to 10 characters for every entry.")
        if len(set(zip(selected, operations))) != len(selected):
            return HttpResponseBadRequest("The same part and operation cannot be entered twice.")
        if request.POST.get("workspace") == "1" and (not job_number or len({op.casefold() for op in operations}) != len(operations)):
            return HttpResponseBadRequest("A removal log and distinct operation numbers are required.")
        if len(job_number) > 10:
            return HttpResponseBadRequest("Job number exceeds 10 characters.")
        by_number = {part.pk: part for part in parts.filter(pk__in=selected)}
        by_number.update(connector_lookup(selected))
        if len(by_number) != len(set(selected)):
            return HttpResponseBadRequest("A selected part is no longer available.")
        lines = []
        if job_number:
            lines.append(f"Removal Log: {job_number}" if request.POST.get("workspace") == "1" else f"Job Number: {job_number}")
        if notes:
            lines.append(f"Notes: {notes}")
        if lines:
            lines.append("")
        for number, op in sorted(zip(selected, operations), key=lambda entry: operation_key(entry[1])):
            part = by_number[number]
            label = part.mesci_description if isinstance(part, Connector) else f"Part: {number}"
            lines.extend([f"OP: {op}", label,
                          "Planning please add the following data collect/s:"])
            requirements = list(part.requirements.all())
            for req in requirements:
                lines.append(f"- {req.get_requirement_type_display()}" + (f" - {req.note}" if req.note else ""))
            if not requirements:
                lines.append("- (No requirements listed)")
            lines.append("")
        return render(request, "core/planning_message_result.html", {
            "planning_message": "\n".join(lines).strip(),
            "email_subject": f"Planning Request - Job {job_number}".strip(),
        })
    package = None
    package_part_numbers = []
    if package_id is not None:
        from .models import RemovalPackage
        package = get_object_or_404(RemovalPackage, pk=package_id)
        package_part_numbers = list(package.parts.sorted_for_planning().values_list("pk", flat=True))
        package_part_numbers += [connector_token(c) for c in package.connectors.all()]
    return render(request, "core/planning_request_form.html", {
        "parts": parts, "connectors": [(connector_token(c), c) for c in Connector.objects.all()], "package": package, "package_part_numbers": package_part_numbers,
    })


def planning_request_detail(request, pk):
    # Get the planning request by primary key (pk)
    request_obj = get_object_or_404(PlanningRequest, pk=pk)

    # Get all parts associated with this planning request
    parts = request_obj.parts.all()

    return render(
        request,
        "core/planning_request_detail.html",
        {
            "request_obj": request_obj,
            "parts": parts,
        },
    )


def create_planning_request(request):
    if request.method == "POST":
        request_form = PlanningRequestForm(request.POST)
        formset = PlanningRequestItemFormSet(request.POST)
        if request_form.is_valid() and formset.is_valid():
            planning_request = request_form.save()
            items = formset.save(commit=False)
            for item in items:
                item.planning_request = planning_request
                item.save()
            return redirect("planning_request_success")  # redirect to confirmation page
    else:
        request_form = PlanningRequestForm()
        formset = PlanningRequestItemFormSet(
            queryset=PlanningRequestItem.objects.none()
        )
        parts = Part.objects.all().order_by("-part_number")

    return render(
        request,
        "create_planning_request.html",
        {
            "request_form": request_form,
            "formset": formset,
            "parts": parts,
        },
    )


def generate_planning_message(request):
    if request.method == "POST":
        job_number = request.POST.get("job_number")
        notes = request.POST.get("notes")
        op_fields = {
            key: value for key, value in request.POST.items() if key.startswith("op_")
        }
        part_numbers = [key.replace("op_", "") for key in op_fields]
        parts = Part.objects.filter(part_number__in=part_numbers)
        lines = []
        lines.append(f"Job Number: {job_number}")
        lines.append(f"Notes: {notes}")
        lines.append("")
        for part in parts:
            op = op_fields.get(f"op_{part.part_number}", "")
            lines.append(f"OP: {op}")
            lines.append(f"Part: {part.part_number}")
            lines.append(f"  DWG: {part.dwg} | SHT: {part.sht} | REV: {part.rev}")
            lines.append("  Planning please add the following data collect/s:")
            reqs = part.requirements.all()
            if reqs:
                for req in reqs:
                    line = f"    - {req.get_requirement_type_display()}"
                    if req.note:
                        line += f" — {req.note}"
                    lines.append(line)
            else:
                lines.append("    - None")
            lines.append("")  # blank line between parts
        message = "\n".join(lines)
        return render(
            request, "core/planning_message_result.html", {"message": message}
        )

