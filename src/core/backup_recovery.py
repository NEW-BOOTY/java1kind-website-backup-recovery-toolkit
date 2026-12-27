# Copyright © 2026 Devin B. Royal. All Rights Reserved.
"""
JAVA1KIND™ Website Backup & Recovery Toolkit
Product ID: J1K-WBR-009
Version: 1.0.0

Protect website owners from data loss, hosting failures,
accidental deletion, and failed updates.

A backup is not considered verified until restoration has been
successfully tested in an isolated environment.
"""

import gzip
import hashlib
import json
import os
import shutil
import tarfile
import tempfile
import time
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Optional


# ─────────────────────────────────────────────────────────────────── #
# DATA MODELS
# ─────────────────────────────────────────────────────────────────── #

@dataclass
class WebsiteEntry:
    id: str
    name: str
    path: str                   # local directory or mount point
    url: str = ""
    website_type: str = "static"  # static | wordpress | generic
    created_at: int = field(default_factory=lambda: int(time.time()))


@dataclass
class BackupRecord:
    id: str
    website_id: str
    website_name: str
    backup_type: str            # full | incremental
    created_at: int
    archive_path: str
    archive_sha256: str
    file_count: int
    total_bytes: int
    compressed: bool = True
    encrypted: bool = False
    base_backup_id: Optional[str] = None  # for incremental
    is_verified: bool = False   # True only after successful restore test
    verification_path: Optional[str] = None
    archive_bytes: int = 0      # on-disk .tar.gz size (total_bytes is uncompressed)


# ─────────────────────────────────────────────────────────────────── #
# BACKUP ENGINE
# ─────────────────────────────────────────────────────────────────── #

IGNORE_PATTERNS = {
    "__pycache__", ".git", "node_modules", ".venv", "*.log",
    "*.tmp", ".DS_Store", "Thumbs.db",
}


def _should_ignore(rel_path: str) -> bool:
    parts = rel_path.replace("\\", "/").split("/")
    for part in parts:
        for pattern in IGNORE_PATTERNS:
            if pattern.startswith("*"):
                if part.endswith(pattern[1:]):
                    return True
            elif part == pattern:
                return True
    return False


def _sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _sha256_directory(path: str) -> dict[str, str]:
    """Returns {relative_path: sha256} for all files in directory."""
    manifest = {}
    for root, dirs, files in os.walk(path):
        dirs[:] = sorted(d for d in dirs if not _should_ignore(d) and not os.path.islink(os.path.join(root, d)))
        for fname in sorted(files):
            fpath = os.path.join(root, fname)
            if os.path.islink(fpath):
                continue
            rel = os.path.relpath(fpath, path)
            if not _should_ignore(rel):
                manifest[rel] = _sha256_file(fpath)
    return manifest


