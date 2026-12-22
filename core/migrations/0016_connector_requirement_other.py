from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("core", "0015_seed_worksheet_formats")]

    operations = [
        migrations.AlterField(
            model_name="connectorrequirement",
            name="requirement_type",
            field=models.CharField(
                max_length=10,
                choices=[("BOND", "BOND"), ("TORQUE", "TORQUE"),
                         ("HIRF", "HIRF"), ("OTHER", "OTHER")],
            ),
        ),
    ]
