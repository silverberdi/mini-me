#!/usr/bin/env python3
"""Provision, verify, and safely clean up per-run ephemeral PostgreSQL databases for Staging LAN.

Never drops databases by prefix or wildcard. Every database managed by this script
is bound to an explicit JSON ownership manifest containing its exact db_name,
github_run_id, and github_run_attempt.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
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


def read_env_database_url(env_file: Path) -> str:
    """Read MINIME_DATABASE_URL from a shell env file without executing it."""
    for line in env_file.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if stripped.startswith("export "):
            stripped = stripped[len("export ") :].strip()
        if stripped.startswith("MINIME_DATABASE_URL="):
            val = stripped.split("=", 1)[1].strip().strip('"').strip("'")
            if val:
                return val
    raise ValueError(f"MINIME_DATABASE_URL not found in {env_file}")


def update_env_database_url(env_file: Path, new_url: str) -> None:
    """Atomically replace MINIME_DATABASE_URL in env_file while preserving other lines."""
    lines = env_file.read_text(encoding="utf-8").splitlines()
    updated: list[str] = []
    replaced = False
    for line in lines:
        stripped = line.strip()
        prefix = "export " if stripped.startswith("export ") else ""
        key_part = stripped[len(prefix) :]
        if key_part.startswith("MINIME_DATABASE_URL="):
            updated.append(f"{prefix}MINIME_DATABASE_URL={new_url}")
            replaced = True
        else:
            updated.append(line)
    if not replaced:
        updated.append(f"MINIME_DATABASE_URL={new_url}")
    tmp_path = env_file.with_suffix(".tmp")
    tmp_path.write_text("\n".join(updated) + "\n", encoding="utf-8")
    shutil.move(str(tmp_path), str(env_file))


def verify_ephemeral_db_isolation(
    ephemeral_url: str,
    *,
    expected_db: str,
    expected_user: str = "minime_staging_app",
    forbidden_dbs: tuple[str, ...] = ("minime", "minime_test"),
) -> None:
    """Verify exact DB identity, role, and access denial to production/shared test DBs."""
    dsn = _psycopg_dsn(ephemeral_url)
    with psycopg.connect(dsn, connect_timeout=5) as conn:
        row = conn.execute("SELECT current_database(), current_user;").fetchone()
    if row != (expected_db, expected_user):
        raise RuntimeError(f"Unexpected DB identity: {row} != ({expected_db}, {expected_user})")

    for forbidden in forbidden_dbs:
        forbidden_dsn = _psycopg_dsn(_replace_db_in_url(ephemeral_url, forbidden))
        try:
            with psycopg.connect(forbidden_dsn, connect_timeout=3):
                raise RuntimeError(f"Staging role unexpectedly connected to forbidden DB '{forbidden}'!")
        except psycopg.Error:
            pass


def provision_ephemeral_db(
    *,
    admin_url: str,
    run_id: str,
    attempt: str | int,
    commit_sha: str,
    manifest_dir: Path,
    owner_role: str = "minime_staging_app",
    env_file: Path | None = None,
    forbidden_dbs: tuple[str, ...] = ("minime", "minime_test"),
) -> dict[str, Any]:
    """Create an exclusive per-run database, write its ownership manifest, and verify isolation."""
    db_name = build_ephemeral_db_name(run_id, attempt)
    manifest_dir.mkdir(parents=True, exist_ok=True)
    manifest_path = manifest_dir / f"{db_name}.json"

    base_url = read_env_database_url(env_file) if env_file and env_file.is_file() else admin_url
    ephemeral_url = _replace_db_in_url(base_url, db_name)

    admin_dsn = _psycopg_dsn(admin_url)
    with psycopg.connect(admin_dsn, autocommit=True, connect_timeout=5) as conn:
        exists = conn.execute(
            "SELECT 1 FROM pg_database WHERE datname = %s", (db_name,)
        ).fetchone()
        if exists is None:
            conn.execute(
                sql.SQL("CREATE DATABASE {} OWNER {}").format(
                    sql.Identifier(db_name),
                    sql.Identifier(owner_role),
                )
            )

    manifest = {
        "db_name": db_name,
        "owner_role": owner_role,
        "github_run_id": str(run_id),
        "github_run_attempt": str(attempt),
        "commit_sha": commit_sha,
        "original_database_url": base_url,
        "ephemeral_database_url": ephemeral_url,
        "created_at": datetime.now(UTC).isoformat(),
        "status": "active",
    }
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")

    verify_ephemeral_db_isolation(
        ephemeral_url,
        expected_db=db_name,
        expected_user=owner_role,
        forbidden_dbs=forbidden_dbs,
    )
    if env_file is not None and env_file.is_file():
        update_env_database_url(env_file, ephemeral_url)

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
    env_file: Path | None = None,
) -> bool:
    """Restore env_file and drop db_name only if its ownership manifest matches run_id/attempt."""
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

    if env_file is not None and env_file.is_file() and manifest.get("original_database_url"):
        update_env_database_url(env_file, str(manifest["original_database_url"]))

    _drop_exact_database(admin_url, db_name)
    manifest_path.unlink(missing_ok=True)
    return True


def _default_github_run_is_terminal(repo: str, run_id: str) -> bool:
    proc = subprocess.run(
        ["gh", "api", f"repos/{repo}/actions/runs/{run_id}", "--jq", ".status"],
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        return False
    return proc.stdout.strip().lower() == "completed"


def reap_orphaned_ephemeral_dbs(
    *,
    admin_url: str,
    manifest_dir: Path,
    repo: str | None = None,
    is_run_terminal: Callable[[str], bool] | None = None,
    env_file: Path | None = None,
) -> list[str]:
    """Drop only documented ephemeral DBs whose owning workflow run is proven terminal."""
    if not manifest_dir.is_dir():
        return []

    checker = is_run_terminal
    if checker is None:
        if not repo:
            return []
        def checker(rid: str) -> bool:
            return _default_github_run_is_terminal(repo, rid)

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
        if not checker(run_id):
            continue
        if env_file is not None and env_file.is_file() and manifest.get("original_database_url"):
            current_url = read_env_database_url(env_file)
            if current_url == manifest.get("ephemeral_database_url"):
                update_env_database_url(env_file, str(manifest["original_database_url"]))
        _drop_exact_database(admin_url, db_name)
        manifest_path.unlink(missing_ok=True)
        reaped.append(db_name)
    return reaped


def main() -> int:
    parser = argparse.ArgumentParser(description="Manage ephemeral Staging LAN PostgreSQL databases.")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_prov = sub.add_parser("provision")
    p_prov.add_argument("--admin-url", required=True)
    p_prov.add_argument("--run-id", required=True)
    p_prov.add_argument("--attempt", required=True)
    p_prov.add_argument("--commit-sha", required=True)
    p_prov.add_argument("--manifest-dir", type=Path, required=True)
    p_prov.add_argument("--owner-role", default="minime_staging_app")
    p_prov.add_argument("--env-file", type=Path, default=None)

    p_clean = sub.add_parser("cleanup")
    p_clean.add_argument("--admin-url", required=True)
    p_clean.add_argument("--db-name", required=True)
    p_clean.add_argument("--run-id", required=True)
    p_clean.add_argument("--attempt", required=True)
    p_clean.add_argument("--manifest-dir", type=Path, required=True)
    p_clean.add_argument("--env-file", type=Path, default=None)

    p_reap = sub.add_parser("reap-orphans")
    p_reap.add_argument("--admin-url", required=True)
    p_reap.add_argument("--manifest-dir", type=Path, required=True)
    p_reap.add_argument("--repo", default=os.environ.get("GITHUB_REPOSITORY", ""))
    p_reap.add_argument("--env-file", type=Path, default=None)

    args = parser.parse_args()
    if args.cmd == "provision":
        manifest = provision_ephemeral_db(
            admin_url=args.admin_url,
            run_id=args.run_id,
            attempt=args.attempt,
            commit_sha=args.commit_sha,
            manifest_dir=args.manifest_dir,
            owner_role=args.owner_role,
            env_file=args.env_file,
        )
        print(json.dumps(manifest))
        return 0
    if args.cmd == "cleanup":
        removed = cleanup_ephemeral_db(
            admin_url=args.admin_url,
            db_name=args.db_name,
            run_id=args.run_id,
            attempt=args.attempt,
            manifest_dir=args.manifest_dir,
            env_file=args.env_file,
        )
        print(json.dumps({"removed": removed, "db_name": args.db_name}))
        return 0
    if args.cmd == "reap-orphans":
        reaped = reap_orphaned_ephemeral_dbs(
            admin_url=args.admin_url,
            manifest_dir=args.manifest_dir,
            repo=args.repo,
            env_file=args.env_file,
        )
        print(json.dumps({"reaped": reaped}))
        return 0
    return 1


if __name__ == "__main__":
    sys.exit(main())
