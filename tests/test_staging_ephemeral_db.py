from __future__ import annotations

import os
import subprocess
from pathlib import Path

import psycopg
import pytest
import yaml
from scripts.staging_ephemeral_db import (
    cleanup_ephemeral_db,
    provision_ephemeral_db,
    read_env_database_url,
    reap_orphaned_ephemeral_dbs,
)

ADMIN_URL = os.environ.get("MINIME_STAGING_QA_ADMIN_URL")
STAGING_ROLE_URL = os.environ.get("MINIME_STAGING_QA_ROLE_URL")

pytestmark = pytest.mark.skipif(
    not ADMIN_URL or not STAGING_ROLE_URL,
    reason="MINIME_STAGING_QA_ADMIN_URL and MINIME_STAGING_QA_ROLE_URL must point to isolated QA PostgreSQL",
)


def _db_exists(admin_url: str, db_name: str) -> bool:
    dsn = admin_url.replace("postgresql+psycopg://", "postgresql://", 1)
    with psycopg.connect(dsn, connect_timeout=5) as conn:
        row = conn.execute("SELECT 1 FROM pg_database WHERE datname = %s", (db_name,)).fetchone()
        return row is not None


def test_staging_workflow_preserves_sha_scheduler_off_and_always_cleanup():
    wf = yaml.safe_load(Path(".github/workflows/staging-lan.yml").read_text(encoding="utf-8"))
    assert "authorize" in wf["jobs"]
    steps = wf["jobs"]["staging-lan"]["steps"]
    names = [s.get("name", "") for s in steps]
    assert "Lock exact candidate SHA" in names
    assert "Verify runner isolation and scheduler OFF before startup" in names
    assert "Provision exclusive ephemeral PostgreSQL database and migrate" in names
    cleanup_step = next(s for s in steps if s.get("name") == "Cleanup ephemeral Staging LAN database")
    assert "always()" in str(cleanup_step.get("if", ""))
    assert "scheduler-stop" in cleanup_step["run"]
    assert "staging_ephemeral_db.py cleanup" in cleanup_step["run"]


def test_ephemeral_db_success_with_alembic_and_immediate_cleanup(tmp_path: Path):
    env_file = tmp_path / "staging.env"
    env_file.write_text(f"MINIME_DATABASE_URL={STAGING_ROLE_URL}\n", encoding="utf-8")
    manifest_dir = tmp_path / "manifests"

    manifest = provision_ephemeral_db(
        admin_url=STAGING_ROLE_URL,
        run_id="900001",
        attempt="1",
        commit_sha="a" * 40,
        manifest_dir=manifest_dir,
        owner_role="minime_staging_app",
        env_file=env_file,
    )
    db_name = manifest["db_name"]
    assert _db_exists(ADMIN_URL, db_name)
    assert read_env_database_url(env_file) == manifest["ephemeral_database_url"]

    # Run real Alembic migrations against the provisioned ephemeral DB
    env = {**os.environ, "MINIME_DATABASE_URL": manifest["ephemeral_database_url"]}
    res = subprocess.run(
        ["uv", "run", "alembic", "upgrade", "head"],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert res.returncode == 0, res.stderr

    removed = cleanup_ephemeral_db(
        admin_url=STAGING_ROLE_URL,
        db_name=db_name,
        run_id="900001",
        attempt="1",
        manifest_dir=manifest_dir,
        env_file=env_file,
    )
    assert removed is True
    assert not _db_exists(ADMIN_URL, db_name)
    assert read_env_database_url(env_file) == STAGING_ROLE_URL
    assert list(manifest_dir.glob("*.json")) == []


def test_ephemeral_db_isolation_and_terminal_only_reap(tmp_path: Path):
    manifest_dir = tmp_path / "manifests"
    env_file = tmp_path / "staging.env"
    env_file.write_text(f"MINIME_DATABASE_URL={STAGING_ROLE_URL}\n", encoding="utf-8")

    m1 = provision_ephemeral_db(
        admin_url=STAGING_ROLE_URL,
        run_id="900002",
        attempt="1",
        commit_sha="b" * 40,
        manifest_dir=manifest_dir,
        owner_role="minime_staging_app",
        env_file=env_file,
    )
    m2 = provision_ephemeral_db(
        admin_url=STAGING_ROLE_URL,
        run_id="900003",
        attempt="1",
        commit_sha="c" * 40,
        manifest_dir=manifest_dir,
        owner_role="minime_staging_app",
    )
    assert m1["db_name"] != m2["db_name"]

    # Write a table in DB1 and verify DB2 cannot see it
    with psycopg.connect(m1["ephemeral_database_url"].replace("postgresql+psycopg://", "postgresql://", 1)) as c1:
        c1.execute("CREATE TABLE iso_probe (v TEXT); INSERT INTO iso_probe VALUES ('only-run-1');")
        c1.commit()
    with psycopg.connect(m2["ephemeral_database_url"].replace("postgresql+psycopg://", "postgresql://", 1)) as c2:
        row = c2.execute("SELECT to_regclass('public.iso_probe');").fetchone()
        assert row == (None,)

    # Simulate run 900002 cancelled/terminal while 900003 is still active
    reaped = reap_orphaned_ephemeral_dbs(
        admin_url=STAGING_ROLE_URL,
        manifest_dir=manifest_dir,
        is_run_terminal=lambda rid: rid == "900002",
        env_file=env_file,
    )
    assert reaped == [m1["db_name"]]
    assert not _db_exists(ADMIN_URL, m1["db_name"])
    assert _db_exists(ADMIN_URL, m2["db_name"])
    assert _db_exists(ADMIN_URL, "minime_staging")
    assert read_env_database_url(env_file) == STAGING_ROLE_URL

    # Cleanup remaining run 900003
    assert cleanup_ephemeral_db(
        admin_url=STAGING_ROLE_URL,
        db_name=m2["db_name"],
        run_id="900003",
        attempt="1",
        manifest_dir=manifest_dir,
    )
    assert not _db_exists(ADMIN_URL, m2["db_name"])