class WebsiteBackupEngine:
    """
    Creates and restores compressed website backups. Archives are NOT
    encrypted (encrypted is always False); store them somewhere private.
    Uses SHA-256 manifests for integrity verification.
    A backup is only marked is_verified=True after a successful restore test.
    """

    def __init__(self, storage_root: str):
        self._root = Path(storage_root)
        self._root.mkdir(parents=True, exist_ok=True)

    def create_full_backup(self, website: WebsiteEntry) -> BackupRecord:
        """Create a full compressed backup of the website directory."""
        if not os.path.isdir(website.path):
            raise ValueError(f"Website path does not exist or is not accessible: {website.path}")

        backup_id = f"full-{int(time.time() * 1000)}-{uuid.uuid4().hex[:8]}"
        backup_dir = self._root / backup_id
        backup_dir.mkdir(parents=True)
        archive_path = str(backup_dir / f"{backup_id}.tar.gz")

        # Collect files and compute manifest
        file_count = 0
        total_bytes = 0
        sha256_manifest = {}

        with tempfile.TemporaryDirectory() as staging:
            staging_path = Path(staging)
            for root, dirs, files in os.walk(website.path):
                dirs[:] = sorted(d for d in dirs if not _should_ignore(d) and not os.path.islink(os.path.join(root, d)))
                for fname in files:
                    fpath = os.path.join(root, fname)
                    if os.path.islink(fpath):
                        continue  # never follow symlinks out of the site tree
                    rel = os.path.relpath(fpath, website.path)
                    if _should_ignore(rel):
                        continue
                    dest = staging_path / rel
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(fpath, dest)
                    file_count += 1
                    size = os.path.getsize(fpath)
                    total_bytes += size
                    sha256_manifest[rel] = _sha256_file(fpath)

            with tarfile.open(archive_path, "w:gz") as tar:
                tar.add(staging, arcname=".")

        archive_hash = _sha256_file(archive_path)

        # Write SHA-256 manifest
        manifest_path = backup_dir / f"{backup_id}.manifest.json"
        manifest_path.write_text(json.dumps({
            "backup_id": backup_id,
            "website_id": website.id,
            "created_at": int(time.time()),
            "files": sha256_manifest,
            "archive_sha256": archive_hash,
        }, indent=2))

        record = BackupRecord(
            id=backup_id,
            website_id=website.id,
            website_name=website.name,
            backup_type="full",
            created_at=int(time.time()),
            archive_path=archive_path,
            archive_sha256=archive_hash,
            file_count=file_count,
            total_bytes=total_bytes,
            compressed=True,
            archive_bytes=os.path.getsize(archive_path),
        )
        # Save record
        (backup_dir / "record.json").write_text(json.dumps(asdict(record), indent=2))
        return record

    def create_incremental_backup(self, website: WebsiteEntry, base_record: BackupRecord) -> BackupRecord:
        """Create an incremental backup containing only changed files since base."""
        if not os.path.isdir(website.path):
            raise ValueError(f"Website path not accessible: {website.path}")

        # Load base manifest
        base_dir = Path(base_record.archive_path).parent
        manifest_files = list(base_dir.glob("*.manifest.json"))
        base_manifest = {}
        if manifest_files:
            try:
                data = json.loads(manifest_files[0].read_text())
                base_manifest = data.get("files", {})
            except Exception:
                pass

        # Find changed files
        current_hashes = _sha256_directory(website.path)
        changed_files = {
            rel: h for rel, h in current_hashes.items()
            if base_manifest.get(rel) != h
        }

        backup_id = f"incr-{int(time.time() * 1000)}-{uuid.uuid4().hex[:8]}"
        backup_dir = self._root / backup_id
        backup_dir.mkdir(parents=True)
        archive_path = str(backup_dir / f"{backup_id}.tar.gz")

        with tempfile.TemporaryDirectory() as staging:
            staging_path = Path(staging)
            for rel in changed_files:
                src = Path(website.path) / rel
                dest = staging_path / rel
                if src.exists():
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(src, dest)

            with tarfile.open(archive_path, "w:gz") as tar:
                tar.add(staging, arcname=".")

        archive_hash = _sha256_file(archive_path)
        (backup_dir / f"{backup_id}.manifest.json").write_text(json.dumps({
            "backup_id": backup_id, "website_id": website.id,
            "base_backup_id": base_record.id, "created_at": int(time.time()),
            "files": changed_files, "archive_sha256": archive_hash,
        }, indent=2))
        record = BackupRecord(
            id=backup_id,
            website_id=website.id,
            website_name=website.name,
            backup_type="incremental",
            created_at=int(time.time()),
            archive_path=archive_path,
            archive_sha256=archive_hash,
            file_count=len(changed_files),
            total_bytes=sum(os.path.getsize(Path(website.path) / r)
                            for r in changed_files if (Path(website.path) / r).exists()),
            compressed=True,
            archive_bytes=os.path.getsize(archive_path),
            base_backup_id=base_record.id,
        )
        (backup_dir / "record.json").write_text(json.dumps(asdict(record), indent=2))
        return record

    def verify_backup_integrity(self, record: BackupRecord) -> dict:
        """Verify archive exists and its SHA-256 matches the recorded value."""
        if not os.path.exists(record.archive_path):
            return {"valid": False, "reason": "Archive file not found"}
        actual_hash = _sha256_file(record.archive_path)
        if actual_hash != record.archive_sha256:
            return {"valid": False, "reason": f"Hash mismatch: expected {record.archive_sha256[:16]}... got {actual_hash[:16]}..."}
        return {"valid": True, "sha256": actual_hash}

    def restore_backup(self, record: BackupRecord, restore_path: str) -> dict:
        """
        Restore a backup to restore_path.
        IMPORTANT: Restoration should be tested in an isolated environment first.
        A backup is not considered verified until restore succeeds.
        """
        # Verify integrity before restore
        integrity = self.verify_backup_integrity(record)
        if not integrity["valid"]:
            return {"success": False, "error": f"Backup integrity check failed: {integrity['reason']}"}

        base = Path(restore_path).resolve()
        base.mkdir(parents=True, exist_ok=True)
        try:
            with tarfile.open(record.archive_path, "r:gz") as tar:
                members = tar.getmembers()
                # Validate EVERY member before extracting anything: reject
                # absolute paths, drive paths, .. components, links and
                # special files, and anything resolving outside base
                # (including through a pre-existing symlink in the target).
                for member in members:
                    name = member.name.replace("\\", "/")
                    parts = [seg for seg in name.split("/") if seg not in ("", ".")]
                    if (name.startswith("/") or (len(name) > 1 and name[1] == ":")
                            or ".." in parts or member.issym() or member.islnk()
                            or member.isdev() or member.isfifo()):
                        return {"success": False,
                                "error": f"Refusing unsafe archive member: {member.name!r}"}
                    dest = base.joinpath(*parts) if parts else base
                    probe = base
                    for seg in parts:
                        probe = probe / seg
                        if probe.is_symlink():
                            return {"success": False,
                                    "error": f"Refusing restore through symlink: {member.name!r}"}
                    if dest.resolve() != base and base not in dest.resolve().parents:
                        return {"success": False,
                                "error": f"Refusing path outside restore dir: {member.name!r}"}
                try:
                    tar.extractall(base, members=members, filter="data")
                except TypeError:  # very old Python without extraction filters
                    tar.extractall(base, members=members)

            # Mark backup as verified after successful restore
            record.is_verified = True
            record.verification_path = restore_path
            return {
                "success": True,
                "restore_path": restore_path,
                "file_count": record.file_count,
                "archive_sha256": record.archive_sha256,
            }
        except Exception as e:
            return {"success": False, "error": str(e)}

    def list_backups(self) -> list[BackupRecord]:
        records = []
        for backup_dir in self._root.iterdir():
            if not backup_dir.is_dir():
                continue
            record_file = backup_dir / "record.json"
            if record_file.exists():
                try:
                    records.append(BackupRecord(**json.loads(record_file.read_text())))
                except Exception:
                    pass
        return sorted(records, key=lambda r: r.created_at, reverse=True)

    def apply_retention_policy(self, website_id: str, keep_last_n: int = 10) -> list[str]:
        """Remove old backups beyond retention limit. Returns removed backup IDs."""
        if keep_last_n < 0:
            raise ValueError("keep_last_n must be >= 0")
        site_backups = [b for b in self.list_backups() if b.website_id == website_id]
        to_remove = site_backups[keep_last_n:]
        removed = []
        for backup in to_remove:
            archive_dir = Path(backup.archive_path).parent.resolve()
            if archive_dir.exists() and self._root.resolve() in archive_dir.parents:
                shutil.rmtree(archive_dir)
                removed.append(backup.id)
        return removed


# Copyright © 2026 Devin B. Royal. All Rights Reserved.
