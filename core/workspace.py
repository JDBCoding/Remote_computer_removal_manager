"""Temporary, reference-only preparation of one MESCI operation per part."""
from django.http import HttpResponseBadRequest
from django.shortcuts import get_object_or_404, render
from django.views.decorators.http import require_http_methods
from .models import Part, RemovalPackage, Connector
from .removal_refs import connector_token, connector_lookup, operation_key
from .worksheet import render_installation_worksheet

MAX_ENTRIES = 100

@require_http_methods(["GET", "POST"])
def workspace(request, package_id=None):
    parts = Part.objects.sorted_for_planning().prefetch_related(
        "installations__drawing_refs", "requirements")
    package = get_object_or_404(RemovalPackage, pk=package_id) if package_id is not None else None
    if request.method == "GET":
        connector_records = list(Connector.objects.all())
        mating = {}
        for c in connector_records:
            if c.mating_part_number:
                mating.setdefault(c.mating_part_number, []).append(connector_token(c))
        catalog = [{
            "number": p.pk, "label": p.pk, "kind": "part", "description": p.description,
            "mates": mating.get(p.pk, []),
            "locations": [{"id": str(loc.pk), "name": loc.name,
                           "sta": loc.sta, "bl": loc.bl, "wl": loc.wl}
                          for loc in p.installations.all()]
        } for p in parts]
        catalog += [{"number": connector_token(c), "label": c.connector_id, "kind": "connector",
                     "description": c.mesci_description, "mates": [],
                     "locations": [{"id": str(c.pk), "name": "Connector location", "sta": c.sta, "bl": c.bl, "wl": c.wl}]}
                    for c in connector_records]
        initial = list(package.parts.sorted_for_planning().values_list("pk", flat=True)) if package else []
        if package:
            initial += [connector_token(c) for c in package.connectors.all()]
        return render(request, "core/workspace_setup.html",
                      {"catalog": catalog, "initial": initial, "package": package})
    log = request.POST.get("job_number", "").strip()
    numbers = request.POST.getlist("parts")
    ops = [v.strip() for v in request.POST.getlist("operations")]
    locations = request.POST.getlist("locations")
    if not log or len(log) > 10 or any(c in log for c in "\r\n"):
        return HttpResponseBadRequest("Enter a removal log number of up to 10 characters.")
    if not 1 <= len(numbers) <= MAX_ENTRIES or len(numbers) != len(ops) or len(numbers) != len(locations):
        return HttpResponseBadRequest("Enter 1 to 100 complete removal entries.")
    if any(not op or len(op) > 10 or any(c in op for c in "\r\n") for op in ops):
        return HttpResponseBadRequest("Enter a valid operation for each part.")
    if len({op.casefold() for op in ops}) != len(ops):
        return HttpResponseBadRequest("Each removal must have a distinct operation number.")
    lookup = {p.pk: p for p in parts.filter(pk__in=numbers)}
    connectors = connector_lookup(numbers)
    rows = []
    ordered = sorted(zip(numbers, ops, locations), key=lambda entry: operation_key(entry[1]))
    for number, op, location_id in ordered:
        connector = connectors.get(number)
        if connector:
            if location_id != str(connector.pk):
                return HttpResponseBadRequest("Select the recorded connector location.")
            fields = [{"label": "Part number", "value": connector.connector_id},
                      {"label": "Part number / description", "value": connector.mesci_description}]
            for label, attr in (("Butt Line (BL)", "bl"), ("Station (STA)", "sta"), ("Water Line (WL)", "wl")):
                fields.append({"label": label, "value": getattr(connector, attr)})
            for ref in connector.drawing_refs.all():
                fields.extend([{"label": "Drawing authority", "value": ref.dwg},
                               {"label": "Sheet (if applicable)", "value": ref.sht},
                               {"label": "Drawing revision", "value": ref.rev}])
            rows.append({"number": connector.connector_id, "token": number, "description": connector.description,
                         "op": op, "location": "Connector location", "location_id": location_id,
                         "kind": "connector", "coordinate_system": connector.get_coordinate_system_display(), "flagged": bool(connector.deletion_flagged_at),
                         "xml_reference": bool(connector.xml_source_data), "fields": fields,
                         "hirf_status": connector.hirf_status, "hirf_evidence": connector.hirf_evidence,
                         "requirements": [{"type": r.get_requirement_type_display(), "note": r.note, "automatic": r.automatic}
                                          for r in connector.requirements.all()]})
            continue
        part = lookup.get(number)
        if part is None:
            return HttpResponseBadRequest("A selected part is no longer available.")
        available = {str(loc.pk): loc for loc in part.installations.all()}
        location = available.get(location_id)
        if (available and location is None) or (not available and location_id):
            return HttpResponseBadRequest("Select a valid installation location for each part.")
        fields = [{"label": "Part number", "value": part.pk},
                  {"label": "Part number / description", "value": f"{part.pk} — {part.description}"}]
        for label, attr in (("Butt Line (BL)", "bl"), ("Station (STA)", "sta"), ("Water Line (WL)", "wl")):
            fields.append({"label": label, "value": getattr(location, attr, "")})
        if location:
            for ref in location.drawing_refs.all():
                fields.extend([{"label": "Drawing authority", "value": ref.dwg},
                               {"label": "Sheet (if applicable)", "value": ref.sht},
                               {"label": "Drawing revision", "value": ref.rev}])
        rows.append({"number": number, "token": number, "description": part.description, "op": op,
                     "location": location.name if location else "Not recorded", "location_id": location_id,
                     "kind": "part", "coordinate_system": location.get_coordinate_system_display() if location else "",
                     "flagged": bool(part.deletion_flagged_at),
                     "xml_reference": bool(location and (location.xml_source_id or location.name.startswith("XML reference "))),
                     "fields": fields,
                     "requirements": [{"type": r.get_requirement_type_display(), "note": r.note}
                                      for r in part.requirements.all()]})
    if request.POST.get("output") == "worksheet":
        return render_installation_worksheet(request, log, rows)
    return render(request, "core/workspace_transfer.html",
                  {"rows": rows, "log": log,
                   "qa_request": f"Please open operations {', '.join(row['op'] for row in rows)} on removal log {log}."})
