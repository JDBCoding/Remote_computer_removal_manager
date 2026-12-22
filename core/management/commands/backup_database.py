from django.core.management.base import BaseCommand, CommandError
from core.database_backup import backup, database_path


class Command(BaseCommand):
    help = "Create a verified database snapshot."

    def handle(self, *args, **options):
        try:
            target = backup(database_path())
        except Exception as exc:
            raise CommandError("Backup failed; check server logs and storage permissions.") from exc
        self.stdout.write(self.style.SUCCESS(str(target)))
