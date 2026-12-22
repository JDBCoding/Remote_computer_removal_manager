import threading
from django.contrib.staticfiles.management.commands.runserver import Command as StaticRunserver
from core.database_backup import database_path, scheduled_backups


class Command(StaticRunserver):
    def inner_run(self, *args, **options):
        stop = threading.Event()
        worker = threading.Thread(target=scheduled_backups, args=(database_path(), stop), daemon=True)
        worker.start()
        try:
            return super().inner_run(*args, **options)
        finally:
            stop.set()
            worker.join(timeout=5)
