#!/usr/bin/env python3
"""Read-only database & Alembic schema preflight for Test and Staging LAN.

Security & operational invariants:
- Never falls back to localhost or production if the configured DSN variable is missing.
- Never prints DSNs, passwords, hosts, or table data.
- Never creates, drops, alters, or migrates any database.
- Fails closed on missing config, wrong database, admin privileges (when disallowed),
  access to forbidden databases (e.g. production `minime`), concurrent consumers
  (when `--check-exclusive` is set), or Alembic revision mismatch.
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path
from urllib.parse import urlparse

import psycopg
from alembic.config import Config
from alembic.script import ScriptDirectory


def _psycopg_dsn(raw_url: str) -> str:
    return raw_url.replace("postgresql+psycopg://", "postgresql://", 1)


def _replace_db_in_url(raw_url: str, db_name: str) -> str:
    parsed = urlparse(raw_url)
    return parsed._replace(path=f"/{db_name}").geturl()


def expected_alembic_heads(repo_root: Path) -> list[str]:
    """Read expected Alembic head revision(s) from the repository checkout."""
    ini_path = repo_root / "alembic.ini"
    if not ini_path.is_file():
        raise RuntimeError(f"alembic.ini not found under {repo_root}")
    cfg = Config(str(ini_path))
    cfg.set_main_option("script_location", str(repo_root / "alembic"))
    script = ScriptDirectory.from_config(cfg)
    return sorted(script.get_heads())


def run_db_preflight(
    *,
    env_name: str,
    env_var: str,
    expected_db: str = "minime_test",
    expected_role: str | None = None,
    require_non_admin: bool = False,
    forbidden_dbs: tuple[str, ...] = ("minime",),
    check_exclusive: bool = False,
    repo_root: Path = Path("."),
    environ: dict[str, str] | None = None,
) -> dict[str, object]:
    """Execute read-only DB identity, privilege, exclusivity, and Alembic revision checks."""
    env_map = os.environ if environ is None else environ
    raw_url = (env_map.get(env_var) or "").strip()
    if not raw_url:
        raise RuntimeError(
            f"[{env_name}] Missing required environment variable {env_var}. "
            "Configure it in your private environment file (see docs/STAGING_LAN.md and "
            "config/staging.env.example). Refusing any fallback to localhost or production."
        )

    parsed = urlparse(raw_url)
    url_db = parsed.path.lstrip("/")
    if url_db != expected_db:
        raise RuntimeError(
            f"[{env_name}] {env_var} targets database '{url_db or '<empty>'}', "
            f"expected '{expected_db}'. Refusing to proceed."
        )

    dsn = _psycopg_dsn(raw_url)
    try:
        with psycopg.connect(dsn, connect_timeout=5) as conn:
            identity = conn.execute(
                "SELECT current_database(), current_user, r.rolcreatedb, r.rolsuper "
                "FROM pg_roles r WHERE r.rolname = current_user;"
            ).fetchone()
            if identity is None:
                raise RuntimeError(f"[{env_name}] Unable to inspect current PostgreSQL role.")
            actual_db, actual_role, has_createdb, is_super = identity

            if actual_db != expected_db:
                raise RuntimeError(
                    f"[{env_name}] Connected database '{actual_db}' != expected '{expected_db}'."
                )
            if expected_role and actual_role != expected_role:
                raise RuntimeError(
                    f"[{env_name}] Connected role '{actual_role}' != expected '{expected_role}'."
                )
            if require_non_admin and (has_createdb or is_super):
                raise RuntimeError(
                    f"[{env_name}] Role '{actual_role}' must not have CREATEDB or SUPERUSER."
                )

            if check_exclusive:
                others_row = conn.execute(
                    "SELECT count(*) FROM pg_stat_activity "
                    "WHERE datname = current_database() AND pid <> pg_backend_pid() "
                    "AND usename IS NOT NULL;"
                ).fetchone()
                others = int(others_row[0]) if others_row is not None else 0
                if others > 0:
                    raise RuntimeError(
                        f"[{env_name}] Another active consumer ({others} session(s)) is connected "
                        f"to '{actual_db}'. Coordinate exclusive access before running."
                    )

            has_alembic_row = conn.execute(
                "SELECT to_regclass('public.alembic_version');"
            ).fetchone()
            if has_alembic_row is None or has_alembic_row[0] is None:
                raise RuntimeError(
                    f"[{env_name}] '{actual_db}' has no public.alembic_version table. "
                    "Apply and test migrations on minime_test before running Staging LAN."
                )
            actual_revs = sorted(
                row[0]
                for row in conn.execute("SELECT version_num FROM alembic_version;").fetchall()
            )
    except psycopg.Error as exc:
        raise RuntimeError(
            f"[{env_name}] Failed to connect or query '{expected_db}': {type(exc).__name__}"
        ) from exc

    for forbidden in forbidden_dbs:
        if not forbidden or forbidden == expected_db:
            continue
        forbidden_dsn = _psycopg_dsn(_replace_db_in_url(raw_url, forbidden))
        try:
            with psycopg.connect(forbidden_dsn, connect_timeout=3):
                raise RuntimeError(
                    f"[{env_name}] Role '{actual_role}' unexpectedly has access to forbidden "
                    f"database '{forbidden}'."
                )
        except psycopg.Error:
            pass

    exp_heads = expected_alembic_heads(repo_root.resolve())
    if actual_revs != exp_heads:
        raise RuntimeError(
            f"[{env_name}] Schema revision mismatch on '{actual_db}': "
            f"expected {exp_heads}, actual {actual_revs}. "
            "Run controlled migration/testing on minime_test first; Staging LAN will not migrate."
        )

    return {
        "env": env_name,
        "database": actual_db,
        "role": actual_role,
        "alembic_revisions": actual_revs,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Read-only DB & Alembic preflight.")
    parser.add_argument("--env-name", required=True, choices=("test", "staging-lan"))
    parser.add_argument("--env-var", required=True)
    parser.add_argument("--expected-db", default="minime_test")
    parser.add_argument("--expected-role", default=None)
    parser.add_argument("--require-non-admin", action="store_true")
    parser.add_argument("--forbidden-dbs", default="minime")
    parser.add_argument("--check-exclusive", action="store_true")
    parser.add_argument("--repo-root", type=Path, default=Path("."))
    args = parser.parse_args()

    forbidden = tuple(d.strip() for d in args.forbidden_dbs.split(",") if d.strip())
    try:
        info = run_db_preflight(
            env_name=args.env_name,
            env_var=args.env_var,
            expected_db=args.expected_db,
            expected_role=args.expected_role,
            require_non_admin=args.require_non_admin,
            forbidden_dbs=forbidden,
            check_exclusive=args.check_exclusive,
            repo_root=args.repo_root,
        )
    except RuntimeError as exc:
        print(f"DB_PREFLIGHT_ERROR: {exc}", file=sys.stderr)
        return 1

    revs = ",".join(info["alembic_revisions"])  # type: ignore[arg-type]
    print(
        f"DB_PREFLIGHT_OK env={info['env']} database={info['database']} "
        f"role={info['role']} alembic_revisions={revs}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
