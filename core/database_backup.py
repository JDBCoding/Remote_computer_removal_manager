"""Verified SQLite snapshots. Never copy a live database file directly."""
import json
import logging
import os
import re
import sqlite3
import threading
import time
import uuid
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path

LOCK = threading.RLock()
PATTERN = re.compile(r"shop-(daily|manual|pre-migrate)-([0-9]{8}T[0-9]{12}Z)-[a-f0-9]{8}\.sqlite3$")
LEGACY = re.compile(r"shop-[0-9]{8}T[0-9]{12}Z\.sqlite3$")


def database_path():
    from django.conf import settings
    return Path(settings.DATABASES["default"]["NAME"])


def backup_folder(path):
    configured = os.getenv("RM_BACKUP_DIR", "").strip()
    folder = Path(configured).expanduser() if configured else path.parent / "backups"
    if configured and not folder.is_absolute():
        raise ValueError("RM_BACKUP_DIR must be an absolute path.")
    return folder


def status_path(path):
    return path.parent / ".rm-backup-status.json"


def write_status(path, **values):
    target = status_path(path)
    temp = target.with_name(target.name + "." + uuid.uuid4().hex + ".tmp")
    try:
        with temp.open("w", encoding="utf8") as stream:
            json.dump(values, stream)
        temp.replace(target)
    finally:
        temp.unlink(missing_ok=True)


def read_status(path):
    try:
        return json.loads(status_path(path).read_text(encoding="utf8"))
    except (OSError, ValueError):
        return {}


def snapshots(path):
    folder = backup_folder(path)
    if not folder.exists():
        return []
    result = []
    for item in folder.iterdir():
        match = PATTERN.fullmatch(item.name)
        if match and item.is_file() and not item.is_symlink():
            try:
                stamp = datetime.strptime(match[2], "%Y%m%dT%H%M%S%fZ").replace(tzinfo=timezone.utc)
            except ValueError:
                continue
            result.append((stamp, match[1], item))
    return sorted(result, reverse=True)


def prune_daily(path):
    # Retain one snapshot per day for 30 days; never prune manual,
    # pre-migration, legacy, or unrelated files.
    cutoff = datetime.now(timezone.utc).date() - timedelta(days=29)
    seen = set()
    for stamp, kind, item in snapshots(path):
        if kind != "daily":
            continue
        if stamp.date() < cutoff or stamp.date() in seen:
            item.unlink()
        else:
            seen.add(stamp.date())


def backup(path, kind="manual"):
    path = Path(path)
    if kind not in ("daily", "manual", "pre-migrate"):
        raise ValueError("Invalid backup type.")
    with LOCK:
        now = datetime.now(timezone.utc)
        temporary = None
        try:
            if not path.is_file() or not path.stat().st_size:
                raise RuntimeError("No existing database available for backup.")
            folder = backup_folder(path)
            folder.mkdir(parents=True, exist_ok=True)
            target = folder / ("shop-" + kind + "-" + now.strftime("%Y%m%dT%H%M%S%fZ") + "-" + uuid.uuid4().hex[:8] + ".sqlite3")
            temporary = target.with_suffix(".partial")
            # Plain filesystem paths work for Windows UNC shares. Do not
            # construct a file URI with a non-local authority.
            deadline = time.monotonic() + 120
            def progress(status, remaining, total):
                if time.monotonic() > deadline:
                    raise TimeoutError("SQLite backup exceeded its time limit.")
            with closing(sqlite3.connect(str(path), timeout=15)) as source:
                source.execute("PRAGMA query_only=ON")
                with closing(sqlite3.connect(str(temporary), timeout=15)) as dest:
                    source.backup(dest, pages=128, progress=progress, sleep=0.1)
                    if dest.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
                        raise RuntimeError("Backup integrity check failed.")
            temporary.replace(target)
            if kind == "daily":
                prune_daily(path)
            write_status(path, state="success", attempted_at=now.isoformat(),
                         last_success=now.isoformat(), filename=target.name, kind=kind)
            logging.info("Verified database backup saved: %s", target)
            return target
        except Exception:
            previous = read_status(path)
            try:
                write_status(path, state="failed", attempted_at=now.isoformat(),
                             last_success=previous.get("last_success"), filename=previous.get("filename"),
                             error="Backup or retention failed. Check server logs and storage permissions.")
            except OSError:
                logging.exception("Could not record backup status")
            logging.exception("Database backup failed")
            raise
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)


def daily_if_due(path):
    with LOCK:
        today = datetime.now(timezone.utc).date()
        if not any(kind == "daily" and stamp.date() == today for stamp, kind, _ in snapshots(path)):
            return backup(path, "daily")


def scheduled_backups(path, stop):
    while not stop.is_set():
        try:
            daily_if_due(path)
        except Exception:
            logging.exception("Automatic database backup failed")
            # A folder listing failure may happen before backup() starts.
            try:
                previous = read_status(path)
                write_status(path, state="failed", attempted_at=datetime.now(timezone.utc).isoformat(),
                             last_success=previous.get("last_success"), filename=previous.get("filename"),
                             error="Automatic backup failed. Check server logs and storage permissions.")
            except OSError:
                logging.exception("Could not record backup status")
        if stop.wait(3600):
            break
