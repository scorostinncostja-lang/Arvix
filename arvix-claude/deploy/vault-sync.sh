#!/usr/bin/env bash
# Two-way sync with versioned deletion receipts; never use rsync --delete on personal notes.
set -euo pipefail
CFG="${XDG_CONFIG_HOME:-$HOME/.config}/arvix/config.toml"
APP="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
mapfile -t SETTINGS < <(python3 - "$CFG" "${1:-}" <<'PY'
import sys,tomllib
with open(sys.argv[1],'rb') as f: cfg=tomllib.load(f)
print(sys.argv[2] or (cfg.get('remote') or {}).get('host',''))
print(cfg.get('vault',''))
PY
)
HOST="${SETTINGS[0]:-}"; VAULT="${SETTINGS[1]:-}"
[[ -n "$HOST" && -d "$VAULT" ]] || { echo 'Нужны remote.host и существующее хранилище'; exit 2; }
# Serialize timers/manual runs; do not interleave two sets of receipts.
exec 9>"${XDG_RUNTIME_DIR:-/tmp}/arvix-vault-sync-$(id -u).lock"
flock -n 9 || exit 0
SSH=(ssh -o BatchMode=yes -o ConnectTimeout=15 "$HOST")
"${SSH[@]}" 'mkdir -p ~/vault/.arvix-deletions'
mkdir -p "$VAULT/.arvix-deletions"
OPTS=(-au --timeout=60 -e 'ssh -o BatchMode=yes -o ConnectTimeout=15')
REMOTE_PY='PYTHONPATH="$HOME/.local/share/arvix/app" python3 -m arvix.note_trash "$HOME/vault"'
# Moves and deletions made in Obsidian itself leave no receipt; without this step rsync
# brings the old path back and every move ends with a duplicate.
PYTHONPATH="$APP" python3 -m arvix.note_trash "$VAULT" detect
"${SSH[@]}" "$REMOTE_PY detect"
rsync "${OPTS[@]}" --exclude applied "$HOST:vault/.arvix-deletions/" "$VAULT/.arvix-deletions/"
rsync "${OPTS[@]}" --exclude applied "$VAULT/.arvix-deletions/" "$HOST:vault/.arvix-deletions/"
PYTHONPATH="$APP" python3 -m arvix.note_trash "$VAULT"
"${SSH[@]}" "$REMOTE_PY"
OPTS+=(--exclude '.trash' --exclude '.arvix-deletions' --exclude 'Cache' --exclude '.obsidian/workspace*')
rsync "${OPTS[@]}" "$HOST:vault/" "$VAULT/"
rsync "${OPTS[@]}" "$VAULT/" "$HOST:vault/"
# Both replicas now hold the same notes: that is the base for the next detect.
PYTHONPATH="$APP" python3 -m arvix.note_trash "$VAULT" remember
"${SSH[@]}" "$REMOTE_PY remember"
echo "vault synchronized"
