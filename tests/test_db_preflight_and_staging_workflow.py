from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import psycopg
import pytest
import yaml
from scripts.db_preflight import expected_alembic_heads, run_db_preflight
from scripts.staging_smoke_session import run_with_scoped_smoke_session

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
    assert "DELETE FROM auth_sessions WHERE operator_email" not in raw
    assert "DELETE FROM authorized_operators WHERE email" not in raw
    assert "run_with_scoped_smoke_session" in raw
    assert "SCHEDULER_BEFORE:-no verificado" in raw
    assert "SCHEDULER_AFTER:-no verificado" in raw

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


def test_scoped_smoke_session_preserves_preexisting_operator_and_sessions_on_success_and_failure():
    from minime.db.repository import PostgresPersistenceUnitOfWork
    from minime.db.session import DatabaseSessionManager
    from minime.domain.models import AuthorizedOperator
    from minime.services.auth_service import SessionManager

    smoke_email = "staging-smoke@local.invalid"
    pre_op_id = "preexisting-smoke-op"
    db_mgr = DatabaseSessionManager(STAGING_ROLE_URL)
    s = db_mgr.sessionmaker()
    pre_sess_id: str | None = None
    try:
        uow = PostgresPersistenceUnitOfWork(s)
        if uow.authorized_operators.get_by_email(smoke_email) is None:
            uow.authorized_operators.save(
                AuthorizedOperator(
                    operator_id=pre_op_id,
                    email=smoke_email,
                    display_name="Preexisting Operator",
                    is_active=True,
                )
            )
        _, pre_sess = SessionManager(uow).create_session(smoke_email, lifetime_seconds=300)
        pre_sess_id = getattr(pre_sess, "session_id", None) or getattr(pre_sess, "id", None)
        uow.commit()

        # 1) Success path: creates & cleans up only its own session, preserves preexisting op + session
        seen_tokens: list[str] = []
        run_with_scoped_smoke_session(
            STAGING_ROLE_URL,
            lambda tok: seen_tokens.append(tok),
            smoke_email=smoke_email,
        )
        assert len(seen_tokens) == 1

        # 2) Failure path: callback raises, still cleans up only its own session, preserves preexisting op + session
        with pytest.raises(RuntimeError, match="simulated smoke failure"):
            run_with_scoped_smoke_session(
                STAGING_ROLE_URL,
                lambda _tok: (_ for _ in ()).throw(RuntimeError("simulated smoke failure")),
                smoke_email=smoke_email,
            )

        # Verify preexisting operator and its preexisting session remain intact, and only 1 session exists
        with psycopg.connect(STAGING_ROLE_URL.replace("postgresql+psycopg://", "postgresql://", 1)) as conn:
            ops = conn.execute(
                "SELECT id FROM authorized_operators WHERE email = %s;", (smoke_email,)
            ).fetchall()
            sessions = conn.execute(
                "SELECT id FROM auth_sessions WHERE operator_email = %s;", (smoke_email,)
            ).fetchall()
            assert [r[0] for r in ops] == [pre_op_id]
            assert [r[0] for r in sessions] == [pre_sess_id]
    finally:
        if pre_sess_id is not None:
            s.execute(
                __import__("sqlalchemy").text("DELETE FROM auth_sessions WHERE id = :sid"),
                {"sid": pre_sess_id},
            )
        s.execute(
            __import__("sqlalchemy").text("DELETE FROM authorized_operators WHERE id = :oid"),
            {"oid": pre_op_id},
        )
        s.commit()
        s.close()
        db_mgr.close()


def test_authorize_workflow_dispatch_enforces_workflow_sha_matches_commit_sha(tmp_path: Path):
    wf = yaml.safe_load(Path(".github/workflows/staging-lan.yml").read_text(encoding="utf-8"))
    staging_job = wf["jobs"]["staging-lan"]
    assert staging_job["needs"] == "authorize"
    assert staging_job["environment"] == "staging-lan"

    gate_step = wf["jobs"]["authorize"]["steps"][0]
    assert gate_step["env"]["WORKFLOW_SHA"] == "${{ github.sha }}"
    script = gate_step["run"]

    sha_a = "a" * 40
    sha_b = "b" * 40

    def _run_gate(workflow_sha: str, input_sha: str) -> tuple[subprocess.CompletedProcess[str], str]:
        gh_out = tmp_path / f"gh_out_{workflow_sha[:6]}_{input_sha[:6]}.txt"
        gh_out.write_text("", encoding="utf-8")
        proc = subprocess.run(
            ["bash", "-c", script],
            env={
                "PATH": os.environ.get("PATH", ""),
                "EVENT_NAME": "workflow_dispatch",
                "INPUT_SHA": input_sha,
                "WORKFLOW_SHA": workflow_sha,
                "WR_CONCLUSION": "",
                "WR_HEAD_REPO": "",
                "WR_HEAD_BRANCH": "",
                "WR_HEAD_SHA": "",
                "REPO_FULL_NAME": "silverberdi/mini-me",
                "GITHUB_OUTPUT": str(gh_out),
            },
            capture_output=True,
            text=True,
            check=False,
        )
        return proc, gh_out.read_text(encoding="utf-8")

    # 1) Exact match passes and authorizes the candidate SHA
    ok_proc, ok_out = _run_gate(sha_a, sha_a)
    assert ok_proc.returncode == 0, ok_proc.stderr + ok_proc.stdout
    assert f"approved_sha={sha_a}" in ok_out
    assert "trigger_mode=manual_dispatch" in ok_out

    # 2) Mismatch fails before reaching staging-lan approval gate
    bad_proc, bad_out = _run_gate(sha_a, sha_b)
    assert bad_proc.returncode != 0
    assert f"Workflow definition SHA ({sha_a}) does not match commit_sha ({sha_b})" in (
        bad_proc.stdout + bad_proc.stderr
    )
    assert bad_out == ""

    # 3) Invalid format still fails
    fmt_proc, fmt_out = _run_gate(sha_a, "not-a-sha")
    assert fmt_proc.returncode != 0
    assert "commit_sha must be a full 40-character lowercase hex SHA" in (
        fmt_proc.stdout + fmt_proc.stderr
    )
    assert fmt_out == ""
