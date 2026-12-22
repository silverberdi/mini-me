#!/usr/bin/env bash
set -euo pipefail

COMPONENT=""
ARCHIVE=""
DEPLOY_PATH=""
TAG=""
COMMIT_SHA=""
ORIGIN_URL=""
RESTART_CMD=""
MIGRATE_CMD=""
SKIP_SYSTEMD="false"
HEALTH_RETRIES="15"
HEALTH_SLEEP="1"

while [[ $# -gt 0 ]]; do
  case "$1" in
    --component) COMPONENT="$2"; shift 2 ;;
    --archive) ARCHIVE="$2"; shift 2 ;;
    --deploy-path) DEPLOY_PATH="$2"; shift 2 ;;
    --tag) TAG="$2"; shift 2 ;;
    --commit-sha) COMMIT_SHA="$2"; shift 2 ;;
    --origin-url) ORIGIN_URL="$2"; shift 2 ;;
    --restart-cmd) RESTART_CMD="$2"; shift 2 ;;
    --migrate-cmd) MIGRATE_CMD="$2"; shift 2 ;;
    --skip-systemd) SKIP_SYSTEMD="true"; shift ;;
    --health-retries) HEALTH_RETRIES="$2"; shift 2 ;;
    --health-sleep) HEALTH_SLEEP="$2"; shift 2 ;;
    *) echo "Unknown option: $1" >&2; exit 2 ;;
  esac
done

: "${COMPONENT:?missing --component (api|pwa)}"
: "${ARCHIVE:?missing --archive}"
: "${DEPLOY_PATH:?missing --deploy-path}"
: "${TAG:?missing --tag}"
: "${COMMIT_SHA:?missing --commit-sha}"
: "${ORIGIN_URL:?missing --origin-url}"

if [[ "$COMPONENT" != "api" && "$COMPONENT" != "pwa" ]]; then
  echo "Invalid component: $COMPONENT" >&2
  exit 2
fi
test -s "$ARCHIVE"

RELEASES_DIR="$DEPLOY_PATH/releases/$COMPONENT"
RELEASE_DIR="$RELEASES_DIR/$TAG"
CURRENT_LINK="$DEPLOY_PATH/current-$COMPONENT"
PREV_TARGET=""
if [[ -L "$CURRENT_LINK" ]]; then
  PREV_TARGET="$(readlink "$CURRENT_LINK")"
fi

mkdir -p "$RELEASE_DIR"
tar --no-same-owner --no-same-permissions -xzf "$ARCHIVE" -C "$RELEASE_DIR"

