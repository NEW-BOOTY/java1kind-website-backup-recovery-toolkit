#!/usr/bin/env bash
# Copyright © Devin B. Royal. All Rights Reserved.
DATA_DIR="${HOME}/.java1kind/wbr"
read -r -p "Remove all Website Backup & Recovery Toolkit data and virtual environment? [y/N] " confirm
if [[ "$confirm" =~ ^[Yy]$ ]]; then
  ./stop.sh 2>/dev/null || true
  rm -rf "$DATA_DIR"
  echo "Website Backup & Recovery Toolkit uninstalled."
fi
# Copyright © Devin B. Royal. All Rights Reserved.
