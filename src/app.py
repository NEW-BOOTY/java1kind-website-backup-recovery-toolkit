# Copyright © 2026 Devin B. Royal. All Rights Reserved.
"""
JAVA1KIND™ Website Backup & Recovery Toolkit
Product ID: J1K-WBR-009
Flask Web Application — Fully Functional Backup Engine Integration
"""

import os
import secrets
import sys
import uuid
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from flask import (Flask, Blueprint, render_template, request,
                   redirect, url_for, flash, jsonify)
from flask_login import (LoginManager, UserMixin, login_required,
                         login_user, logout_user, current_user)
from flask_sqlalchemy import SQLAlchemy
from flask_wtf.csrf import CSRFProtect, generate_csrf
from werkzeug.security import generate_password_hash, check_password_hash

# Engine imports — real backup engine, no fake success paths
from core.backup_recovery import WebsiteBackupEngine, WebsiteEntry, BackupRecord as EngineBackupRecord


# ─── App & extensions ─────────────────────────────────────────────────────────

DATA_DIR = os.environ.get("DATA_DIR", str(Path.home() / ".java1kind" / "wbr"))
STORAGE_ROOT = os.environ.get("BACKUP_STORAGE", str(Path(DATA_DIR).parent / "wbr-storage"))

Path(DATA_DIR).mkdir(parents=True, exist_ok=True)
Path(STORAGE_ROOT).mkdir(parents=True, exist_ok=True)

app = Flask(__name__, template_folder="templates")
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY", secrets.token_hex(32))
app.config["SQLALCHEMY_DATABASE_URI"] = os.environ.get(
    "DATABASE_URL", f"sqlite:///{DATA_DIR}/app.db"
)
app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False
app.config["WTF_CSRF_TIME_LIMIT"] = None

db = SQLAlchemy(app)
csrf = CSRFProtect(app)
login_manager = LoginManager(app)
login_manager.login_view = "auth.login"

# Single shared engine instance
_engine = WebsiteBackupEngine(STORAGE_ROOT)


# ─── Models ───────────────────────────────────────────────────────────────────

