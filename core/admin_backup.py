from django.contrib import admin, messages
from django.core.exceptions import PermissionDenied
from django.shortcuts import render, redirect
from django.views.decorators.http import require_http_methods
from .database_backup import database_path, backup_folder, backup, read_status, snapshots
from datetime import datetime, timedelta, timezone


@require_http_methods(["GET", "POST"])
def backup_view(request):
    if not request.user.is_active or not request.user.is_superuser:
        raise PermissionDenied
    path = database_path()
    if request.method == "POST":
        try:
            target = backup(path)
        except Exception:
            messages.error(request, "Backup failed. Check server logs and storage permissions.")
        else:
            messages.success(request, "Verified backup saved: " + target.name)
        return redirect("database_backups")
    status = read_status(path)
    try:
        folder = backup_folder(path)
        rows = snapshots(path)
        error = ""
    except (OSError, ValueError):
        folder, rows, error = "Unavailable", [], "Backup folder unavailable. Check configuration and permissions."
    latest = rows[0][0] if rows else None
    stale = latest is None or datetime.now(timezone.utc) - latest > timedelta(hours=24)
    return render(request, "admin/database_backups.html", {
        **admin.site.each_context(request), "title": "Database backups",
        "folder": folder, "status": status, "rows": rows[:50], "error": error,
        "stale": stale, "latest": latest,
    })
