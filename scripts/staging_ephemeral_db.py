#!/usr/bin/env python3
"""Trusted host component to provision, verify, and clean up per-run Staging LAN databases.

Security invariants:
- Must run inside the trusted host boundary (reading admin DSN only from a root/trusted env file).
- Candidate code and `minime_staging_app` never receive admin credentials or CREATEDB.
- Manifests, logs, CLI arguments, and artifacts never store database URLs or credentials.
- Shared `/opt/minime-staging/config/staging.env` is never rewritten; per-run overrides go to a
  dedicated 0600 env file.
- Databases are never dropped by prefix or wildcard; uncertain run state aborts cleanup.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import psycopg
from psycopg import sql

DB_NAME_RE = re.compile(r"^[a-z][a-z0-9_]{2,62}$")
RESERVED_DBS = frozenset({"postgres", "template0", "template1", "minime", "minime_test", "minime_staging"})


def build_ephemeral_db_name(run_id: str, attempt: str | int) -> str:
    """Build a deterministic, PostgreSQL-safe database name for one workflow run attempt."""
    clean_run = re.sub(r"[^a-z0-9]", "", str(run_id).lower())
    clean_attempt = re.sub(r"[^a-z0-9]", "", str(attempt).lower()) or "1"
    if not clean_run:
        raise ValueError("run_id must contain alphanumeric characters")
    name = f"minime_staging_r{clean_run}_a{clean_attempt}"[:63]
    if not DB_NAME_RE.match(name) or name in RESERVED_DBS:
        raise ValueError(f"Invalid ephemeral db name: {name}")
    return name


def _psycopg_dsn(raw_url: str) -> str:
    return raw_url.replace("postgresql+psycopg://", "postgresql://", 1)


def _replace_db_in_url(raw_url: str, db_name: str) -> str:
    parsed = urlparse(raw_url)
    return parsed._replace(path=f"/{db_name}").geturl()


def read_env_key(env_file: Path, key: str) -> str:
    """Read a key from an env file without executing it."""
    for line in env_file.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if stripped.startswith("export "):
            stripped = stripped[len("export ") :].strip()
        if stripped.startswith(f"{key}="):
            val = stripped.split("=", 1)[1].strip().strip('"').strip("'")
            if val:
                return val
    raise ValueError(f"{key} not found in {env_file}")


def verify_candidate_db_least_privilege(
    candidate_url: str,
    *,
    expected_db: str,
    expected_user: str = "minime_staging_app",
    forbidden_dbs: tuple[str, ...] = ("minime", "minime_test", "minime_staging"),
) -> None:
    """Verify exact DB identity, no CREATEDB privilege, and denial to other databases."""
    dsn = _psycopg_dsn(candidate_url)
    with psycopg.connect(dsn, connect_timeout=5) as conn:
        row = conn.execute(
            "SELECT current_database(), current_user, r.rolcreatedb, r.rolsuper "
            "FROM pg_roles r WHERE r.rolname = current_user;"
        ).fetchone()
    if row is None or row[0] != expected_db or row[1] != expected_user:
        raise RuntimeError(f"Unexpected DB identity: {row} != ({expected_db}, {expected_user})")
    if row[2] or row[3]:
        raise RuntimeError(f"Staging role '{expected_user}' must not have CREATEDB or SUPERUSER.")

    for forbidden in forbidden_dbs:
        forbidden_dsn = _psycopg_dsn(_replace_db_in_url(candidate_url, forbidden))
        try:
            with psycopg.connect(forbidden_dsn, connect_timeout=3):
                raise RuntimeError(f"Staging role unexpectedly connected to forbidden DB '{forbidden}'!")
        except psycopg.Error:
            pass


def provision_ephemeral_db(
    *,
    admin_url: str,
    candidate_base_url: str,
    run_id: str,
    attempt: str | int,
    commit_sha: str,
    manifest_dir: Path,
    owner_role: str = "minime_staging_app",
    run_env_file: Path | None = None,
    forbidden_dbs: tuple[str, ...] = ("minime", "minime_test", "minime_staging"),
) -> dict[str, Any]:
    """Create an exclusive per-run DB, write a credential-free manifest, and write a 0600 run env file."""
    db_name = build_ephemeral_db_name(run_id, attempt)
    manifest_dir.mkdir(parents=True, exist_ok=True)
    manifest_path = manifest_dir / f"{db_name}.json"

    admin_dsn = _psycopg_dsn(admin_url)
    with psycopg.connect(admin_dsn, autocommit=True, connect_timeout=5) as conn:
        exists = conn.execute("SELECT 1 FROM pg_database WHERE datname = %s", (db_name,)).fetchone()
        if exists is None:
            conn.execute(
                sql.SQL("CREATE DATABASE {} OWNER {}").format(
                    sql.Identifier(db_name),
                    sql.Identifier(owner_role),
                )
            )
        conn.execute(sql.SQL("REVOKE ALL ON DATABASE {} FROM PUBLIC").format(sql.Identifier(db_name)))
        conn.execute(
            sql.SQL("GRANT ALL ON DATABASE {} TO {}").format(
                sql.Identifier(db_name),
                sql.Identifier(owner_role),
            )
        )

    # Credential-free manifest: never stores URLs, passwords, or tokens.
    manifest = {
        "db_name": db_name,
        "owner_role": owner_role,
        "github_run_id": str(run_id),
        "github_run_attempt": str(attempt),
        "commit_sha": commit_sha,
        "created_at": datetime.now(UTC).isoformat(),
        "status": "active",
    }
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")

    candidate_url = _replace_db_in_url(candidate_base_url, db_name)
    verify_candidate_db_least_privilege(
        candidate_url,
        expected_db=db_name,
        expected_user=owner_role,
        forbidden_dbs=forbidden_dbs,
    )

    if run_env_file is not None:
        run_env_file.parent.mkdir(parents=True, exist_ok=True)
        run_env_file.write_text(f"MINIME_DATABASE_URL={candidate_url}\n", encoding="utf-8")
        os.chmod(run_env_file, 0o600)

    return manifest


def _drop_exact_database(admin_url: str, db_name: str) -> None:
    if db_name in RESERVED_DBS or not DB_NAME_RE.match(db_name):
        raise ValueError(f"Refusing to drop reserved or invalid database name: {db_name}")
    admin_dsn = _psycopg_dsn(admin_url)
    with psycopg.connect(admin_dsn, autocommit=True, connect_timeout=5) as conn:
        conn.execute(
            """
            SELECT pg_terminate_backend(pid)
            FROM pg_stat_activity
            WHERE datname = %s AND pid <> pg_backend_pid()
            """,
            (db_name,),
        )
        conn.execute(sql.SQL("DROP DATABASE IF EXISTS {}").format(sql.Identifier(db_name)))


def cleanup_ephemeral_db(
    *,
    admin_url: str,
    db_name: str,
    run_id: str,
    attempt: str | int,
    manifest_dir: Path,
    run_env_file: Path | None = None,
) -> bool:
    """Drop db_name only if its credential-free ownership manifest matches run_id and attempt."""
    manifest_path = manifest_dir / f"{db_name}.json"
    if not manifest_path.is_file():
        return False
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if (
        manifest.get("db_name") != db_name
        or str(manifest.get("github_run_id")) != str(run_id)
        or str(manifest.get("github_run_attempt")) != str(attempt)
    ):
        raise RuntimeError(f"Ownership mismatch in manifest for {db_name}; refusing to drop.")

    _drop_exact_database(admin_url, db_name)
    manifest_path.unlink(missing_ok=True)
    if run_env_file is not None:
        run_env_file.unlink(missing_ok=True)
    return True


def _default_github_run_status(repo: str, run_id: str) -> str:
    proc = subprocess.run(
        ["gh", "api", f"repos/{repo}/actions/runs/{run_id}", "--jq", ".status"],
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        return "unknown"
    return proc.stdout.strip().lower() or "unknown"


def reap_orphaned_ephemeral_dbs(
    *,
    admin_url: str,
    manifest_dir: Path,
    repo: str | None = None,
    get_run_status: Callable[[str], str] | None = None,
) -> list[str]:
    """Drop only documented ephemeral DBs whose owning run is proven 'completed'. Never drops uncertain runs."""
    if not manifest_dir.is_dir():
        return []

    status_fn = get_run_status
    if status_fn is None:
        if not repo:
            return []

        def status_fn(rid: str) -> str:
            return _default_github_run_status(repo, rid)

    reaped: list[str] = []
    for manifest_path in sorted(manifest_dir.glob("*.json")):
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        db_name = str(manifest.get("db_name") or "")
        run_id = str(manifest.get("github_run_id") or "")
        if not db_name or not run_id or manifest_path.stem != db_name:
            continue
        if status_fn(run_id) != "completed":
            continue
        _drop_exact_database(admin_url, db_name)
        manifest_path.unlink(missing_ok=True)
        run_env_file = manifest_dir / f"{db_name}.env"
        run_env_file.unlink(missing_ok=True)
        reaped.append(db_name)
    return reaped


def main() -> int:
    parser = argparse.ArgumentParser(description="Trusted host helper for Staging LAN ephemeral DBs.")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_prov = sub.add_parser("provision")
    p_prov.add_argument("--admin-env-file", type=Path, required=True)
    p_prov.add_argument("--candidate-env-file", type=Path, required=True)
    p_prov.add_argument("--run-id", required=True)
    p_prov.add_argument("--attempt", required=True)
    p_prov.add_argument("--commit-sha", required=True)
    p_prov.add_argument("--manifest-dir", type=Path, required=True)
    p_prov.add_argument("--owner-role", default="minime_staging_app")

    p_clean = sub.add_parser("cleanup")
    p_clean.add_argument("--admin-env-file", type=Path, required=True)
    p_clean.add_argument("--db-name", required=True)
    p_clean.add_argument("--run-id", required=True)
    p_clean.add_argument("--attempt", required=True)
    p_clean.add_argument("--manifest-dir", type=Path, required=True)

    p_reap = sub.add_parser("reap-orphans")
    p_reap.add_argument("--admin-env-file", type=Path, required=True)
    p_reap.add_argument("--manifest-dir", type=Path, required=True)
    p_reap.add_argument("--repo", default=os.environ.get("GITHUB_REPOSITORY", ""))

    args = parser.parse_args()
    admin_url = read_env_key(args.admin_env_file, "STAGING_PG_ADMIN_URL")

    if args.cmd == "provision":
        candidate_base_url = read_env_key(args.candidate_env_file, "MINIME_DATABASE_URL")
        db_name = build_ephemeral_db_name(args.run_id, args.attempt)
        manifest = provision_ephemeral_db(
            admin_url=admin_url,
            candidate_base_url=candidate_base_url,
            run_id=args.run_id,
            attempt=args.attempt,
            commit_sha=args.commit_sha,
            manifest_dir=args.manifest_dir,
            owner_role=args.owner_role,
            run_env_file=args.manifest_dir / f"{db_name}.env",
        )
        print(json.dumps(manifest))
        return 0
    if args.cmd == "cleanup":
        removed = cleanup_ephemeral_db(
            admin_url=admin_url,
            db_name=args.db_name,
            run_id=args.run_id,
            attempt=args.attempt,
            manifest_dir=args.manifest_dir,
            run_env_file=args.manifest_dir / f"{args.db_name}.env",
        )
        print(json.dumps({"removed": removed, "db_name": args.db_name}))
        return 0
    if args.cmd == "reap-orphans":
        reaped = reap_orphaned_ephemeral_dbs(
            admin_url=admin_url,
            manifest_dir=args.manifest_dir,
            repo=args.repo,
        )
        print(json.dumps({"reaped": reaped}))
        return 0
    return 1


if __name__ == "__main__":
    sys.exit(main())
