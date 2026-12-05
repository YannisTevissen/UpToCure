"""The content directory keeps every report version in its own git history."""

import subprocess

import refresh


def _log(root):
    out = subprocess.run(["git", "-C", str(root), "log", "--format=%s"], capture_output=True, text=True, check=False)
    return out.stdout.splitlines()


def test_snapshots_keep_each_version(tmp_path):
    root = tmp_path / "reports"
    (root / "en").mkdir(parents=True)
    (root / ".state" / "og-cache").mkdir(parents=True)
    (root / ".state" / "og-cache" / "card.png").write_bytes(b"png")
    report = root / "en" / "Pompe Disease.md"

    report.write_text("v1", encoding="utf-8")
    first = refresh.snapshot_versions(root, "first")
    report.write_text("v2", encoding="utf-8")
    second = refresh.snapshot_versions(root, "second")

    assert first and second and first != second
    assert _log(root) == ["second", "first"]
    old = subprocess.run(["git", "-C", str(root), "show", f"{first}:en/Pompe Disease.md"],
                         capture_output=True, text=True, check=False).stdout
    assert old == "v1"
    tracked = subprocess.run(["git", "-C", str(root), "ls-files"], capture_output=True, text=True, check=False).stdout
    assert "og-cache" not in tracked  # rendered social cards are not content


def test_no_commit_when_nothing_changed(tmp_path):
    root = tmp_path / "reports"
    (root / "en").mkdir(parents=True)
    (root / "en" / "X.md").write_text("same", encoding="utf-8")
    assert refresh.snapshot_versions(root, "first")
    assert refresh.snapshot_versions(root, "again") is None
    assert _log(root) == ["first"]


def test_can_be_disabled(tmp_path, monkeypatch):
    monkeypatch.setenv("UPTOCURE_VERSION_HISTORY", "0")
    root = tmp_path / "reports"
    (root / "en").mkdir(parents=True)
    (root / "en" / "X.md").write_text("x", encoding="utf-8")
    assert refresh.snapshot_versions(root, "first") is None
    assert not (root / ".git").exists()
