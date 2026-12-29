from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

import psycopg
import pytest
import yaml
from scripts.staging_ephemeral_db import (
    cleanup_ephemeral_db,
    provision_ephemeral_db,
    read_env_key,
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


def test_staging_workflow_delegates_to_trusted_helper_without_admin_creds():
    raw_text = Path(".github/workflows/staging-lan.yml").read_text(encoding="utf-8")
    assert "STAGING_PG_ADMIN_URL" not in raw_text
    assert "CREATEDB" not in raw_text

    wf = yaml.safe_load(raw_text)
    assert "authorize" in wf["jobs"]
    steps = wf["jobs"]["staging-lan"]["steps"]
    names = [s.get("name", "") for s in steps]
    assert "Lock exact candidate SHA" in names
    assert "Verify runner isolation and scheduler OFF before startup" in names

    prov_step = next(
        s for s in steps if s.get("name") == "Provision exclusive ephemeral PostgreSQL database via trusted host helper and migrate"
    )
    assert "/opt/minime-staging/bin/staging-ctl.sh db-reap-orphans" in prov_step["run"]
    assert "/opt/minime-staging/bin/staging-ctl.sh db-provision" in prov_step["run"]

    cleanup_step = next(
        s for s in steps if s.get("name") == "Cleanup ephemeral Staging LAN database via trusted host helper"
    )
    assert "always()" in str(cleanup_step.get("if", ""))
    assert "scheduler-stop" in cleanup_step["run"]
    assert "/opt/minime-staging/bin/staging-ctl.sh db-cleanup" in cleanup_step["run"]


def test_ephemeral_db_success_least_privilege_and_zero_credential_leak(tmp_path: Path):
    shared_staging_env = tmp_path / "staging.env"
    original_env_content = f"MINIME_DATABASE_URL={STAGING_ROLE_URL}\n"
    shared_staging_env.write_text(original_env_content, encoding="utf-8")
    manifest_dir = tmp_path / "manifests"
    run_env_file = manifest_dir / "minime_staging_r900001_a1.env"

    manifest = provision_ephemeral_db(
        admin_url=ADMIN_URL,
        candidate_base_url=STAGING_ROLE_URL,
        run_id="900001",
        attempt="1",
        commit_sha="a" * 40,
        manifest_dir=manifest_dir,
        owner_role="minime_staging_app",
        run_env_file=run_env_file,
    )
    db_name = manifest["db_name"]
    assert _db_exists(ADMIN_URL, db_name)

    # Shared staging.env must NEVER be rewritten
    assert shared_staging_env.read_text(encoding="utf-8") == original_env_content

    # Manifest must contain ZERO URLs or credentials
    manifest_text = (manifest_dir / f"{db_name}.json").read_text(encoding="utf-8")
    assert "://" not in manifest_text
    assert "staging_pw" not in manifest_text
    assert json.loads(manifest_text)["db_name"] == db_name

    # Run real Alembic migrations using the per-run 0600 env file (limited to minime_staging_app)
    per_run_url = read_env_key(run_env_file, "MINIME_DATABASE_URL")
    env = {**os.environ, "MINIME_DATABASE_URL": per_run_url}
    res = subprocess.run(
        ["uv", "run", "alembic", "upgrade", "head"],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert res.returncode == 0, res.stderr

    # Simulate failure or immediate cleanup -> drops DB, removes manifest and per-run env
    removed = cleanup_ephemeral_db(
        admin_url=ADMIN_URL,
        db_name=db_name,
        run_id="900001",
        attempt="1",
        manifest_dir=manifest_dir,
        run_env_file=run_env_file,
    )
    assert removed is True
    assert not _db_exists(ADMIN_URL, db_name)
    assert not run_env_file.exists()
    assert list(manifest_dir.glob("*.json")) == []
    assert shared_staging_env.read_text(encoding="utf-8") == original_env_content


def test_ephemeral_db_isolation_and_uncertain_run_protection(tmp_path: Path):
    manifest_dir = tmp_path / "manifests"

    m1 = provision_ephemeral_db(
        admin_url=ADMIN_URL,
        candidate_base_url=STAGING_ROLE_URL,
        run_id="900002",
        attempt="1",
        commit_sha="b" * 40,
        manifest_dir=manifest_dir,
        owner_role="minime_staging_app",
        run_env_file=manifest_dir / "minime_staging_r900002_a1.env",
    )
    m2 = provision_ephemeral_db(
        admin_url=ADMIN_URL,
        candidate_base_url=STAGING_ROLE_URL,
        run_id="900003",
        attempt="1",
        commit_sha="c" * 40,
        manifest_dir=manifest_dir,
        owner_role="minime_staging_app",
        run_env_file=manifest_dir / "minime_staging_r900003_a1.env",
    )
    m3 = provision_ephemeral_db(
        admin_url=ADMIN_URL,
        candidate_base_url=STAGING_ROLE_URL,
        run_id="900004",
        attempt="1",
        commit_sha="d" * 40,
        manifest_dir=manifest_dir,
        owner_role="minime_staging_app",
        run_env_file=manifest_dir / "minime_staging_r900004_a1.env",
    )

    url1 = read_env_key(manifest_dir / f"{m1['db_name']}.env", "MINIME_DATABASE_URL")
    url2 = read_env_key(manifest_dir / f"{m2['db_name']}.env", "MINIME_DATABASE_URL")
    with psycopg.connect(url1.replace("postgresql+psycopg://", "postgresql://", 1)) as c1:
        c1.execute("CREATE TABLE iso_probe (v TEXT); INSERT INTO iso_probe VALUES ('only-run-1');")
        c1.commit()
    with psycopg.connect(url2.replace("postgresql+psycopg://", "postgresql://", 1)) as c2:
        assert c2.execute("SELECT to_regclass('public.iso_probe');").fetchone() == (None,)

    # 900002 is completed (cancelled/failed), 900003 is in_progress, 900004 is unknown/uncertain.
    # Reap must drop ONLY 900002, never active or uncertain DBs, and never minime_staging.
    status_map = {"900002": "completed", "900003": "in_progress", "900004": "unknown"}
    reaped = reap_orphaned_ephemeral_dbs(
        admin_url=ADMIN_URL,
        manifest_dir=manifest_dir,
        get_run_status=lambda rid: status_map.get(rid, "unknown"),
    )
    assert reaped == [m1["db_name"]]
    assert not _db_exists(ADMIN_URL, m1["db_name"])
    assert _db_exists(ADMIN_URL, m2["db_name"])
    assert _db_exists(ADMIN_URL, m3["db_name"])
    assert _db_exists(ADMIN_URL, "minime_staging")

    # Cleanup remaining test DBs
    assert cleanup_ephemeral_db(
        admin_url=ADMIN_URL,
        db_name=m2["db_name"],
        run_id="900003",
        attempt="1",
        manifest_dir=manifest_dir,
        run_env_file=manifest_dir / f"{m2['db_name']}.env",
    )
    assert cleanup_ephemeral_db(
        admin_url=ADMIN_URL,
        db_name=m3["db_name"],
        run_id="900004",
        attempt="1",
        manifest_dir=manifest_dir,
        run_env_file=manifest_dir / f"{m3['db_name']}.env",
    )
