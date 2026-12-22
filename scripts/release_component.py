#!/usr/bin/env python3
"""Component-scoped change detection, packaging, and immutable promotion guard."""
from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
import tarfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

API_PREFIXES = ("src/", "alembic/", "config/systemd/")
API_FILES = {"alembic.ini", "pyproject.toml", "MANIFEST.json"}
PWA_PREFIXES = ("frontend/",)
PWA_FILES = {"package.json", "package-lock.json", "tailwind.config.js"}
SHARED_PREFIXES = ("scripts/",)
SHARED_FILES = {".github/workflows/release-and-deploy.yml"}
DOCS_PREFIXES = ("docs/", "openspec/")
DOCS_FILES = {"README.md", "AGENTS.md"}


def _is_docs_only(path: str) -> bool:
    return (
        path in DOCS_FILES
        or path.startswith(DOCS_PREFIXES)
        or path.endswith(".md")
    )


def classify_changed_files(files: list[str]) -> dict[str, Any]:
    """Classify changed paths into API, PWA, shared, or docs-only."""
    api_files: list[str] = []
    pwa_files: list[str] = []
    shared_files: list[str] = []
    docs_files: list[str] = []

    for raw in files:
        path = raw.strip()
        if not path:
            continue
        if _is_docs_only(path):
            docs_files.append(path)
            continue
        if path in SHARED_FILES or path.startswith(SHARED_PREFIXES):
            shared_files.append(path)
            continue
        if path in API_FILES or path.startswith(API_PREFIXES):
            api_files.append(path)
            continue
        if path in PWA_FILES or path.startswith(PWA_PREFIXES):
            pwa_files.append(path)
            continue

    deploy_api = bool(api_files or shared_files)
    deploy_pwa = bool(pwa_files or shared_files)
    return {
        "deploy_api": deploy_api,
        "deploy_pwa": deploy_pwa,
        "api_files": api_files,
        "pwa_files": pwa_files,
        "shared_files": shared_files,
        "docs_files": docs_files,
    }


def _git_diff_files(repo: Path, base_sha: str, head_sha: str) -> list[str]:
    if not base_sha:
        return ["src/", "frontend/"]
    output = subprocess.check_output(
        ["git", "-C", str(repo), "diff", "--name-only", f"{base_sha}..{head_sha}"],
        text=True,
    )
    return [line.strip() for line in output.splitlines() if line.strip()]


def detect_changes(
    *,
    repo: Path,
    api_sha: str | None,
    pwa_sha: str | None,
    head_sha: str = "HEAD",
) -> dict[str, Any]:
    api_diff = _git_diff_files(repo, api_sha or "", head_sha)
    pwa_diff = _git_diff_files(repo, pwa_sha or "", head_sha)
    api_cls = classify_changed_files(api_diff)
    pwa_cls = classify_changed_files(pwa_diff)
    return {
        "deploy_api": api_cls["deploy_api"],
        "deploy_pwa": pwa_cls["deploy_pwa"],
        "api_changed_files": api_cls["api_files"] + api_cls["shared_files"],
        "pwa_changed_files": pwa_cls["pwa_files"] + pwa_cls["shared_files"],
        "docs_only_ignored": bool(
            (api_cls["docs_files"] or pwa_cls["docs_files"])
            and not api_cls["deploy_api"]
            and not pwa_cls["deploy_pwa"]
        ),
    }


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def package_component(
    *,
    repo: Path,
    component: str,
    tag: str,
    output_dir: Path,
) -> dict[str, str]:
    output_dir.mkdir(parents=True, exist_ok=True)
    archive_name = f"minime-{component}-{tag}.tar.gz"
    archive_path = output_dir / archive_name

    def _reset_tarinfo(ti: tarfile.TarInfo) -> tarfile.TarInfo | None:
        if any(part in {"__pycache__", ".pytest_cache"} for part in Path(ti.name).parts):
            return None
        if ti.name.endswith(".pyc"):
            return None
        ti.uid = 0
        ti.gid = 0
        ti.uname = "root"
        ti.gname = "root"
        return ti

    if component == "api":
        with tarfile.open(archive_path, "w:gz") as tar:
            for rel in ("src", "alembic", "alembic.ini", "pyproject.toml", "config/systemd"):
                src_path = repo / rel
                if not src_path.exists():
                    continue
                if rel == "src":
                    for child in sorted(src_path.rglob("*")):
                        rel_child = child.relative_to(repo)
                        # Exclude coupled static directory from API artifact.
                        if rel_child.parts[:3] == ("src", "minime", "static"):
                            continue
                        tar.add(child, arcname=str(rel_child), recursive=False, filter=_reset_tarinfo)
                else:
                    tar.add(src_path, arcname=rel, filter=_reset_tarinfo)
    elif component == "pwa":
        browser_dir = repo / "frontend" / "dist" / "minime-frontend" / "browser"
        if not browser_dir.is_dir():
            raise FileNotFoundError(f"PWA build output missing: {browser_dir}")
        with tarfile.open(archive_path, "w:gz") as tar:
            for child in sorted(browser_dir.rglob("*")):
                tar.add(child, arcname=str(child.relative_to(browser_dir)), recursive=False, filter=_reset_tarinfo)
    else:
        raise ValueError(f"Unsupported component: {component}")

    return {
        "component": component,
        "tag": tag,
        "archive": str(archive_path),
        "artifact_name": archive_name,
        "artifact_sha256": sha256_file(archive_path),
    }


