#!/usr/bin/env bash
# Deploy the API and MCP (api.py) to the Hetzner VPS. Run it on the Mac, from anywhere in the checkout.
#
# Usage: bash deploy/hetzner/deploy.sh [--dry-run] --bundle DIR --catalog FILE <ssh-host>
#   --bundle   the folder that tools/build-bundle.py wrote
#   --catalog  data/data.gov.ro/datasets.jsonl
#   --dry-run  print every step; make no ssh or rsync call (the host name may be fake)
#
# Steps:
#   1. Check the local files.
#   2. Check the free disk on the VPS (3 GB) and find the current release.
#   3. rsync the code, the bundle and the catalog to /opt/datagovro/releases/<date>. Unchanged files are hard links to the current release.
#   4. Build a venv in the release and install requirements-api.txt.
#   5. Smoke: start the release on port 8096, check /v1/health, stop it.
#   6. Switch the symlink /opt/datagovro/current, restart the service, check /v1/health. Switch back when the check fails.
#   7. Keep the new release and the previous one; delete the others.
# Needs on the VPS: python3-venv, rsync, curl, and passwordless `sudo systemctl restart datagovro-api` for the SSH user.
set -euo pipefail

DRY=0; BUNDLE=""; CATALOG=""; HOST=""
while [ $# -gt 0 ]; do
    case "$1" in
        --dry-run) DRY=1 ;;
        --bundle) BUNDLE="${2:?--bundle needs a folder}"; shift ;;
        --catalog) CATALOG="${2:?--catalog needs a file}"; shift ;;
        -*) echo "unknown option: $1" >&2; exit 2 ;;
        *) HOST="$1" ;;
    esac
    shift
done
[ -n "$HOST" ] && [ -n "$BUNDLE" ] && [ -n "$CATALOG" ] || { echo "Usage: deploy.sh [--dry-run] --bundle DIR --catalog FILE <ssh-host>" >&2; exit 2; }

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
BASE=/opt/datagovro
MIN_FREE_GB=3
SERVICE=datagovro-api
HEALTH_URL=http://127.0.0.1:8010/v1/health
SMOKE_PORT=8096
CODE_FILES=(api.py requirements-api.txt)
CODE_DIRS=(explorer)
REL_ID="$(date +%Y%m%d-%H%M%S)"
REL="$BASE/releases/$REL_ID"
SSH=(ssh -o BatchMode=yes "$HOST")

say() { printf '%s\n' "$*"; }
# remote CMD: run a shell string on the VPS; in a dry run, print it.
remote() { if [ "$DRY" = 1 ]; then say "[dry-run] ssh $HOST: $*"; else "${SSH[@]}" "$*"; fi; }

# --- 1. Local checks
for f in bundle.json catalog.duckdb enrich.duckdb; do [ -f "$BUNDLE/$f" ] || { echo "ERROR: $BUNDLE/$f missing (run tools/build-bundle.py)" >&2; exit 1; }; done
[ -d "$BUNDLE/tables" ] && [ -f "$CATALOG" ] || { echo "ERROR: $BUNDLE/tables or $CATALOG missing" >&2; exit 1; }
for f in "${CODE_FILES[@]}"; do [ -f "$ROOT/$f" ] || { echo "ERROR: missing $ROOT/$f" >&2; exit 1; }; done
for d in "${CODE_DIRS[@]}"; do [ -d "$ROOT/$d" ] || { echo "ERROR: missing $ROOT/$d" >&2; exit 1; }; done
say "=== Deploy $REL_ID to $HOST ($([ "$DRY" = 1 ] && echo 'DRY RUN' || echo APPLY)) ==="
say "Bundle: $BUNDLE ($(du -sh "$BUNDLE" | cut -f1)); catalog: $CATALOG"

# --- 2. Remote disk and current release
if [ "$DRY" = 1 ]; then
    say "[dry-run] ssh $HOST: df -BG --output=avail $BASE (need $MIN_FREE_GB GB); readlink -e $BASE/current"
    PREV=""
