import os
import sqlite3
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from contextlib import closing
from django.test import SimpleTestCase
from .database_backup import backup, daily_if_due, read_status, snapshots


class BackupTests(SimpleTestCase):
    def test_snapshot_includes_committed_wal_and_preserves_source(self):
        with TemporaryDirectory() as root, patch.dict(os.environ, {"RM_BACKUP_DIR": str(Path(root) / "separate")}):
            source = Path(root) / "source.sqlite3"
            with closing(sqlite3.connect(source)) as db:
                db.execute("PRAGMA journal_mode=WAL")
                db.execute("CREATE TABLE sample (value TEXT)")
                db.execute("INSERT INTO sample VALUES ('synthetic')")
                db.commit()
                target = backup(source)
                with closing(sqlite3.connect(target)) as copy:
                    self.assertEqual(copy.execute("SELECT value FROM sample").fetchall(), [("synthetic",)])
                    self.assertEqual(copy.execute("PRAGMA integrity_check").fetchone(), ("ok",))
                self.assertEqual(read_status(source)["state"], "success")
                daily_if_due(source)
                self.assertIsNone(daily_if_due(source))
                self.assertEqual(len(snapshots(source)), 2)

    def test_missing_source_does_not_create_empty_database(self):
        with TemporaryDirectory() as root, patch.dict(os.environ, {"RM_BACKUP_DIR": str(Path(root) / "separate")}):
            source = Path(root) / "missing.sqlite3"
            with self.assertRaises(RuntimeError):
                backup(source)
            self.assertFalse(source.exists())
            self.assertEqual(read_status(source)["state"], "failed")