class User(UserMixin, db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(200), nullable=False)
    email = db.Column(db.String(200), unique=True, nullable=False)
    password_hash = db.Column(db.String(500), nullable=False)
    is_admin = db.Column(db.Boolean, default=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    def set_password(self, password):
        self.password_hash = generate_password_hash(password)

    def check_password(self, password):
        return check_password_hash(self.password_hash, password)


class Site(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(200), nullable=False)
    url = db.Column(db.String(500), default="")
    local_path = db.Column(db.String(500), default="")
    status = db.Column(db.String(50), default="active")
    backup_count = db.Column(db.Integer, default=0)
    last_backup_at = db.Column(db.DateTime, nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)


class Backup(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    site_id = db.Column(db.Integer, db.ForeignKey("site.id"), nullable=False)
    engine_backup_id = db.Column(db.String(200), default="")
    backup_path = db.Column(db.String(500), default="")
    size_bytes = db.Column(db.Integer, default=0)
    file_count = db.Column(db.Integer, default=0)
    encrypted = db.Column(db.Boolean, default=False)
    compressed = db.Column(db.Boolean, default=True)
    checksum = db.Column(db.String(64), default="")
    integrity_ok = db.Column(db.Boolean, default=True)
    is_verified = db.Column(db.Boolean, default=False)  # restore-tested
    backup_type = db.Column(db.String(50), default="full")
    status = db.Column(db.String(50), default="complete")
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    site = db.relationship("Site", backref="backups")


@login_manager.user_loader
def load_user(user_id):
    return User.query.get(int(user_id))


def _format_bytes(n):
    """Return human-readable size string."""
    if n >= 1_048_576:
        return f"{n / 1_048_576:.1f} MB"
    if n >= 1024:
        return f"{n / 1024:.1f} KB"
    return f"{n} B"


def _safe_next(target):
    """Only allow local redirect targets (no open redirect)."""
    if target and target.startswith("/") and not target.startswith("//") and "\\" not in target:
        return target
    return url_for("main.dashboard")


# ─── Auth blueprint ───────────────────────────────────────────────────────────

auth = Blueprint("auth", __name__)


@auth.route("/setup", methods=["GET", "POST"])
def setup():
    if User.query.first():
        return redirect(url_for("auth.login"))
    if request.method == "POST":
        name = request.form.get("name", "").strip()
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        if not name or "@" not in email or len(password) < 8:
            flash("Name, a valid email, and a password of at least 8 characters are required.", "error")
            return render_template("setup.html")
        if request.form.get("confirm_password", password) != password:
            flash("Passwords do not match.", "error")
            return render_template("setup.html")
        u = User(name=name, email=email)
        u.set_password(password)
        db.session.add(u)
        db.session.commit()
        login_user(u)
        flash("Account created. Welcome!", "success")
        return redirect(url_for("main.dashboard"))
    return render_template("setup.html")


@auth.route("/login", methods=["GET", "POST"])
def login():
    if current_user.is_authenticated:
        return redirect(url_for("main.dashboard"))
    if not User.query.first():
        return redirect(url_for("auth.setup"))
    if request.method == "POST":
        u = User.query.filter_by(email=request.form.get("email", "").strip().lower()).first()
        if u and u.check_password(request.form.get("password", "")):
            login_user(u)
            return redirect(_safe_next(request.args.get("next")))
        flash("Invalid email or password.", "error")
    return render_template("login.html")


@auth.route("/logout")
@login_required
def logout():
    logout_user()
    return redirect(url_for("auth.login"))


# ─── Main blueprint ───────────────────────────────────────────────────────────

main = Blueprint("main", __name__)


@main.route("/")
@login_required
def dashboard():
    site_count = Site.query.count()
    backup_count = Backup.query.count()
    last_backup = Backup.query.order_by(Backup.created_at.desc()).first()
    last_backup_at = last_backup.created_at.strftime("%Y-%m-%d %H:%M") if last_backup else "Never"

    # Total storage used: sum of all backup sizes
    total_bytes = db.session.query(db.func.sum(Backup.size_bytes)).scalar() or 0
    storage_used = _format_bytes(total_bytes)

    return render_template(
        "dashboard.html",
        site_count=site_count,
        backup_count=backup_count,
        last_backup_at=last_backup_at,
        storage_used=storage_used,
    )


@main.route("/sites", methods=["GET", "POST"])
@login_required
def sites():
    if request.method == "POST":
        name = request.form.get("name", "").strip()
        url = request.form.get("url", "").strip()
        local_path = request.form.get("local_path", "").strip()
        if not name:
            flash("Site name is required.", "error")
            return redirect(url_for("main.sites"))
        s = Site(name=name, url=url, local_path=local_path)
        db.session.add(s)
        db.session.commit()
        flash(f"Site '{name}' added.", "success")
        return redirect(url_for("main.sites"))
    items = Site.query.order_by(Site.created_at.desc()).all()
    return render_template("sites.html", sites=items)


@main.route("/sites/<int:site_id>/backup", methods=["POST"])
@login_required
def run_backup(site_id):
    site = Site.query.get_or_404(site_id)

    if not site.local_path:
        return jsonify({"ok": False, "error": "Site has no local_path configured."}), 400

    if not os.path.isdir(site.local_path):
        return jsonify({
            "ok": False,
            "error": f"local_path does not exist or is not a directory: {site.local_path}"
        }), 400

    # Build WebsiteEntry with the exact field names the engine expects
    entry = WebsiteEntry(
        id=str(site.id),
        name=site.name,
        path=site.local_path,
        url=site.url or "",
    )

    backup_type = (request.args.get("type") or request.form.get("type") or "full").lower()
    try:
        if backup_type == "incremental":
            base = (Backup.query.filter_by(site_id=site.id, backup_type="full")
                    .order_by(Backup.created_at.desc()).first())
            if not base:
                return jsonify({"ok": False, "error": "Run a full backup before an incremental one."}), 400
            base_record = EngineBackupRecord(
                id=base.engine_backup_id, website_id=str(site.id), website_name=site.name,
                backup_type="full", created_at=int(base.created_at.timestamp()),
                archive_path=base.backup_path, archive_sha256=base.checksum,
                file_count=base.file_count, total_bytes=base.size_bytes)
            record = _engine.create_incremental_backup(entry, base_record)
        elif backup_type == "full":
            record = _engine.create_full_backup(entry)
        else:
            return jsonify({"ok": False, "error": "type must be full or incremental"}), 400
    except Exception as exc:
        return jsonify({"ok": False, "error": str(exc)}), 500

    # Verify the archive file actually exists on disk before claiming success
    if not os.path.exists(record.archive_path):
        return jsonify({
            "ok": False,
            "error": f"Engine returned success but archive not found on disk: {record.archive_path}"
        }), 500

    # Persist to DB only after a confirmed successful engine run
    b = Backup(
        site_id=site.id,
        engine_backup_id=record.id,
        backup_path=record.archive_path,
        size_bytes=record.archive_bytes or os.path.getsize(record.archive_path),
        backup_type=record.backup_type,
        file_count=record.file_count,
        encrypted=record.encrypted,
        compressed=record.compressed,
        checksum=record.archive_sha256,
        integrity_ok=True,
        status="complete",
    )
    db.session.add(b)

    site.backup_count = (site.backup_count or 0) + 1
    site.last_backup_at = datetime.utcnow()
    db.session.commit()

    return jsonify({
        "ok": True,
        "backup_id": b.id,
        "size_bytes": record.archive_bytes or os.path.getsize(record.archive_path),
        "total_bytes": record.total_bytes,
        "backup_type": record.backup_type,
        "file_count": record.file_count,
        "encrypted": record.encrypted,
        "archive_path": record.archive_path,
        "checksum": record.archive_sha256,
    })


@main.route("/sites/<int:site_id>/retention", methods=["POST"])
@login_required
def apply_retention(site_id):
    site = Site.query.get_or_404(site_id)
    try:
        keep = int(request.form.get("keep_last_n", 10))
        if keep < 0:
            raise ValueError
    except (TypeError, ValueError):
        return jsonify({"ok": False, "error": "keep_last_n must be an integer >= 0"}), 400
    removed = _engine.apply_retention_policy(str(site.id), keep_last_n=keep)
    if removed:
        Backup.query.filter(Backup.engine_backup_id.in_(removed)).delete(synchronize_session=False)
        site.backup_count = Backup.query.filter_by(site_id=site.id).count()
        db.session.commit()
    return jsonify({"ok": True, "removed": removed, "kept": keep})


@main.route("/backups/<int:backup_id>/verify", methods=["POST"])
@login_required
def verify_backup(backup_id):
    b = Backup.query.get_or_404(backup_id)

    # Reconstruct enough of a BackupRecord for the engine's verify call
    engine_record = EngineBackupRecord(
        id=b.engine_backup_id or str(b.id),
        website_id=str(b.site_id),
        website_name=b.site.name if b.site else "",
        backup_type="full",
        created_at=int(b.created_at.timestamp()),
        archive_path=b.backup_path,
        archive_sha256=b.checksum,
        file_count=b.file_count,
        total_bytes=b.size_bytes,
        compressed=b.compressed,
        encrypted=b.encrypted,
    )

    try:
        result = _engine.verify_backup_integrity(engine_record)
    except Exception as exc:
        return jsonify({"ok": False, "error": str(exc)}), 500

    # Update DB integrity flag
    b.integrity_ok = result.get("valid", False)
    db.session.commit()

    return jsonify({
        "ok": True,
        "valid": result.get("valid"),
        "detail": result,
        "backup_id": backup_id,
    })


@main.route("/backups/<int:backup_id>/restore", methods=["POST"])
@login_required
def restore_backup(backup_id):
    b = Backup.query.get_or_404(backup_id)

    restore_path = str(Path(DATA_DIR) / "restores" / f"{backup_id}-{datetime.utcnow():%Y%m%d%H%M%S}-{uuid.uuid4().hex[:8]}")

    engine_record = EngineBackupRecord(
        id=b.engine_backup_id or str(b.id),
        website_id=str(b.site_id),
        website_name=b.site.name if b.site else "",
        backup_type="full",
        created_at=int(b.created_at.timestamp()),
        archive_path=b.backup_path,
        archive_sha256=b.checksum,
        file_count=b.file_count,
        total_bytes=b.size_bytes,
        compressed=b.compressed,
        encrypted=b.encrypted,
    )

    try:
        result = _engine.restore_backup(engine_record, restore_path)
    except Exception as exc:
        return jsonify({"ok": False, "error": str(exc)}), 500

    if not result.get("success"):
        return jsonify({"ok": False, "error": result.get("error", "Restore failed.")}), 500
    b.is_verified = True
    db.session.commit()

    return jsonify({
        "ok": True,
        "restore_path": restore_path,
        "file_count": result.get("file_count", b.file_count),
        "backup_id": backup_id,
    })


@main.route("/backups")
@login_required
def backups():
    items = (
        Backup.query
        .order_by(Backup.created_at.desc())
        .all()
    )
    # Attach formatted size to each item for the template
    for item in items:
        item.size_human = _format_bytes(item.size_bytes)
    return render_template("backups.html", backups=items)


@main.route("/api/stats")
@login_required
def api_stats():
    site_count = Site.query.count()
    backup_count = Backup.query.count()
    total_bytes = db.session.query(db.func.sum(Backup.size_bytes)).scalar() or 0
    last_backup = Backup.query.order_by(Backup.created_at.desc()).first()
    integrity_failures = Backup.query.filter_by(integrity_ok=False).count()

    return jsonify({
        "status": "ok",
        "sites": site_count,
        "backups": backup_count,
        "total_storage_bytes": total_bytes,
        "storage_human": _format_bytes(total_bytes),
        "integrity_failures": integrity_failures,
        "last_backup_at": last_backup.created_at.isoformat() if last_backup else None,
    })


# ─── App init ─────────────────────────────────────────────────────────────────

app.register_blueprint(auth)
app.register_blueprint(main)


@app.after_request
def set_csrf_cookie(response):
    # Expose the CSRF token as a cookie so the JS controls can send it
    try:
        response.set_cookie("csrf_token", generate_csrf(), httponly=False, samesite="Lax")
    except Exception:
        pass
    return response

@app.before_request
def first_run_check():
    allowed = ["auth.setup", "auth.login", "static"]
    if request.endpoint and not any(request.endpoint.startswith(e) for e in allowed):
        if not User.query.first():
            return redirect(url_for("auth.setup"))


with app.app_context():
    db.create_all()
    # Lightweight migration for databases created before these columns.
    from sqlalchemy import inspect as _inspect, text as _text
    _cols = {c["name"] for c in _inspect(db.engine).get_columns("backup")}
    for _col, _ddl in (("is_verified", "BOOLEAN DEFAULT 0"),
                       ("backup_type", "VARCHAR(50) DEFAULT 'full'")):
        if _col not in _cols:
            with db.engine.begin() as _conn:
                _conn.execute(_text(f"ALTER TABLE backup ADD COLUMN {_col} {_ddl}"))

if __name__ == "__main__":
    port = int(os.environ.get("PORT", os.environ.get("FLASK_PORT", 5009)))
    host = os.environ.get("HOST", "127.0.0.1")
    print("JAVA1KIND™ Website Backup & Recovery Toolkit — J1K-WBR-009")
    print("Copyright © 2026 Devin B. Royal. All Rights Reserved.")
    print(f"Running at http://{host}:{port}")
    app.run(host=host, port=port, debug=os.environ.get("DEBUG", "").lower() == "true")

# Copyright © 2026 Devin B. Royal. All Rights Reserved.