def record_promotion_evidence(
    *,
    environment: str,
    component: str,
    tag: str,
    commit_sha: str,
    archive_path: Path,
    evidence_path: Path,
) -> dict[str, Any]:
    if not archive_path.is_file():
        raise FileNotFoundError(f"Archive not found: {archive_path}")
    payload = {
        "environment": environment,
        "component": component,
        "tag": tag,
        "commit_sha": commit_sha,
        "artifact_name": archive_path.name,
        "artifact_sha256": sha256_file(archive_path),
        "verified_at": datetime.now(timezone.utc).isoformat(),
    }
    evidence_path.parent.mkdir(parents=True, exist_ok=True)
    evidence_path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    return payload


def verify_promotion_evidence(
    *,
    evidence_path: Path,
    component: str,
    commit_sha: str,
    archive_path: Path,
    required_environment: str = "preprod",
) -> dict[str, Any]:
    if not evidence_path.is_file():
        raise ValueError(f"Missing promotion evidence file: {evidence_path}")
    if not archive_path.is_file():
        raise ValueError(f"Missing candidate archive: {archive_path}")

    evidence = json.loads(evidence_path.read_text(encoding="utf-8"))
    if evidence.get("environment") != required_environment:
        raise ValueError(
            f"Promotion rejected: expected environment '{required_environment}', got '{evidence.get('environment')}'."
        )
    if evidence.get("component") != component:
        raise ValueError(
            f"Promotion rejected: expected component '{component}', got '{evidence.get('component')}'."
        )
    if evidence.get("commit_sha") != commit_sha:
        raise ValueError(
            f"Promotion rejected: commit_sha mismatch ({evidence.get('commit_sha')} != {commit_sha})."
        )
    actual_sha256 = sha256_file(archive_path)
    if evidence.get("artifact_sha256") != actual_sha256:
        raise ValueError(
            f"Promotion rejected: artifact_sha256 mismatch ({evidence.get('artifact_sha256')} != {actual_sha256})."
        )
    return evidence


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Release component tooling.")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_det = sub.add_parser("detect-changes")
    p_det.add_argument("--repo", default=".")
    p_det.add_argument("--api-sha", default="")
    p_det.add_argument("--pwa-sha", default="")
    p_det.add_argument("--head", default="HEAD")

    p_pkg = sub.add_parser("package")
    p_pkg.add_argument("--repo", default=".")
    p_pkg.add_argument("--component", required=True, choices=("api", "pwa"))
    p_pkg.add_argument("--tag", required=True)
    p_pkg.add_argument("--output-dir", default="release-artifacts")

    p_rec = sub.add_parser("record-promotion")
    p_rec.add_argument("--environment", default="preprod")
    p_rec.add_argument("--component", required=True, choices=("api", "pwa"))
    p_rec.add_argument("--tag", required=True)
    p_rec.add_argument("--commit-sha", required=True)
    p_rec.add_argument("--archive", required=True)
    p_rec.add_argument("--evidence-file", required=True)

    p_ver = sub.add_parser("verify-promotion")
    p_ver.add_argument("--component", required=True, choices=("api", "pwa"))
    p_ver.add_argument("--commit-sha", required=True)
    p_ver.add_argument("--archive", required=True)
    p_ver.add_argument("--evidence-file", required=True)
    p_ver.add_argument("--required-environment", default="preprod")

    args = parser.parse_args(argv)
    if args.cmd == "detect-changes":
        res = detect_changes(
            repo=Path(args.repo).resolve(),
            api_sha=args.api_sha or None,
            pwa_sha=args.pwa_sha or None,
            head_sha=args.head,
        )
        print(json.dumps(res))
        return 0
    if args.cmd == "package":
        res = package_component(
            repo=Path(args.repo).resolve(),
            component=args.component,
            tag=args.tag,
            output_dir=Path(args.output_dir),
        )
        print(json.dumps(res))
        return 0
    if args.cmd == "record-promotion":
        res = record_promotion_evidence(
            environment=args.environment,
            component=args.component,
            tag=args.tag,
            commit_sha=args.commit_sha,
            archive_path=Path(args.archive),
            evidence_path=Path(args.evidence_file),
        )
        print(json.dumps(res))
        return 0
    if args.cmd == "verify-promotion":
        res = verify_promotion_evidence(
            evidence_path=Path(args.evidence_file),
            component=args.component,
            commit_sha=args.commit_sha,
            archive_path=Path(args.archive),
            required_environment=args.required_environment,
        )
        print(json.dumps(res))
        return 0
    return 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
