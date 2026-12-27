# Copyright © 2026 Devin B. Royal. All Rights Reserved.
"""
JAVA1KIND™ Website Backup & Recovery Toolkit — Test Suite
Product ID: J1K-WBR-009

Includes backup restoration testing per product requirements:
"A backup is not considered verified until restoration has been
successfully tested."
"""

import os
import sys
import io
import tarfile
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent / "src"))
from core.backup_recovery import (
    BackupRecord,
    WebsiteBackupEngine,
    WebsiteEntry,
    _sha256_file,
)


class TestBackupCreation(unittest.TestCase):

    def _make_website(self, tmpdir):
        """Create a minimal website directory for testing."""
        Path(os.path.join(tmpdir, "index.html")).write_text("<html><body>Hello</body></html>")
        Path(os.path.join(tmpdir, "style.css")).write_text("body { margin: 0; }")
        os.makedirs(os.path.join(tmpdir, "assets"), exist_ok=True)
        Path(os.path.join(tmpdir, "assets", "logo.txt")).write_text("LOGO DATA")

    def test_creates_full_backup(self):
        with tempfile.TemporaryDirectory() as site_dir:
            with tempfile.TemporaryDirectory() as storage_dir:
                self._make_website(site_dir)
                engine = WebsiteBackupEngine(storage_dir)
                website = WebsiteEntry(id="site1", name="Test Site", path=site_dir)
                record = engine.create_full_backup(website)
                self.assertIsNotNone(record)
                self.assertEqual(record.backup_type, "full")
                self.assertTrue(os.path.exists(record.archive_path))
                self.assertGreater(record.file_count, 0)
                self.assertGreater(record.total_bytes, 0)

    def test_full_backup_has_valid_sha256(self):
        with tempfile.TemporaryDirectory() as site_dir:
            with tempfile.TemporaryDirectory() as storage_dir:
                self._make_website(site_dir)
                engine = WebsiteBackupEngine(storage_dir)
                website = WebsiteEntry(id="site1", name="Test Site", path=site_dir)
                record = engine.create_full_backup(website)
                # Verify SHA-256 matches archive
                actual_hash = _sha256_file(record.archive_path)
                self.assertEqual(actual_hash, record.archive_sha256)

    def test_invalid_path_raises(self):
        with tempfile.TemporaryDirectory() as storage_dir:
            engine = WebsiteBackupEngine(storage_dir)
            website = WebsiteEntry(id="s1", name="Bad", path="/nonexistent/path/xyz")
            with self.assertRaises(ValueError):
                engine.create_full_backup(website)

    def test_creates_incremental_backup(self):
        with tempfile.TemporaryDirectory() as site_dir:
            with tempfile.TemporaryDirectory() as storage_dir:
                self._make_website(site_dir)
                engine = WebsiteBackupEngine(storage_dir)
                website = WebsiteEntry(id="site1", name="Test Site", path=site_dir)
                # Full backup
                full_record = engine.create_full_backup(website)
                # Modify a file
                Path(os.path.join(site_dir, "index.html")).write_text("<html><body>Updated</body></html>")
                # Incremental
                incr_record = engine.create_incremental_backup(website, full_record)
                self.assertEqual(incr_record.backup_type, "incremental")
                self.assertEqual(incr_record.base_backup_id, full_record.id)
                # Only changed files
                self.assertEqual(incr_record.file_count, 1)


class TestBackupVerificationAndRestore(unittest.TestCase):

    def _make_website(self, tmpdir):
        Path(os.path.join(tmpdir, "index.html")).write_text("<html>Test Page</html>")
        Path(os.path.join(tmpdir, "data.txt")).write_text("Important data line 1\nLine 2\n")

    def test_integrity_check_passes_for_valid_backup(self):
        with tempfile.TemporaryDirectory() as site_dir:
            with tempfile.TemporaryDirectory() as storage_dir:
                self._make_website(site_dir)
                engine = WebsiteBackupEngine(storage_dir)
                website = WebsiteEntry(id="s1", name="Site", path=site_dir)
                record = engine.create_full_backup(website)
                result = engine.verify_backup_integrity(record)
                self.assertTrue(result["valid"])

    def test_integrity_check_fails_on_tampered_archive(self):
        with tempfile.TemporaryDirectory() as site_dir:
            with tempfile.TemporaryDirectory() as storage_dir:
                self._make_website(site_dir)
                engine = WebsiteBackupEngine(storage_dir)
                website = WebsiteEntry(id="s1", name="Site", path=site_dir)
                record = engine.create_full_backup(website)
                # Tamper with archive
                with open(record.archive_path, "ab") as fh:
                    fh.write(b"TAMPERED")
                result = engine.verify_backup_integrity(record)
                self.assertFalse(result["valid"])

    def test_restore_to_isolated_directory(self):
        """
        CRITICAL TEST: Verifies backup restoration per product requirement
        "A backup is not considered verified until restoration has been
        successfully tested."
        """
        with tempfile.TemporaryDirectory() as site_dir:
            with tempfile.TemporaryDirectory() as storage_dir:
                with tempfile.TemporaryDirectory() as restore_dir:
                    self._make_website(site_dir)
                    engine = WebsiteBackupEngine(storage_dir)
                    website = WebsiteEntry(id="s1", name="Site", path=site_dir)
                    record = engine.create_full_backup(website)
                    result = engine.restore_backup(record, restore_dir)
                    self.assertTrue(result["success"])
                    # Verify restored files exist
                    self.assertTrue(os.path.exists(os.path.join(restore_dir, "index.html")))
                    self.assertTrue(os.path.exists(os.path.join(restore_dir, "data.txt")))
                    # Verify content
                    restored_content = Path(os.path.join(restore_dir, "data.txt")).read_text()
                    self.assertIn("Important data", restored_content)
                    # Verify backup is now marked as verified
                    self.assertTrue(record.is_verified)

    def test_restore_marks_backup_verified(self):
        with tempfile.TemporaryDirectory() as site_dir:
            with tempfile.TemporaryDirectory() as storage_dir:
                with tempfile.TemporaryDirectory() as restore_dir:
                    self._make_website(site_dir)
                    engine = WebsiteBackupEngine(storage_dir)
                    website = WebsiteEntry(id="s1", name="Site", path=site_dir)
                    record = engine.create_full_backup(website)
                    self.assertFalse(record.is_verified)
                    engine.restore_backup(record, restore_dir)
                    self.assertTrue(record.is_verified)


