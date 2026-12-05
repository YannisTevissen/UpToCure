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


def test_translation_with_english_left_in_is_redone(tmp_path):
    root = _catalog(tmp_path)
    leaky = ("The gene therapy program has completed mouse studies and the vector was refined "
             "with the FDA, which is the next step of the work.")
    _write(root / "fr" / "B.md", "2026-11-02", "translated_with: gpt-6-luna\n")
    path = root / "fr" / "B.md"
    path.write_text(path.read_text(encoding="utf-8") + leaky + "\n", encoding="utf-8")
    pairs = refresh.select_translations(["B"], root, ["fr"], current_model="gpt-6-luna")
    assert pairs == [("B", "fr")]

    # Already re-translated with the check: a leftover is not retried every night.
    _write(path, "2026-11-02", "translated_with: gpt-6-luna\nuntranslated_lines: 1\n")
    path.write_text(path.read_text(encoding="utf-8") + leaky + "\n", encoding="utf-8")
    assert refresh.select_translations(["B"], root, ["fr"], current_model="gpt-6-luna") == []


def test_translate_lines_drops_echo_and_retries_english():
    from llm import LLMClient

    english = "The trial enrolled six children and the results of the study were reported with the FDA."
    replies = iter([
        f"{english} Translation: L'essai a inclus six enfants.",  # echo: keep the French part
        english,                                                   # untranslated: retried
        "Les résultats ont été transmis à la FDA.",
    ])
    client = LLMClient.__new__(LLMClient)
    client.translate = lambda text, src, tgt: next(replies)
    out = client.translate_lines([english], "English", "French", batch_size=1)
    assert out == ["L'essai a inclus six enfants."]
    out = client.translate_lines([english], "English", "French", batch_size=1)
    assert out == ["Les résultats ont été transmis à la FDA."]


def test_section_headings_come_from_the_shared_table():
    assert translator.section_heading("Clinical Trials and Experimental Approaches", "fr") == (
        "Essais cliniques et approches expérimentales"
    )
    assert translator.section_heading("Scope of Recent Research (2021–present)", "zh") == "近期研究范围（2021年至今）"
    assert translator.section_heading("Gene therapy", "fr") is None


def test_unknown_section_heading_goes_to_the_model():
    class FakeClient:
        config = SimpleNamespace(translation_model="gpt-6-luna")

        def translate(self, text, src, tgt):
            return f"[{tgt}] {text}"

    body = "## Outlook and Future Directions\n\n## Patient Registries\n\n### Gene therapy\n"
    out = translator._translate_headings(body, "en", "fr", FakeClient())
    assert "## Perspectives et orientations futures" in out
    assert "## [French] Patient Registries" in out
    assert "### Gene therapy" in out  # ### lines are translated with the body, not here
