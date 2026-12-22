from pathlib import Path
from django.core.management.commands.migrate import Command as DjangoMigrate
from django.core.management.base import CommandError
from django.db import connections
from core.database_backup import backup


class Command(DjangoMigrate):
    def handle(self, *args, **options):
        connection = connections[options["database"]]
        name = str(connection.settings_dict["NAME"])
        if (connection.vendor == "sqlite" and not name.startswith("file:") and name != ":memory:"
                and not options.get("plan") and not options.get("check_unapplied")):
            path = Path(name)
            if path.is_file() and path.stat().st_size:
                try:
                    target = backup(path, "pre-migrate")
                except Exception as exc:
                    raise CommandError("Migration blocked: verified pre-migration backup failed.") from exc
                self.stdout.write("Verified pre-migration backup: " + str(target))
        return super().handle(*args, **options)