class TestRetentionPolicy(unittest.TestCase):

    def test_retention_removes_old_backups(self):
        with tempfile.TemporaryDirectory() as site_dir:
            with tempfile.TemporaryDirectory() as storage_dir:
                Path(os.path.join(site_dir, "file.txt")).write_text("content")
                engine = WebsiteBackupEngine(storage_dir)
                website = WebsiteEntry(id="s1", name="Site", path=site_dir)
                # Create 5 backups
                records = []
                for _ in range(5):
                    records.append(engine.create_full_backup(website))
                # Apply retention: keep last 3
                removed = engine.apply_retention_policy("s1", keep_last_n=3)
                self.assertEqual(len(removed), 2)
                remaining = engine.list_backups()
                site_backups = [b for b in remaining if b.website_id == "s1"]
                self.assertEqual(len(site_backups), 3)


class TestRestorePathTraversal(unittest.TestCase):
    """Regression: crafted archives must never write outside restore dir."""

    def _crafted_record(self, storage_dir, members):
        archive = os.path.join(storage_dir, "crafted.tar.gz")
        with tarfile.open(archive, "w:gz") as tar:
            for name, data, link in members:
                info = tarfile.TarInfo(name)
                if link is not None:
                    info.type = tarfile.SYMTYPE
                    info.linkname = link
                    tar.addfile(info)
                else:
                    info.size = len(data)
                    tar.addfile(info, io.BytesIO(data))
        return BackupRecord(
            id="crafted", website_id="s1", website_name="Site",
            backup_type="full", created_at=0, archive_path=archive,
            archive_sha256=_sha256_file(archive), file_count=len(members),
            total_bytes=0)

    def _assert_blocked(self, members, escape_name):
        with tempfile.TemporaryDirectory() as storage_dir:
            with tempfile.TemporaryDirectory() as parent:
                restore_dir = os.path.join(parent, "restore")
                engine = WebsiteBackupEngine(storage_dir)
                record = self._crafted_record(storage_dir, members)
                result = engine.restore_backup(record, restore_dir)
                self.assertFalse(result["success"], result)
                self.assertFalse(os.path.exists(os.path.join(parent, escape_name)))
                self.assertFalse(record.is_verified)

    def test_dotdot_member_rejected(self):
        self._assert_blocked([("../escape.txt", b"pwned", None)], "escape.txt")

    def test_absolute_member_rejected(self):
        with tempfile.TemporaryDirectory() as parent:
            target = os.path.join(parent, "abs-escape.txt")
            self._assert_blocked([(target, b"pwned", None)], "abs-escape.txt")
            self.assertFalse(os.path.exists(target))

    def test_symlink_member_rejected(self):
        self._assert_blocked(
            [("link", None, "/tmp"), ("link/escape.txt", b"pwned", None)],
            "escape.txt")

    def test_nested_dotdot_rejected(self):
        self._assert_blocked([("a/../../escape.txt", b"pwned", None)], "escape.txt")

    def test_restore_through_preexisting_symlink_rejected(self):
        with tempfile.TemporaryDirectory() as storage_dir:
            with tempfile.TemporaryDirectory() as parent:
                outside = os.path.join(parent, "outside"); os.makedirs(outside)
                restore_dir = os.path.join(parent, "restore"); os.makedirs(restore_dir)
                os.symlink(outside, os.path.join(restore_dir, "sub"))
                engine = WebsiteBackupEngine(storage_dir)
                record = self._crafted_record(storage_dir, [("sub/escape.txt", b"pwned", None)])
                result = engine.restore_backup(record, restore_dir)
                self.assertFalse(result["success"], result)
                self.assertFalse(os.path.exists(os.path.join(outside, "escape.txt")))

    def test_archive_bytes_and_unique_ids_and_incremental_manifest(self):
        with tempfile.TemporaryDirectory() as site_dir:
            with tempfile.TemporaryDirectory() as storage_dir:
                Path(os.path.join(site_dir, "index.html")).write_text("<html>v1</html>")
                engine = WebsiteBackupEngine(storage_dir)
                website = WebsiteEntry(id="s1", name="Site", path=site_dir)
                first = engine.create_full_backup(website)
                second = engine.create_full_backup(website)
                self.assertNotEqual(first.id, second.id)
                self.assertEqual(first.archive_bytes, os.path.getsize(first.archive_path))
                Path(os.path.join(site_dir, "index.html")).write_text("<html>v2 changed</html>")
                incr = engine.create_incremental_backup(website, second)
                manifests = list(Path(incr.archive_path).parent.glob("*.manifest.json"))
                self.assertEqual(len(manifests), 1)
                self.assertEqual(incr.archive_bytes, os.path.getsize(incr.archive_path))


if __name__ == "__main__":
    unittest.main(verbosity=2)

# Copyright © 2026 Devin B. Royal. All Rights Reserved.
