#!/usr/bin/env bash
set -euo pipefail

# Installs the reviewed trusted Staging LAN ephemeral-DB helper outside the candidate checkout.
# Run as root/sudo on the mini-me-staging-lan host.

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SOURCE_HELPER="${SCRIPT_DIR}/staging_ephemeral_db.py"

STAGING_ROOT="${STAGING_ROOT:-/opt/minime-staging}"
BIN_DIR="${STAGING_ROOT}/bin"
CONFIG_DIR="${STAGING_ROOT}/config"
RUN_DIR="${STAGING_ROOT}/run/ephemeral-dbs"
ADMIN_ENV_DIR="${ADMIN_ENV_DIR:-/etc/minime-staging}"
ADMIN_ENV_FILE="${ADMIN_ENV_DIR}/pg-admin.env"
VENV_PYTHON="${STAGING_ROOT}/runtime/venv/bin/python"

if [[ ! -f "$SOURCE_HELPER" ]]; then
  echo "Missing source helper: $SOURCE_HELPER" >&2
  exit 1
fi

install -d -m 0755 "$BIN_DIR" "$CONFIG_DIR" "$RUN_DIR"
install -d -m 0700 "$ADMIN_ENV_DIR"

# Install pinned, non-candidate-writable helper script outside the git checkout.
install -m 0755 "$SOURCE_HELPER" "${BIN_DIR}/staging-ephemeral-db.py"

# Install trusted dispatcher called by staging-ctl.sh (or sudoers rule) so admin credentials
# stay confined to ADMIN_ENV_FILE and are never passed via workflow inputs or candidate env.
cat > "${BIN_DIR}/staging-db-ctl.sh" <<EOF
#!/usr/bin/env bash
set -euo pipefail
exec "${VENV_PYTHON}" "${BIN_DIR}/staging-ephemeral-db.py" "\$1" \\
  --admin-env-file "${ADMIN_ENV_FILE}" \\
  "\${@:2}"
EOF
chmod 0755 "${BIN_DIR}/staging-db-ctl.sh"

# Ensure staging-ctl.sh delegates db-provision / db-cleanup / db-reap-orphans to staging-db-ctl.sh.
STAGING_CTL="${BIN_DIR}/staging-ctl.sh"
if [[ -f "$STAGING_CTL" ]] && ! grep -q "staging-db-ctl.sh" "$STAGING_CTL"; then
  python3 - "$STAGING_CTL" "${BIN_DIR}/staging-db-ctl.sh" "${CONFIG_DIR}/staging.env" <<'PY'
import sys
from pathlib import Path

ctl_path = Path(sys.argv[1])
helper = sys.argv[2]
cand_env = sys.argv[3]
src = ctl_path.read_text(encoding="utf-8")

snippet = f'''
# Trusted ephemeral DB subcommands (#843)
case "${{1:-}}" in
  db-provision)
    shift
    exec "{helper}" provision --candidate-env-file "{cand_env}" --owner-role minime_staging_app "$@"
    ;;
  db-cleanup)
    shift
    exec "{helper}" cleanup "$@"
    ;;
  db-reap-orphans)
    shift
    exec "{helper}" reap-orphans "$@"
    ;;
esac
'''

lines = src.splitlines(keepends=True)
insert_at = 1 if lines and lines[0].startswith("#!") else 0
while insert_at < len(lines) and (lines[insert_at].startswith("set ") or not lines[insert_at].strip()):
    insert_at += 1
lines.insert(insert_at, snippet)
ctl_path.write_text("".join(lines), encoding="utf-8")
PY
  chmod 0755 "$STAGING_CTL"
fi

if [[ ! -f "$ADMIN_ENV_FILE" ]]; then
  cat > "$ADMIN_ENV_FILE" <<'EOF'
# Trusted PostgreSQL admin DSN for Staging LAN ephemeral DB creation/drop ONLY.
# Set permissions 0600 and replace <ADMIN_PASSWORD>.
STAGING_PG_ADMIN_URL=postgresql+psycopg://postgres:<ADMIN_PASSWORD>@127.0.0.1:5432/postgres
EOF
  chmod 0600 "$ADMIN_ENV_FILE"
fi

echo "Installed trusted Staging DB helper at ${BIN_DIR}/staging-ephemeral-db.py and ${BIN_DIR}/staging-db-ctl.sh"
