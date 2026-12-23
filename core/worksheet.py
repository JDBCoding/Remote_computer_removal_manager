"""Render a temporary, reference-only worksheet from validated workspace rows."""
from django.shortcuts import render
from .models import DataCollectTemplate


def render_installation_worksheet(request, log, rows):
    # Existing requirement labels are shared by parts and connectors. Use only
    # administrator-enabled formats, with no guessed collection fields.
    excluded = {"RETEST", "GENERAL NOTES", "OTHER"}
    formats = {
        template.get_requirement_type_display(): template
        for template in DataCollectTemplate.objects.all()
    }
    worksheet_rows = []
    missing = set()
    no_requirements = 0
    for row in rows:
        requirements = []
        for requirement in row["requirements"]:
            template = formats.get(requirement["type"])
            active = template is not None and template.active
            omitted = not active and requirement["type"] in excluded
            if not active and not omitted:
                missing.add(requirement["type"])
            hirf = requirement["type"] == "HIRF"
            evidence = row.get("hirf_evidence") or {}
            verified = hirf and requirement.get("automatic") and row.get("hirf_status") == "found" and not evidence.get("review_reason") and bool(evidence.get("entries"))
            sections = evidence.get("entries", []) if verified else []
            requirements.append({
                **requirement,
                "configured": active,
                "omitted": omitted,
                "hirf": hirf,
                "hirf_sections": sections,
                "hirf_reference": evidence if verified else {},
                "hirf_other_references": [
                    (category, result) for category, result in evidence.get("references", {}).items()
                    if verified and evidence.get("both_documents") and result["state"] == "matched"
                    and category.casefold() != row.get("coordinate_system", "").casefold()
                ],
                "hirf_review": hirf and not verified,
                "format_reference": template.format_reference if template else "",
                "labels": template.labels if active else [],
                "note_only": template.note_only if active else False,
            })
        if not requirements:
            no_requirements += 1
        worksheet_rows.append({
            **row,
            "requirements": requirements,
            "identity_description": row["fields"][1]["value"] if row["kind"] == "connector" else row["description"],
            "reference_fields": row["fields"][2:],
        })
    response = render(request, "core/installation_worksheet.html", {
        "log": log,
        "rows": worksheet_rows,
        "missing_formats": sorted(missing),
        "no_requirements": no_requirements,
    })
    response["Cache-Control"] = "no-store"
    return response
