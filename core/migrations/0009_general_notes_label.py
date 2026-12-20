from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("core", "0008_general_note_requirement")]

    operations = [
        migrations.AlterField(
            model_name="installationrequirement",
            name="requirement_type",
            field=models.CharField(
                choices=[
                    ("TORQUE", "TORQUE"),
                    ("SEAL", "SEAL"),
                    ("BOND", "BOND"),
                    ("HIRF", "HIRF"),
                    ("FINISH", "FINISH"),
                    ("RETEST", "RETEST"),
                    ("DCMA", "DCMA"),
                    ("OTHER", "OTHER"),
                    ("GEN_NOTE", "GENERAL NOTES"),
                ],
                max_length=10,
            ),
        ),
    ]
