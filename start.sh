#!/usr/bin/env bash
# Copyright © 2026 Devin B. Royal. All Rights Reserved.
# Website Backup & Recovery Toolkit — Start Script
set -euo pipefail
PRODUCT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DATA_DIR="${DATA_DIR:-${HOME}/.java1kind/wbr}"
if [ ! -d "$DATA_DIR/venv" ]; then echo "Run ./install.sh first." && exit 1; fi
export FLASK_APP="$PRODUCT_DIR/src/app.py"
export DATABASE_URL="${DATABASE_URL:-sqlite:///$DATA_DIR/data/app.db}"
if [ -z "${SECRET_KEY:-}" ]; then
  if [ ! -s "$DATA_DIR/secret_key" ]; then
    "$DATA_DIR/venv/bin/python3" -c 'import secrets; print(secrets.token_hex(32))' > "$DATA_DIR/secret_key"
    chmod 600 "$DATA_DIR/secret_key"
  fi
  SECRET_KEY="$(cat "$DATA_DIR/secret_key")"
fi
export SECRET_KEY
export DATA_DIR
export BACKUP_STORAGE="${BACKUP_STORAGE:-$(dirname "$DATA_DIR")/wbr-storage}"
mkdir -p "$DATA_DIR/data" "$BACKUP_STORAGE"
export PORT="${PORT:-5009}"
"$DATA_DIR/venv/bin/python" "$PRODUCT_DIR/src/app.py" &
echo $! > "$DATA_DIR/app.pid"
sleep 2
echo "Website Backup & Recovery Toolkit running at http://127.0.0.1:$PORT"
# Copyright © 2026 Devin B. Royal. All Rights Reserved.
