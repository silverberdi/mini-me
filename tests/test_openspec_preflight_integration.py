from pathlib import Path

from minime.adapters.openspec import OpenSpecAdapter


def test_official_cli_preflight_creates_scaffold_and_is_idempotent(tmp_path: Path):
    (tmp_path / "openspec").mkdir()
    (tmp_path / "openspec" / "config.yaml").write_text("schema: spec-driven\n")
    adapter = OpenSpecAdapter()

    first = adapter.prepare_change("integration-change", tmp_path)
    change_dir = tmp_path / "openspec" / "changes" / "integration-change"
    assert first["status"] == "CREATED"
    assert (change_dir / ".openspec.yaml").is_file()
    before = {path.relative_to(change_dir).as_posix(): path.read_bytes() for path in change_dir.rglob("*") if path.is_file()}

    second = adapter.prepare_change("integration-change", tmp_path)
    after = {path.relative_to(change_dir).as_posix(): path.read_bytes() for path in change_dir.rglob("*") if path.is_file()}
    assert second["status"] == "EXISTS"
    assert after == before
