#!/usr/bin/env python3
"""Generate decoupled version metadata for API and PWA artifacts.

Resolution order for the version:
  1. --version / $VERSION / $GIT_TAG environment (e.g. v0.2.3)
  2. `git describe --tags --exact-match` when the build runs on a tag
  3. package.json "version" as a fallback
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path


def git(*args: str) -> str:
    return subprocess.check_output(["git", *args], text=True).strip()


def resolve_version(explicit_version: str | None = None) -> str:
    raw = explicit_version or os.environ.get("VERSION") or os.environ.get("GIT_TAG")
    if raw:
        return raw.lstrip("v")
    try:
        tagged = git("describe", "--tags", "--exact-match")
        return tagged.lstrip("v")
    except subprocess.CalledProcessError:
        pass
    repo_root = Path(__file__).resolve().parents[1]
    pkg = json.loads((repo_root / "package.json").read_text(encoding="utf-8"))
    return str(pkg.get("version", "0.0.0"))


def build_metadata(
    *,
    component: str,
    version: str,
    commit_sha: str,
    build_date: str | None = None,
) -> dict[str, str]:
    return {
        "component": component,
        "version": version,
        "commit_sha": commit_sha,
        "build_date": build_date or datetime.now(timezone.utc).isoformat(),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Generate version metadata files.")
    parser.add_argument(
        "targets",
        nargs="*",
        help="Optional explicit output file paths.",
    )
    parser.add_argument(
        "--component",
        choices=("all", "api", "pwa"),
        default="all",
        help="Target component metadata to generate.",
    )
    parser.add_argument("--version", default=None, help="Explicit release version.")
    parser.add_argument("--commit-sha", default=None, help="Explicit commit SHA.")
    args = parser.parse_args(argv)

    repo_root = Path(__file__).resolve().parents[1]
    commit_sha = args.commit_sha
    if not commit_sha:
        try:
            commit_sha = git("-C", str(repo_root), "rev-parse", "HEAD")
        except subprocess.CalledProcessError:
            commit_sha = "unknown"

    version = resolve_version(args.version)

    if args.targets:
        component_label = "pwa" if args.component == "all" else args.component
        data = build_metadata(
            component=component_label,
            version=version,
            commit_sha=commit_sha,
        )
        for target in args.targets:
            path = Path(target)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
            print(f"wrote {path}: {json.dumps(data)}")
        return 0

    default_outputs: list[tuple[str, Path]] = []
    if args.component in ("all", "pwa"):
        default_outputs.append(("pwa", repo_root / "frontend" / "public" / "version.json"))
    if args.component in ("all", "api"):
        default_outputs.append(("api", repo_root / "src" / "minime" / "api-version.json"))

    for comp, path in default_outputs:
        data = build_metadata(component=comp, version=version, commit_sha=commit_sha)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
        print(f"wrote {path}: {json.dumps(data)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
