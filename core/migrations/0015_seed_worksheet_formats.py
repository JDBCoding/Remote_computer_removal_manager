from django.db import migrations

# Generic worksheet labels only. No job-specific values or internal references.
FORMATS = {
    "TORQUE": ["TORQUE OF", "BCX/PROPERTY NO.", "RECORD TORQUE VALUE"],
    "BOND": ["ELECTRICAL BOND CHECK SPECIFICATION", "MAXIMUM RESISTANCE NOT TO EXCEED (include units)", "BOND METER BCX/PROPERTY IDENTIFICATION NO.", "MAXIMUM RESISTANCE READING (MILLIOHMS)"],
    "SEAL": ["SEAL TYPE", "SEAL CLASS", "DATE THAWED/MIXED", "TIME THAWED/MIXED (HRS)", "DATE APPLIED", "TIME APPLIED (HRS)", "BATCH #", "DO NOT USE AFTER DATE"],
    "FINISH": ["TOUCH UP FINISH WITH", "COLOR", "APPLICABLE SPECIFICATION", "APPLICATION TIME", "DATE", "MATERIAL TYPE", "DNUA", "BATCH #"],
    "DCMA": ["OK TO CLOSE/INSTALL (YES/NO)", "DCMA BUYOFF (reference only)", "DATE", "COMMENTS"],
    "HIRF": ["PASS/FAIL", "BCX #", "PASSING DOCUMENT UPLOADED", "SHOP BUYOFF (reference only)", "QA BUYOFF (reference only)"],
    "RETEST": ["TEST DRAWING", "SHEET", "FROM", "TO", "RETEST SHOP", "SHOP RETEST DATE", "INSP", "INSP DATE"],
    "GEN_NOTE": [],
    "OTHER": [],
}


def seed(apps, schema_editor):
    Template = apps.get_model("core", "DataCollectTemplate")
    for kind, labels in FORMATS.items():
        Template.objects.using(schema_editor.connection.alias).get_or_create(
            requirement_type=kind,
            defaults={
                "format_reference": "MESCI example - local applicability review required" if labels else "",
                "field_labels": "\n".join(labels),
                "active": kind not in ("RETEST", "GEN_NOTE", "OTHER"),
                "note_only": not labels,
            },
        )


class Migration(migrations.Migration):
    dependencies = [("core", "0014_data_collect_templates")]
    operations = [migrations.RunPython(seed, migrations.RunPython.noop)]
