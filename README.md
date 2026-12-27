# Website Backup & Recovery Toolkit

Created by Devin B. Royal

Copyright © 2026 Devin B. Royal. All Rights Reserved.

## Proprietary source snapshot

This repository contains proprietary JAVA1KIND™ source code created by Devin B. Royal. Publication of this source does not grant a licence to use, copy, modify, distribute, or create derivative works, except where a separate licence file in this repository expressly grants those rights.

Repository visibility at publication: **public**.

### Included source components

- `.` — source component `portfolio-completion-20261211/09-WEBSITE-BACKUP-RECOVERY` (32 files)

Runtime state, credentials, private keys, environment files, dependency directories, databases, logs, backups, and generated build caches were excluded from this snapshot.

---

## Project README

# Copyright © 2026 Devin B. Royal. All Rights Reserved.
# Website Backup & Recovery Toolkit (J1K-WBR-009)

Local-first Flask app that backs up local website folders (or mounted paths)
to compressed `.tar.gz` archives with SHA-256 manifests, verifies archive
integrity, and restore-tests backups into a fresh folder under the data
directory. Supports full and incremental backups (incremental = files changed
since the latest full backup, with its own manifest) and a keep-last-N
retention policy, both from the Sites page.

Honest scope: archives are compressed but **not encrypted** — store them
somewhere private and keep an off-machine copy. It does not fetch remote
hosting accounts or databases. Symlinks inside a site folder are not followed.
Restore refuses archives containing absolute paths, `..` components, links, or
special files. A backup is marked restore-tested only after a successful
restore.

## Run (no Docker required)
```bash
./install.sh   # creates a venv under ~/.java1kind/wbr (DATA_DIR overridable)
./start.sh     # http://127.0.0.1:5009 (PORT overridable)
```
Then create the administrator account at `/setup`.

## Tests
```bash
python -m pytest tests/ -q
```

# Copyright © 2026 Devin B. Royal. All Rights Reserved.

---

Created by Devin B. Royal

Copyright © 2026 Devin B. Royal. All Rights Reserved.