else
    FREE_GB="$("${SSH[@]}" "df -BG --output=avail $BASE | tail -1 | tr -dc 0-9")"
    say "Free on $BASE: ${FREE_GB:-?} GB (need $MIN_FREE_GB)"
    [ "${FREE_GB:-0}" -ge "$MIN_FREE_GB" ] || { echo "ERROR: less than $MIN_FREE_GB GB free on $BASE" >&2; exit 1; }
    PREV="$("${SSH[@]}" "readlink -e $BASE/current 2>/dev/null || true")"
fi
say "Current release: ${PREV:-none}"

# --- 3. Upload
remote "mkdir -p $REL"
RSYNC=(rsync -rlpt --delete -e "ssh -o BatchMode=yes")
CODE_LINK=(); BUNDLE_LINK=()
if [ -n "$PREV" ]; then CODE_LINK=(--link-dest="$PREV/"); BUNDLE_LINK=(--link-dest="$PREV/bundle/"); fi
say "Uploading code, bundle and catalog..."
if [ "$DRY" = 1 ]; then
    say "[dry-run] rsync code: ${CODE_FILES[*]} ${CODE_DIRS[*]} -> $HOST:$REL/"
    say "[dry-run] rsync bundle: $BUNDLE/ -> $HOST:$REL/bundle/ (hard links to the previous release when unchanged)"
    say "[dry-run] rsync catalog: $CATALOG -> $HOST:$REL/datasets.jsonl"
else
    ( cd "$ROOT" && "${RSYNC[@]}" ${CODE_LINK[@]+"${CODE_LINK[@]}"} --relative --exclude='__pycache__/' --exclude='*.pyc' "${CODE_FILES[@]}" "${CODE_DIRS[@]}" "$HOST:$REL/" )
    "${RSYNC[@]}" ${BUNDLE_LINK[@]+"${BUNDLE_LINK[@]}"} "$BUNDLE/" "$HOST:$REL/bundle/"
    rsync -t -e "ssh -o BatchMode=yes" ${CODE_LINK[@]+"${CODE_LINK[@]}"} "$CATALOG" "$HOST:$REL/datasets.jsonl"
fi

# --- 4. Venv
say "Building the venv in $REL ..."
remote "set -e; cd $REL && python3 -m venv venv && venv/bin/python -m pip install --no-cache-dir -q -r requirements-api.txt && chmod -R a+rX $REL"

# --- 5. Smoke on another port
say "Smoke on port $SMOKE_PORT ..."
SMOKE="set -e; cd $REL; venv/bin/python api.py --parsed bundle --catalog datasets.jsonl --port $SMOKE_PORT > smoke.log 2>&1 & P=\$!; trap 'kill \$P 2>/dev/null' EXIT; ok=0; for i in \$(seq 1 60); do curl -fsS http://127.0.0.1:$SMOKE_PORT/v1/health && ok=1 && break; sleep 1; done; [ \$ok = 1 ]"
if ! remote "$SMOKE"; then echo "ERROR: smoke failed. 'current' is unchanged. See $REL/smoke.log on the VPS." >&2; exit 1; fi

# --- 6. Swap, restart, health check; swap back on failure
swap() { "${SSH[@]}" "ln -sfn $1 $BASE/current.new && mv -Tf $BASE/current.new $BASE/current && sudo systemctl restart $SERVICE"; }
health() { "${SSH[@]}" "for i in \$(seq 1 90); do curl -fsS $HEALTH_URL >/dev/null && exit 0; sleep 1; done; exit 1"; }
if [ "$DRY" = 1 ]; then
    say "[dry-run] ssh $HOST: ln -sfn $REL $BASE/current; sudo systemctl restart $SERVICE; curl $HEALTH_URL (up to 90 s); swap back to the previous release on failure"
else
    swap "$REL"
    if ! health; then
        echo "ERROR: health check failed after the swap." >&2
        if [ -n "$PREV" ]; then
            say "Swapping back to $PREV ..."
            swap "$PREV"
            health && say "Rolled back to $PREV." || echo "ERROR: the previous release is not healthy either." >&2
        fi
        exit 1
    fi
    say "New release healthy: $REL"
fi

# --- 7. Keep two releases
remote "cd $BASE/releases && for d in *; do [ \"$BASE/releases/\$d\" = \"$REL\" ] || [ \"$BASE/releases/\$d\" = \"$PREV\" ] || rm -rf \"\$d\"; done; ls -1 $BASE/releases"
say "=== Done ==="
