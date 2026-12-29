from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import psycopg
import pytest
import yaml
from scripts.db_preflight import expected_alembic_heads, run_db_preflight

ADMIN_URL = os.environ.get("MINIME_STAGING_QA_ADMIN_URL")
TEST_ROLE_URL = os.environ.get("MINIME_STAGING_QA_TEST_URL")
STAGING_ROLE_URL = os.environ.get("MINIME_STAGING_QA_STAGING_URL")

pytestmark = pytest.mark.skipif(
    not ADMIN_URL or not TEST_ROLE_URL or not STAGING_ROLE_URL,
    reason="MINIME_STAGING_QA_* env vars must point to isolated QA PostgreSQL",
)


def test_staging_workflow_uses_shared_minime_test_without_migrations_or_drops():
    raw = Path(".github/workflows/staging-lan.yml").read_text(encoding="utf-8")
    assert "CREATE DATABASE" not in raw
    assert "DROP DATABASE" not in raw
    assert "alembic upgrade" not in raw
    assert "STAGING_PG_ADMIN_URL" not in raw
    assert "scripts/db_preflight.py" in raw
    assert "assert len(projects) == 0" not in raw

    wf = yaml.safe_load(raw)
    steps = wf["jobs"]["staging-lan"]["steps"]
    names = [s.get("name", "") for s in steps]
    assert "Verify shared minime_test identity, exclusive access, and Alembic schema" in names
    assert "Lock exact candidate SHA" in names
    assert "Verify runner isolation and scheduler OFF before startup" in names


def test_runbook_and_config_example_are_linked_and_secret_free():
    readme = Path("README.md").read_text(encoding="utf-8")
    agents = Path("AGENTS.md").read_text(encoding="utf-8")
    assert "docs/STAGING_LAN.md" in readme
    assert "docs/STAGING_LAN.md" in agents
    example = Path("config/staging.env.example").read_text(encoding="utf-8")
    assert "minime_test" in example
    assert "192.168." not in example
    assert "MINIME_DATABASE_URL=" in example
    assert "MINIME_TEST_DATABASE_URL=" in example


def test_db_preflight_success_and_rejections(tmp_path: Path):
    repo_root = Path(".").resolve()
    heads = expected_alembic_heads(repo_root)
    assert len(heads) >= 1

    # 1) Missing config fails closed with actionable message (no localhost/prod fallback)
    with pytest.raises(RuntimeError, match="Missing required environment variable"):
        run_db_preflight(
            env_name="staging-lan",
            env_var="MINIME_DATABASE_URL",
            expected_db="minime_test",
            repo_root=repo_root,
            environ={},
        )

    # 2) Wrong database (pointing to production `minime`) fails closed
    wrong_db_url = STAGING_ROLE_URL.rsplit("/", 1)[0] + "/minime"
    with pytest.raises(RuntimeError, match="expected 'minime_test'"):
        run_db_preflight(
            env_name="staging-lan",
            env_var="MINIME_DATABASE_URL",
            expected_db="minime_test",
            repo_root=repo_root,
            environ={"MINIME_DATABASE_URL": wrong_db_url},
        )

    # 3) Schema mismatch fails closed without altering DB
    test_dsn = TEST_ROLE_URL.replace("postgresql+psycopg://", "postgresql://", 1)
    with psycopg.connect(test_dsn) as conn:
        original_rev = conn.execute("SELECT version_num FROM alembic_version;").fetchone()[0]
        conn.execute("UPDATE alembic_version SET version_num = '000_stale_rev';")
        conn.commit()
    try:
        with pytest.raises(RuntimeError, match="Schema revision mismatch"):
            run_db_preflight(
                env_name="staging-lan",
                env_var="MINIME_DATABASE_URL",
                expected_db="minime_test",
                expected_role="minime_staging_app",
                require_non_admin=True,
                forbidden_dbs=("minime",),
                check_exclusive=True,
                repo_root=repo_root,
                environ={"MINIME_DATABASE_URL": STAGING_ROLE_URL},
            )
    finally:
        with psycopg.connect(test_dsn) as conn:
            conn.execute("UPDATE alembic_version SET version_num = %s;", (original_rev,))
            conn.commit()

    # 4) Active concurrent consumer fails `--check-exclusive`
    with psycopg.connect(test_dsn) as _other_conn:
        with pytest.raises(RuntimeError, match="Another active consumer"):
            run_db_preflight(
                env_name="staging-lan",
                env_var="MINIME_DATABASE_URL",
                expected_db="minime_test",
                expected_role="minime_staging_app",
                require_non_admin=True,
                forbidden_dbs=("minime",),
                check_exclusive=True,
                repo_root=repo_root,
                environ={"MINIME_DATABASE_URL": STAGING_ROLE_URL},
            )

    # 5) Clean-checkout execution for BOTH Test and Staging LAN flows (zero secrets printed)
    clean_wt = tmp_path / "clean-checkout"
    subprocess.run(
        ["git", "worktree", "add", "--detach", str(clean_wt), "HEAD"],
        cwd=repo_root,
        check=True,
        capture_output=True,
    )
    try:
        # Copy current modified scripts/docs into clean checkout simulation
        for rel in ("scripts/db_preflight.py",):
            target = clean_wt / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text((repo_root / rel).read_text(encoding="utf-8"), encoding="utf-8")

        for env_name, env_var, url, extra in (
            ("test", "MINIME_TEST_DATABASE_URL", TEST_ROLE_URL, []),
            (
                "staging-lan",
                "MINIME_DATABASE_URL",
                STAGING_ROLE_URL,
                ["--expected-role", "minime_staging_app", "--require-non-admin", "--check-exclusive"],
            ),
        ):
            proc = subprocess.run(
                [
                    sys.executable,
                    "scripts/db_preflight.py",
                    "--env-name",
                    env_name,
                    "--env-var",
                    env_var,
                    "--expected-db",
                    "minime_test",
                    "--forbidden-dbs",
                    "minime",
                    "--repo-root",
                    ".",
                    *extra,
                ],
                cwd=clean_wt,
                env={**os.environ, env_var: url},
                capture_output=True,
                text=True,
                check=False,
            )
            assert proc.returncode == 0, proc.stderr
            assert f"DB_PREFLIGHT_OK env={env_name} database=minime_test" in proc.stdout
            assert "staging_pw" not in proc.stdout
            assert "://" not in proc.stdout
    finally:
        subprocess.run(
            ["git", "worktree", "remove", "--force", str(clean_wt)],
            cwd=repo_root,
            check=False,
            capture_output=True,
        )
