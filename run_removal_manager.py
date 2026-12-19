"""Launch one local SQLite-backed shop server."""
import argparse
import logging
from logging.handlers import RotatingFileHandler
import os
from pathlib import Path
import sqlite3
from datetime import datetime, timezone
import threading
import webbrowser


def backup(path):
    folder = path.parent / "backups"
    folder.mkdir(exist_ok=True)
    target = folder / datetime.now(timezone.utc).strftime("shop-%Y%m%dT%H%M%S%fZ.sqlite3")
    from contextlib import closing
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as source:
        with closing(sqlite3.connect(target)) as dest:
            source.backup(dest)
            if dest.execute("PRAGMA quick_check").fetchone() != ("ok",):
                raise RuntimeError("Backup validation failed")
    print("Backup saved", target)
    return target


def initialize(path):
    from django.core.management import call_command
    from django.db import connection
    from django.db.migrations.executor import MigrationExecutor
    from core.models import Part, PartInstallation, DrawingReference, InstallationRequirement
    existing = path.exists() and path.stat().st_size > 0
    executor = MigrationExecutor(connection)
    targets = executor.loader.graph.leaf_nodes()
    pending = executor.migration_plan(targets)
    if existing and pending:
        backup(path)
    if existing:
        applied = {name for app, name in executor.loader.applied_migrations if app == "core"}
        known = {name for app, name in executor.loader.disk_migrations if app == "core"}
        if not applied or applied - known:
            raise RuntimeError("Unrecognized shop migration history. Preserve the original and reconcile on a copy.")
        tables = set(connection.introspection.table_names())
        if "0002_installation_references" not in applied and tables.intersection(
                {"core_partinstallation", "core_drawingreference"}):
            raise RuntimeError("Existing location tables need migration reconciliation. No upgrade attempted.")
        if "0002_installation_references" not in applied:
            with connection.cursor() as cursor:
                old = {column.name for column in connection.introspection.get_table_description(cursor, "core_part")}
            if old != {"id", "part_number", "description", "notes", "sta", "bl", "wl", "dwg", "sht", "rev"}:
                raise RuntimeError("Unexpected legacy columns. No upgrade attempted.")
    if pending:
        call_command("migrate", interactive=False, verbosity=0)
    with connection.cursor() as cursor:
        for model in (Part, PartInstallation, DrawingReference, InstallationRequirement):
            fields = connection.introspection.get_table_description(cursor, model._meta.db_table)
            if {f.name for f in fields} != {f.column for f in model._meta.local_fields}:
                raise RuntimeError("Unexpected schema. Check the shop database before startup.")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--create-admin", action="store_true")
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--backup", action="store_true")
    parser.add_argument("--no-browser", action="store_true")
    args = parser.parse_args()
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
    import django
    django.setup()
    from django.conf import settings
    from django.contrib.auth import get_user_model
    from django.core.management import call_command
    from django.core.wsgi import get_wsgi_application
    from waitress import create_server
    logs = settings.BASE_DIR / "logs"
    logs.mkdir(exist_ok=True)
    handler = RotatingFileHandler(logs / "server.log", maxBytes=1000000, backupCount=3, encoding="utf8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    logging.getLogger().addHandler(handler)
    path = Path(settings.DATABASES["default"]["NAME"])
    print("Shop database", path, flush=True)
    if args.backup:
        if not path.is_file() or not path.stat().st_size:
            raise RuntimeError("No database available for backup")
        backup(path)
        return
    initialize(path)
    call_command("check")
    if args.check:
        return
    if args.create_admin or not get_user_model().objects.filter(is_superuser=True, is_active=True).exists():
        print("Create a named shop administrator account.")
        call_command("createsuperuser", interactive=True)
        if args.create_admin:
            return
        if not get_user_model().objects.filter(is_superuser=True, is_active=True).exists():
            raise RuntimeError("Administrator setup was cancelled.")
    host = os.getenv("RM_BIND", "127.0.0.1")
    port = int(os.getenv("RM_PORT", "8000"))
    local = "127.0.0.1" if host == "0.0.0.0" else host
    if local not in settings.ALLOWED_HOSTS:
        raise RuntimeError("Include the local address in RM_ALLOWED_HOSTS.")
    server = create_server(get_wsgi_application(), host=host, port=port, threads=6)
    url = f"http://{local}:{port}/"
    print("Serving", url, "Allowed hosts", settings.ALLOWED_HOSTS, flush=True)
    if not args.no_browser:
        threading.Timer(0.5, webbrowser.open, args=(url,)).start()
    server.run()


if __name__ == "__main__":
    try:
        main()
    except Exception:
        logging.exception("Startup failed")
        raise
