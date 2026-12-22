"""Render a temporary, reference-only worksheet from validated workspace rows."""
from django.shortcuts import render
from .models import DataCollectTemplate


def render_installation_worksheet(request, log, rows):
    # Existing requirement labels are shared by parts and connectors. Use only
    # administrator-enabled formats, with no guessed collection fields.
    formats = {
        template.get_requirement_type_display(): template
        for template in DataCollectTemplate.objects.filter(active=True)
    }
    worksheet_rows = []
    missing = set()
    no_requirements = 0
    for row in rows:
        requirements = []
        for requirement in row["requirements"]:
            template = formats.get(requirement["type"])
            if template is None:
                missing.add(requirement["type"])
            requirements.append({
                **requirement,
                "configured": template is not None,
                "format_reference": template.format_reference if template else "",
                "labels": template.labels if template else [],
                "note_only": template.note_only if template else False,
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