if [[ "$COMPONENT" == "pwa" ]]; then
  # Retain hashed JS/CSS chunks from up to 3 previous PWA releases so open PWA(n-1) clients do not hit 404.
  while IFS= read -r old_rel; do
    [[ -n "$old_rel" ]] || continue
    [[ "$old_rel" == "$RELEASE_DIR" ]] && continue
    for ext in js css; do
      for f in "$old_rel"/*."$ext"; do
        [[ -e "$f" ]] || continue
        base="$(basename "$f")"
        case "$base" in
          ngsw-worker.js|safety-worker.js|worker-basic.min.js) continue ;;
        esac
        if [[ ! -e "$RELEASE_DIR/$base" ]]; then
          cp -p "$f" "$RELEASE_DIR/$base"
        fi
      done
    done
  done < <(ls -1dt "$RELEASES_DIR"/* 2>/dev/null | head -n 4)
fi

if [[ "$COMPONENT" == "api" && -n "$MIGRATE_CMD" ]]; then
  (cd "$RELEASE_DIR" && eval "$MIGRATE_CMD")
fi

ln -sfn "$RELEASE_DIR" "$CURRENT_LINK"

restart_api_services() {
  if [[ -n "$RESTART_CMD" ]]; then
    eval "$RESTART_CMD"
  elif [[ "$SKIP_SYSTEMD" != "true" ]]; then
    sudo systemctl restart minime-api
    sudo systemctl restart minime-scheduler
  fi
}

if [[ "$COMPONENT" == "api" ]]; then
  restart_api_services
fi

verify_api() {
  python3 - "$ORIGIN_URL" "$COMMIT_SHA" "$HEALTH_RETRIES" "$HEALTH_SLEEP" <<'PY'
import json
import sys
import time
import urllib.request

origin, expected_sha, retries, sleep_s = sys.argv[1], sys.argv[2], int(sys.argv[3]), float(sys.argv[4])
last_err = None
for _ in range(retries):
    try:
        with urllib.request.urlopen(f"{origin.rstrip('/')}/health", timeout=5) as resp:
            if resp.status != 200:
                raise RuntimeError(f"unexpected /health status {resp.status}")
            payload = json.loads(resp.read().decode("utf-8"))
        if payload.get("status") != "healthy":
            raise RuntimeError(f"unhealthy payload: {payload}")
        if payload.get("commit_sha") != expected_sha:
            raise RuntimeError(f"API commit_sha mismatch: {payload.get('commit_sha')} != {expected_sha}")
        sys.exit(0)
    except Exception as exc:
        last_err = exc
        time.sleep(sleep_s)
print(f"API verification failed: {last_err}", file=sys.stderr)
sys.exit(1)
PY
}

verify_pwa() {
  python3 - "$ORIGIN_URL" "$COMMIT_SHA" "$HEALTH_RETRIES" "$HEALTH_SLEEP" <<'PY'
import json
import sys
import time
import urllib.request

origin, expected_sha, retries, sleep_s = sys.argv[1], sys.argv[2], int(sys.argv[3]), float(sys.argv[4])
base = origin.rstrip("/")
last_err = None
for _ in range(retries):
    try:
        with urllib.request.urlopen(f"{base}/version.json", timeout=5) as resp:
            if resp.status != 200:
                raise RuntimeError(f"/version.json status {resp.status}")
            ver = json.loads(resp.read().decode("utf-8"))
        if ver.get("commit_sha") != expected_sha:
            raise RuntimeError(f"PWA commit_sha mismatch: {ver.get('commit_sha')} != {expected_sha}")
        with urllib.request.urlopen(f"{base}/ngsw.json", timeout=5) as resp:
            if resp.status != 200:
                raise RuntimeError(f"/ngsw.json status {resp.status}")
            ngsw = json.loads(resp.read().decode("utf-8"))
        for asset_path in (ngsw.get("hashTable") or {}).keys():
            url = f"{base}{asset_path if asset_path.startswith('/') else '/' + asset_path}"
            with urllib.request.urlopen(url, timeout=5) as asset_resp:
                if asset_resp.status != 200:
                    raise RuntimeError(f"Manifest asset {asset_path} returned {asset_resp.status}")
        sys.exit(0)
    except Exception as exc:
        last_err = exc
        time.sleep(sleep_s)
print(f"PWA verification failed: {last_err}", file=sys.stderr)
sys.exit(1)
PY
}

VERIFIED="false"
if [[ "$COMPONENT" == "api" ]]; then
  if verify_api; then VERIFIED="true"; fi
else
  if verify_pwa; then VERIFIED="true"; fi
fi

if [[ "$VERIFIED" != "true" ]]; then
  if [[ -n "$PREV_TARGET" ]]; then
    ln -sfn "$PREV_TARGET" "$CURRENT_LINK"
    if [[ "$COMPONENT" == "api" ]]; then
      restart_api_services
    fi
    echo "Rolled back $COMPONENT to $PREV_TARGET" >&2
  else
    echo "Verification failed for $COMPONENT and no previous release exists to roll back." >&2
  fi
  exit 1
fi

printf '%s\n' "$COMMIT_SHA" > "$DEPLOY_PATH/.deployed-$COMPONENT-sha"
echo "Activated $COMPONENT $TAG ($COMMIT_SHA)"
