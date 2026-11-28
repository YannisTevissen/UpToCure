"""Translation selection in the refresh job, and the model stamp it relies on."""

from pathlib import Path
from types import SimpleNamespace

import refresh
import translator


def _write(path: Path, date: str, extra: str = "") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"---\ntitle: X\ndate: '{date}'\n{extra}---\n\n# X\n\nBody.\n", encoding="utf-8")


def _catalog(tmp_path: Path) -> Path:
    root = tmp_path / "reports"
    for name in ("A", "B", "C"):
        _write(root / "en" / f"{name}.md", "2026-11-01")
    _write(root / "fr" / "A.md", "2026-11-02")                                    # old model (no stamp)
    _write(root / "fr" / "B.md", "2026-11-02", "translated_with: gpt-6-luna\n")   # current model
    _write(root / "fr" / "C.md", "2026-10-01", "translated_with: gpt-6-luna\n")   # older than EN
    return root


def test_missing_and_stale_come_before_model_upgrades(tmp_path):
    root = _catalog(tmp_path)
    pairs = refresh.select_translations(
        ["A", "B", "C"], root, ["fr", "zh"], current_model="gpt-6-luna", max_retranslations=10,
    )
    # Stale FR C and all three missing ZH first; then FR A, made by an older model.
    assert pairs == [("A", "zh"), ("B", "zh"), ("C", "fr"), ("C", "zh"), ("A", "fr")]


def test_model_upgrades_are_capped(tmp_path):
    root = _catalog(tmp_path)
    pairs = refresh.select_translations(
        ["A", "B", "C"], root, ["fr"], current_model="gpt-6-luna", max_retranslations=0,
    )
    assert pairs == [("C", "fr")]


def test_without_current_model_only_missing_or_stale(tmp_path):
    root = _catalog(tmp_path)
    assert refresh.select_translations(["A", "B", "C"], root, ["fr"]) == [("C", "fr")]


def test_translator_stamps_the_model(monkeypatch):
    class FakeClient:
        config = SimpleNamespace(translation_model="gpt-6-luna")

        def translate_lines(self, lines, src, tgt):
            return list(lines)

        def translate(self, text, src, tgt):
            return text

    out = translator.translate_markdown_llm(
        "---\ntitle: Pompe Disease\nsummary: Recent research efforts aimed at curing Pompe Disease.\n---\n\n"
        "# Pompe Disease\n\n## References\n",
        "en", "zh", FakeClient(),
    )
    assert "translated_with: gpt-6-luna" in out
    assert "title: 庞贝病" in out
    assert "summary:" not in out          # template summary dropped
    assert "## 参考文献" in out
    assert refresh.TRANSLATED_WITH_RE.search(out).group(1) == "gpt-6-luna"
