"""Non-blocking release discovery. No downloads or execution from web requests."""
import json
import logging
import os
import re
import threading
from urllib.request import Request, urlopen
from urllib.error import URLError
from django.core.exceptions import PermissionDenied
from django.shortcuts import render

VERSION = "0.1.0"
RELEASE_API = "https://api.github.com/repos/JDBCoding/Remote_computer_removal_manager/releases/latest"
RELEASE_PAGE = "https://github.com/JDBCoding/Remote_computer_removal_manager/releases"
_lock = threading.Lock()
_status = {"state": "not_checked"}


def version_tuple(value):
    if not isinstance(value, str):
        return None
    match = re.fullmatch(r"v?(\d{1,6})\.(\d{1,6})\.(\d{1,6})", value)
    return tuple(map(int, match.groups())) if match else None


def check_release():
    if os.getenv("RM_UPDATE_CHECK", "0") != "1":
        return {"state": "disabled"}
    request = Request(RELEASE_API, headers={"Accept": "application/vnd.github+json",
                                           "User-Agent": "RemovalManager-UpdateCheck"})
    # Private repositories require an approved distribution mechanism; no credentials sent.
    with urlopen(request, timeout=5) as response:
        if response.geturl() != RELEASE_API:
            raise ValueError("Unexpected release endpoint")
        raw = response.read(512001)
    if len(raw) > 512000:
        raise ValueError("Release response too large")
    release = json.loads(raw)
    if not isinstance(release, dict):
        raise ValueError("Invalid release response")
    tag = release.get("tag_name", "")
    candidate = version_tuple(tag)
    if not candidate or release.get("draft") or release.get("prerelease"):
        return {"state": "unavailable"}
    if candidate <= version_tuple(VERSION):
        return {"state": "current"}
    return {"state": "available", "version": tag, "notes": str(release.get("body") or "")[:8000]}


def startup_check():
    global _status
    try:
        result = check_release()
    except (OSError, URLError, ValueError, TypeError):
        logging.info("Release check unavailable; continuing offline.")
        result = {"state": "unavailable"}
    with _lock:
        _status = result


def update_status(request):
    if not request.user.is_active or not request.user.is_superuser:
        raise PermissionDenied
    with _lock:
        status = dict(_status)
    return render(request, "core/update_status.html", {
        "status": status, "version": VERSION, "release_page": RELEASE_PAGE})
