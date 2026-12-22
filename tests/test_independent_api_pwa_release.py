from __future__ import annotations

import json
import os
import subprocess
import sys
import tarfile
import threading
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = REPO_ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import release_component  # noqa: E402


def _git(repo: Path, *args: str) -> str:
    return subprocess.check_output(
        ["git", "-C", str(repo), *args],
        text=True,
        env={
            **os.environ,
            "GIT_AUTHOR_NAME": "Test",
            "GIT_AUTHOR_EMAIL": "test@example.com",
            "GIT_COMMITTER_NAME": "Test",
            "GIT_COMMITTER_EMAIL": "test@example.com",
        },
    ).strip()


def _commit_file(repo: Path, rel: str, content: str, msg: str) -> str:
    target = repo / rel
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content, encoding="utf-8")
    _git(repo, "add", rel)
    _git(repo, "commit", "-m", msg)
    return _git(repo, "rev-parse", "HEAD")


def _make_pwa_tar(tar_path: Path, files: dict[str, str]) -> None:
    src_dir = tar_path.parent / f"_src_{tar_path.stem}"
    src_dir.mkdir(parents=True, exist_ok=True)
    for rel, content in files.items():
        p = src_dir / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content, encoding="utf-8")
    with tarfile.open(tar_path, "w:gz") as tar:
        for rel in files:
            tar.add(src_dir / rel, arcname=rel)


def _make_api_tar(tar_path: Path, version_payload: dict[str, str]) -> None:
    src_dir = tar_path.parent / f"_api_{tar_path.stem}"
    (src_dir / "src" / "minime").mkdir(parents=True, exist_ok=True)
    (src_dir / "src" / "minime" / "api-version.json").write_text(
        json.dumps(version_payload), encoding="utf-8"
    )
    with tarfile.open(tar_path, "w:gz") as tar:
        tar.add(src_dir / "src", arcname="src")


class _QuietHandler(SimpleHTTPRequestHandler):
    def log_message(self, format: str, *args) -> None:  # noqa: A002
        return


def test_generate_version_separates_api_and_pwa(tmp_path: Path) -> None:
    api_out = tmp_path / "api-version.json"
    pwa_out = tmp_path / "version.json"
    subprocess.check_call(
        [
            sys.executable,
            str(SCRIPTS_DIR / "generate_version.py"),
            "--component",
            "api",
            "--version",
            "v1.2.3",
            "--commit-sha",
            "aaaa1111",
            str(api_out),
        ]
    )
    subprocess.check_call(
        [
            sys.executable,
            str(SCRIPTS_DIR / "generate_version.py"),
            "--component",
            "pwa",
            "--version",
            "v1.2.4",
            "--commit-sha",
            "bbbb2222",
            str(pwa_out),
        ]
    )
    api_data = json.loads(api_out.read_text(encoding="utf-8"))
    pwa_data = json.loads(pwa_out.read_text(encoding="utf-8"))
    assert api_data["component"] == "api"
    assert api_data["version"] == "1.2.3"
    assert api_data["commit_sha"] == "aaaa1111"
    assert pwa_data["component"] == "pwa"
    assert pwa_data["version"] == "1.2.4"
    assert pwa_data["commit_sha"] == "bbbb2222"


