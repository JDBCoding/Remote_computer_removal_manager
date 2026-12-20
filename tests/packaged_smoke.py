"""Start the actual packaged executable on loopback using synthetic data only."""
import os
from pathlib import Path
import socket
import sqlite3
import subprocess
import sys
import time
from urllib.request import urlopen

PART_NUMBER = "PACKAGE-001"
# Part.save() normalizes descriptions to uppercase; validate the persisted value.
EXPECTED_DESCRIPTION = "SYNTHETIC PACKAGED PART"


def assert_synthetic_database(db):
    assert db.execute("PRAGMA integrity_check").fetchone() == ("ok",)
    actual = db.execute("SELECT description FROM core_part WHERE part_number=?", (PART_NUMBER,)).fetchone()
    assert actual == (EXPECTED_DESCRIPTION,), f"Unexpected persisted description: {actual!r}"
    assert db.execute("SELECT count(*) FROM core_removalpackage WHERE name='Synthetic packaged group'").fetchone() == (1,)
    assert db.execute("SELECT count(*) FROM core_removalpackagemember WHERE part_id=?", (PART_NUMBER,)).fetchone() == (1,)
    assert db.execute("SELECT count(*) FROM core_removalpackagerevision WHERE number=1").fetchone() == (1,)
    assert db.execute("SELECT count(*) FROM auth_user WHERE username=? AND is_superuser=1 AND is_active=1",
                      ("synthetic-admin",)).fetchone() == (1,), "Synthetic administrator missing"

def main():
    data = Path(os.environ["RM_DATA_DIR"]).resolve()
    if "synthetic" not in data.name:
        raise RuntimeError("Synthetic directory required")
    sys.path.insert(0, os.getcwd())
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
    import django
    django.setup()
    from django.contrib.auth import get_user_model
    from django.db import connections
    from core.models import Part, RemovalPackage, RemovalPackageRevision
    get_user_model().objects.create_superuser(username="synthetic-admin", password="synthetic-test-only")
    part = Part.objects.create(part_number=PART_NUMBER, description="Synthetic packaged part")
    part.ensure_default_installation()
    package = RemovalPackage.objects.create(name="Synthetic packaged group")
    package.parts.add(part)
    RemovalPackageRevision.objects.create(package=package, number=1, name=package.name, part_numbers=[part.pk])
    # Prove the fixture is correct before testing the backup mechanism.
    connections.close_all()
    from contextlib import closing
    with closing(sqlite3.connect(data / "db.sqlite3")) as db:
        assert_synthetic_database(db)
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    env = dict(os.environ, RM_BIND="127.0.0.1", RM_PORT=str(port), RM_ALLOWED_HOSTS="127.0.0.1", RM_UPDATE_CHECK="0", RM_SMTP_HOST="", RM_SMTP_FROM="", RM_REVIEW_EMAIL="", RM_FEEDBACK_EMAIL="")
    base = f"http://127.0.0.1:{port}"
    exe = Path("dist/RemovalManager/RemovalManager.exe").resolve()
    log = data / "packaged-smoke.log"
    with log.open("w", encoding="utf-8") as output:
        process = subprocess.Popen([str(exe), "--no-browser"], env=env, stdout=output, stderr=subprocess.STDOUT)
        try:
            for _ in range(120):
                if process.poll() is not None:
                    raise RuntimeError("Packaged server exited")
                try:
                    with urlopen(base + "/?part_number=PACKAGE-001", timeout=2) as response:
                        body = response.read().decode()
                        assert PART_NUMBER in body and EXPECTED_DESCRIPTION in body
                    break
                except OSError:
                    time.sleep(.5)
            else:
                raise RuntimeError("Packaged server did not start")
            for asset in ("workstation.css", "industrial.css", "aerospace.css"):
                with urlopen(base + "/static/core/" + asset, timeout=5) as response:
                    assert response.status == 200
                    assert len(response.read()) > 100
            with urlopen(base + "/contact/", timeout=5) as response:
                body = response.read().decode()
                assert "Contact Me" in body and "Your feedback will still be saved" in body
                assert 'type="submit" class="btn btn-primary">Send Feedback' in body
            with urlopen(base + "/packages/", timeout=5) as response:
                assert "Synthetic packaged group" in response.read().decode()
            with urlopen(base + f"/packages/{package.pk}/", timeout=5) as response:
                assert PART_NUMBER in response.read().decode()
            snapshots = sorted((data / "backups").glob("shop-*.sqlite3"))
            assert snapshots, "No startup backup"
            with closing(sqlite3.connect(snapshots[-1].as_uri() + "?mode=ro", uri=True)) as db:
                assert_synthetic_database(db)
        finally:
            process.terminate()
            process.wait(timeout=20)
    # Restore into a fresh synthetic directory, never overwrite the source database.
    import tempfile
    with tempfile.TemporaryDirectory(prefix="restored-synthetic-", dir=data.parent) as restored:
        restored_path = Path(restored) / "db.sqlite3"
        with closing(sqlite3.connect(snapshots[-1].as_uri() + "?mode=ro", uri=True)) as source:
            with closing(sqlite3.connect(restored_path)) as destination:
                source.backup(destination)
                assert_synthetic_database(destination)
        restored_env = dict(env, RM_DATA_DIR=restored)
        with (Path(restored) / "restore.log").open("w", encoding="utf-8") as output:
            process = subprocess.Popen([str(exe), "--no-browser"], env=restored_env,
                                       stdout=output, stderr=subprocess.STDOUT)
            try:
                for _ in range(120):
                    if process.poll() is not None:
                        raise RuntimeError("Restored packaged server exited")
                    try:
                        with urlopen(base + "/?part_number=PACKAGE-001", timeout=2) as response:
                            body = response.read().decode()
                            assert PART_NUMBER in body and EXPECTED_DESCRIPTION in body
                        break
                    except OSError:
                        time.sleep(.5)
                else:
                    raise RuntimeError("Restored packaged server did not start")
                with closing(sqlite3.connect(restored_path)) as db:
                    assert_synthetic_database(db)
            finally:
                process.terminate()
                process.wait(timeout=20)
    print("Packaged HTTP server, static files, startup backup and isolated restoration passed")

if __name__ == "__main__":
    main()
