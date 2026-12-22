from .models import uppercase_manufacturing_text
"""Connector catalogue: a separate record type, not a synthetic part."""
from django.contrib import messages
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.http import JsonResponse
from django.views.decorators.cache import never_cache
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_http_methods, require_safe

from .connector_forms import ConnectorForm, ConnectorDrawingFormSet, ConnectorRequirementFormSet
from .models import Connector
from .ivt import locator_for_connector
from .hirf import sync_hirf, reference_indexes, cross_reference_matches


def connector_url(connector):
    return reverse("connector_home") + "?connector=" + str(connector.pk)


@require_safe
def connector_home(request):
    query = request.GET.get("q", "").strip()[:100]
    connectors = Connector.objects.all()
    if query:
        connectors = connectors.filter(Q(connector_id__icontains=query) | Q(mating_part_number__icontains=query)
                                       | Q(drawing_refs__dwg__icontains=query)).distinct()
    selected = None
    if request.GET.get("connector"):
        from uuid import UUID
        try:
            pk = UUID(request.GET["connector"])
        except ValueError:
            from django.http import Http404
            raise Http404("Invalid connector reference.")
        selected = get_object_or_404(Connector.objects.prefetch_related("drawing_refs", "requirements"), pk=pk)
    return render(request, "core/connectors/home.html", {
        "connectors": connectors, "selected": selected, "query": query, "total": Connector.objects.count(),
        "ivt_url": locator_for_connector(selected) if selected else None,
        "mating_part": selected.mating_part if selected else None,
    })


@require_safe
@never_cache
def connector_hirf_preview(request):
    """Read-only reference lookup before the connector is saved."""
    identifier = request.GET.get("connector_id", "").strip().upper()
    assigned = request.GET.get("coordinate_system", "")
    if not identifier or len(identifier) > 64 or assigned not in ("", "airplane", "boom"):
        return JsonResponse({"error": "Enter a valid connector ID and category."}, status=400)
    results = cross_reference_matches(identifier, assigned or "airplane", reference_indexes())
    return JsonResponse({"references": results, "coordinate_system": assigned})


@require_http_methods(["GET", "POST"])
@transaction.atomic
def connector_edit(request, pk=None):
    connector = get_object_or_404(Connector, pk=pk) if pk is not None else Connector()
    data = request.POST if request.method == "POST" else None
    form = ConnectorForm(data, instance=connector,
                         allow_imported_location_edit=request.user.is_active and request.user.is_superuser)
    drawings = ConnectorDrawingFormSet(data, instance=connector, prefix="drawings")
    requirements = ConnectorRequirementFormSet(data, instance=connector, prefix="requirements",
                                               queryset=connector.requirements.filter(automatic=False))
    if request.method == "POST":
        if all([form.is_valid(), drawings.is_valid(), requirements.is_valid()]):
            try:
                with transaction.atomic():
                    connector = form.save()
                    drawings.save()
                    requirements.save()
                    sync_hirf(connector)
            except IntegrityError:
                form.add_error(None, "Could not save safely. Check for duplicate identifiers or drawings and reload.")
            else:
                messages.success(request, "Connector saved.")
                return redirect(connector_url(connector))
    return render(request, "core/connectors/form.html", {
        "form": form, "drawings": drawings, "requirements": requirements, "editing": pk is not None, "automatic_requirements": connector.requirements.filter(automatic=True) if pk is not None else [],
    })


@require_http_methods(["GET", "POST"])
def connector_flag(request, pk):
    connector = get_object_or_404(Connector, pk=pk)
    error = ""
    if request.method == "POST":
        reason = request.POST.get("reason", "").strip()
        if reason and len(reason) <= 2000:
            Connector.objects.filter(pk=pk, deletion_flagged_at__isnull=True).update(
                deletion_reason=uppercase_manufacturing_text(reason), deletion_flagged_at=timezone.now())
            messages.info(request, "Connector deletion review requested.")
            return redirect(connector_url(connector))
        error = "Enter a reason of up to 2000 characters."
    return render(request, "core/connectors/flag.html", {"connector": connector, "error": error})