def test_detect_changes_against_last_deployed_sha_per_component(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init")
    base_sha = _commit_file(repo, "README.md", "init\n", "init")
    api_sha = _commit_file(repo, "src/minime/api/app.py", "# api1\n", "api1")
    pwa_sha = _commit_file(repo, "frontend/src/main.ts", "// pwa1\n", "pwa1")

    # Docs-only commit after both deployed at pwa_sha
    docs_sha = _commit_file(repo, "docs/GUIDE.md", "doc\n", "docs")
    res_docs = release_component.detect_changes(
        repo=repo, api_sha=pwa_sha, pwa_sha=pwa_sha, head_sha=docs_sha
    )
    assert res_docs["deploy_api"] is False
    assert res_docs["deploy_pwa"] is False
    assert res_docs["docs_only_ignored"] is True

    # API-only commit: API deployed at docs_sha, PWA deployed at docs_sha
    api_only = _commit_file(repo, "src/minime/api/routes.py", "# r\n", "api only")
    res_api = release_component.detect_changes(
        repo=repo, api_sha=docs_sha, pwa_sha=docs_sha, head_sha=api_only
    )
    assert res_api["deploy_api"] is True
    assert res_api["deploy_pwa"] is False

    # Shared script change triggers both
    shared_sha = _commit_file(repo, "scripts/deploy_release.sh", "#!/bin/bash\n", "shared")
    res_shared = release_component.detect_changes(
        repo=repo, api_sha=api_only, pwa_sha=api_only, head_sha=shared_sha
    )
    assert res_shared["deploy_api"] is True
    assert res_shared["deploy_pwa"] is True
    assert base_sha != shared_sha


def test_immutable_promotion_rejects_unverified_or_mismatched_candidate(tmp_path: Path) -> None:
    archive = tmp_path / "minime-pwa-v1.0.0.tar.gz"
    _make_pwa_tar(archive, {"version.json": json.dumps({"commit_sha": "sha-valid"})})
    evidence = tmp_path / "promotion-evidence.json"

    release_component.record_promotion_evidence(
        environment="preprod",
        component="pwa",
        tag="v1.0.0",
        commit_sha="sha-valid",
        archive_path=archive,
        evidence_path=evidence,
    )

    verified = release_component.verify_promotion_evidence(
        evidence_path=evidence,
        component="pwa",
        commit_sha="sha-valid",
        archive_path=archive,
    )
    assert verified["environment"] == "preprod"

    # Tampered / different candidate archive must fail closed
    other_archive = tmp_path / "minime-pwa-v1.0.1.tar.gz"
    _make_pwa_tar(other_archive, {"version.json": json.dumps({"commit_sha": "sha-other"})})
    with pytest.raises(ValueError, match="artifact_sha256 mismatch"):
        release_component.verify_promotion_evidence(
            evidence_path=evidence,
            component="pwa",
            commit_sha="sha-valid",
            archive_path=other_archive,
        )

    # Different commit_sha even via workflow_dispatch must fail closed
    with pytest.raises(ValueError, match="commit_sha mismatch"):
        release_component.verify_promotion_evidence(
            evidence_path=evidence,
            component="pwa",
            commit_sha="sha-dispatch-override",
            archive_path=archive,
        )

    # Missing evidence must fail closed
    with pytest.raises(ValueError, match="Missing promotion evidence"):
        release_component.verify_promotion_evidence(
            evidence_path=tmp_path / "missing.json",
            component="pwa",
            commit_sha="sha-valid",
            archive_path=archive,
        )


def test_deploy_release_pwa_asset_retention_and_rollback(tmp_path: Path) -> None:
    deploy_path = tmp_path / "deploy"
    deploy_path.mkdir()
    (deploy_path / ".deployed-api-sha").write_text("api-sha-1\n", encoding="utf-8")

    # Prepare symlink target that HTTP server serves from current-pwa
    pwa_v1 = tmp_path / "pwa-v1.tar.gz"
    _make_pwa_tar(
        pwa_v1,
        {
            "version.json": json.dumps({"version": "1.0.0", "commit_sha": "pwa-sha-1"}),
            "ngsw.json": json.dumps({"hashTable": {"/main-V1.js": "h1", "/index.html": "h2"}}),
            "main-V1.js": "console.log('v1');",
            "index.html": "<html>v1</html>",
        },
    )
    pwa_v2 = tmp_path / "pwa-v2.tar.gz"
    _make_pwa_tar(
        pwa_v2,
        {
            "version.json": json.dumps({"version": "1.0.1", "commit_sha": "pwa-sha-2"}),
            "ngsw.json": json.dumps({"hashTable": {"/main-V2.js": "h3", "/index.html": "h4"}}),
            "main-V2.js": "console.log('v2');",
            "index.html": "<html>v2</html>",
        },
    )
    # Broken v3 references missing /missing-V3.js in ngsw.json
    pwa_v3_broken = tmp_path / "pwa-v3.tar.gz"
    _make_pwa_tar(
        pwa_v3_broken,
        {
            "version.json": json.dumps({"version": "1.0.2", "commit_sha": "pwa-sha-3"}),
            "ngsw.json": json.dumps({"hashTable": {"/missing-V3.js": "h5"}}),
            "index.html": "<html>v3</html>",
        },
    )

    serve_root = deploy_path / "current-pwa"
    # Bootstrap v1 release dir so server can start on current-pwa
    (deploy_path / "releases" / "pwa" / "v0").mkdir(parents=True)
    serve_root.symlink_to(deploy_path / "releases" / "pwa" / "v0")

    class _DynamicRootHandler(_QuietHandler):
        def translate_path(self, path: str) -> str:
            rel = path.split("?", 1)[0].lstrip("/")
            return str(serve_root.resolve() / rel)

    server = ThreadingHTTPServer(("127.0.0.1", 0), _DynamicRootHandler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    origin = f"http://127.0.0.1:{port}"
    try:
        subprocess.check_call(
            [
                str(SCRIPTS_DIR / "deploy_release.sh"),
                "--component",
                "pwa",
                "--archive",
                str(pwa_v1),
                "--deploy-path",
                str(deploy_path),
                "--tag",
                "v1.0.0",
                "--commit-sha",
                "pwa-sha-1",
                "--origin-url",
                origin,
                "--health-retries",
                "3",
                "--health-sleep",
                "0.1",
            ]
        )
        subprocess.check_call(
            [
                str(SCRIPTS_DIR / "deploy_release.sh"),
                "--component",
                "pwa",
                "--archive",
                str(pwa_v2),
                "--deploy-path",
                str(deploy_path),
                "--tag",
                "v1.0.1",
                "--commit-sha",
                "pwa-sha-2",
                "--origin-url",
                origin,
                "--health-retries",
                "3",
                "--health-sleep",
                "0.1",
            ]
        )
        # Prior v1 chunk must remain available on v2 release
        assert (serve_root.resolve() / "main-V1.js").is_file()
        assert (deploy_path / ".deployed-pwa-sha").read_text(encoding="utf-8").strip() == "pwa-sha-2"

        # Broken v3 fails manifest verification and rolls back only PWA to v2
        proc = subprocess.run(
            [
                str(SCRIPTS_DIR / "deploy_release.sh"),
                "--component",
                "pwa",
                "--archive",
                str(pwa_v3_broken),
                "--deploy-path",
                str(deploy_path),
                "--tag",
                "v1.0.2",
                "--commit-sha",
                "pwa-sha-3",
                "--origin-url",
                origin,
                "--health-retries",
                "2",
                "--health-sleep",
                "0.1",
            ],
            capture_output=True,
            text=True,
        )
        assert proc.returncode != 0
        assert "Rolled back pwa" in proc.stderr
        assert serve_root.resolve().name == "v1.0.1"
        assert (deploy_path / ".deployed-pwa-sha").read_text(encoding="utf-8").strip() == "pwa-sha-2"
        assert (deploy_path / ".deployed-api-sha").read_text(encoding="utf-8").strip() == "api-sha-1"
    finally:
        server.shutdown()
        server.server_close()


def test_deploy_release_api_rollback_preserves_pwa(tmp_path: Path) -> None:
    deploy_path = tmp_path / "deploy"
    deploy_path.mkdir()
    (deploy_path / ".deployed-pwa-sha").write_text("pwa-sha-ok\n", encoding="utf-8")

    api_v1 = tmp_path / "api-v1.tar.gz"
    _make_api_tar(api_v1, {"version": "1.0.0", "commit_sha": "api-sha-1"})
    api_v2_bad = tmp_path / "api-v2.tar.gz"
    _make_api_tar(api_v2_bad, {"version": "1.0.1", "commit_sha": "api-sha-2"})

    current_api = deploy_path / "current-api"

    class _ApiHealthHandler(_QuietHandler):
        def do_GET(self) -> None:  # noqa: N802
            if self.path == "/health":
                version_file = current_api.resolve() / "src" / "minime" / "api-version.json"
                data = json.loads(version_file.read_text(encoding="utf-8"))
                # Simulate unhealthy v2
                status = "unhealthy" if data["commit_sha"] == "api-sha-2" else "healthy"
                body = json.dumps({"status": status, "commit_sha": data["commit_sha"]}).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(body)
                return
            self.send_response(404)
            self.end_headers()

    server = ThreadingHTTPServer(("127.0.0.1", 0), _ApiHealthHandler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    origin = f"http://127.0.0.1:{port}"
    try:
        subprocess.check_call(
            [
                str(SCRIPTS_DIR / "deploy_release.sh"),
                "--component",
                "api",
                "--archive",
                str(api_v1),
                "--deploy-path",
                str(deploy_path),
                "--tag",
                "v1.0.0",
                "--commit-sha",
                "api-sha-1",
                "--origin-url",
                origin,
                "--skip-systemd",
                "--health-retries",
                "2",
                "--health-sleep",
                "0.1",
            ]
        )
        proc = subprocess.run(
            [
                str(SCRIPTS_DIR / "deploy_release.sh"),
                "--component",
                "api",
                "--archive",
                str(api_v2_bad),
                "--deploy-path",
                str(deploy_path),
                "--tag",
                "v1.0.1",
                "--commit-sha",
                "api-sha-2",
                "--origin-url",
                origin,
                "--skip-systemd",
                "--health-retries",
                "2",
                "--health-sleep",
                "0.1",
            ],
            capture_output=True,
            text=True,
        )
        assert proc.returncode != 0
        assert "Rolled back api" in proc.stderr
        assert current_api.resolve().name == "v1.0.0"
        assert (deploy_path / ".deployed-api-sha").read_text(encoding="utf-8").strip() == "api-sha-1"
        assert (deploy_path / ".deployed-pwa-sha").read_text(encoding="utf-8").strip() == "pwa-sha-ok"
    finally:
        server.shutdown()
        server.server_close()


def test_app_version_metadata_decoupled_from_pwa_static_dir(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from minime.api import app as api_app

    pwa_dir = tmp_path / "pwa"
    pwa_dir.mkdir()
    (pwa_dir / "version.json").write_text(
        json.dumps({"component": "pwa", "version": "9.9.9", "commit_sha": "pwa-999"}),
        encoding="utf-8",
    )
    (pwa_dir / "ngsw.json").write_text(json.dumps({"hashTable": {}}), encoding="utf-8")

    api_ver = tmp_path / "api-version.json"
    api_ver.write_text(
        json.dumps({"component": "api", "version": "2.0.0", "commit_sha": "api-200"}),
        encoding="utf-8",
    )

    monkeypatch.setattr(api_app, "STATIC_DIR", pwa_dir)
    monkeypatch.setenv("MINIME_API_VERSION_FILE", str(api_ver))
    monkeypatch.setenv("MINIME_AUTH_ENABLED", "false")

    meta = api_app._load_version_metadata()
    assert meta["version"] == "2.0.0"
    assert meta["commit_sha"] == "api-200"

    client = TestClient(api_app.app)
    res_ver = client.get("/version.json")
    assert res_ver.status_code == 200
    assert res_ver.json()["commit_sha"] == "pwa-999"
    assert "no-store" in res_ver.headers.get("cache-control", "")
