"""Launch one local SQLite-backed shop server."""
import argparse
import logging
from logging.handlers import RotatingFileHandler
import os
from pathlib import Path
import sqlite3
from datetime import datetime, timezone
import threading
import re
from datetime import timedelta
import webbrowser


def backup(path):
    folder = path.parent / "backups"
    folder.mkdir(exist_ok=True)
    target = folder / datetime.now(timezone.utc).strftime("shop-%Y%m%dT%H%M%S%fZ.sqlite3")
    from contextlib import closing
    temporary = target.with_suffix(".partial")
    try:
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as source:
            with closing(sqlite3.connect(temporary)) as dest:
                source.backup(dest)
                if dest.execute("PRAGMA quick_check").fetchone() != ("ok",):
                    raise RuntimeError("Backup validation failed")
        temporary.replace(target)
    finally:
        temporary.unlink(missing_ok=True)
    print("Backup saved", target)
    return target


def prune_backups(path):
    """Keep hourly snapshots for 24 hours, then one per UTC day for 30 days."""
    now = datetime.now(timezone.utc)
    days = set()
    for item in sorted((path.parent / "backups").glob("shop-*.sqlite3"), reverse=True):
        if not re.fullmatch(r"shop-\d{8}T\d{12}Z\.sqlite3", item.name):
            continue
        stamp = datetime.strptime(item.stem[5:], "%Y%m%dT%H%M%S%fZ").replace(tzinfo=timezone.utc)
        age = now - stamp
        if age > timedelta(days=30) or (age > timedelta(days=1) and stamp.date() in days):
            item.unlink()
        else:
            days.add(stamp.date())


def scheduled_backups(path, stop):
    while not stop.wait(3600):
        try:
            backup(path)
            prune_backups(path)
        except Exception:
            logging.exception("Scheduled backup failed")


def initialize(path):
    from django.core.management import call_command
    from django.db import connection
    from django.db.migrations.executor import MigrationExecutor
    from core.models import (Part, PartInstallation, DrawingReference, InstallationRequirement,
                             RemovalPackage, RemovalPackageMember, RemovalPackageRevision)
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
        for model in (Part, PartInstallation, DrawingReference, InstallationRequirement,
                      RemovalPackage, RemovalPackageMember, RemovalPackageRevision):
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
    host = os.getenv("RM_BIND", "0.0.0.0")
    port = int(os.getenv("RM_PORT", "8000"))
    local = "127.0.0.1" if host == "0.0.0.0" else host
    if local not in settings.ALLOWED_HOSTS:
        raise RuntimeError("Include the local address in RM_ALLOWED_HOSTS.")
    server = create_server(get_wsgi_application(), host=host, port=port, threads=6)
    from django.db import connection
    with connection.cursor() as cursor:
        cursor.execute("PRAGMA journal_mode=WAL")
        if cursor.fetchone()[0].lower() != "wal":
            raise RuntimeError("Could not enable SQLite WAL; use a local disk.")
    backup(path)
    prune_backups(path)
    stop = threading.Event()
    worker = threading.Thread(target=scheduled_backups, args=(path, stop), daemon=True)
    worker.start()
    from core.notifications import notification_worker
    mail_worker = threading.Thread(target=notification_worker, args=(stop,), daemon=True)
    mail_worker.start()
    from core.updates import startup_check
    threading.Thread(target=startup_check, daemon=True).start()
    url = f"http://{local}:{port}/"
    print("Serving", url, "Allowed hosts", settings.ALLOWED_HOSTS, flush=True)
    if not args.no_browser:
        threading.Timer(0.5, webbrowser.open, args=(url,)).start()
    if host == "0.0.0.0":
        for address in settings.ALLOWED_HOSTS:
            if address not in ("localhost", "127.0.0.1", "[::1]"):
                print(f"Browser access: http://{address}:{port}/", flush=True)
    try:
        server.run()
    finally:
        stop.set()
        server.close()
        worker.join(timeout=5)
        mail_worker.join(timeout=5)


if __name__ == "__main__":
    try:
        main()
    except Exception:
        logging.exception("Startup failed")
        raise
