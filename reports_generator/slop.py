"""Catch machine-sounding prose in generated reports and edit it out.

`find_slop` flags named patterns (em dashes, puffery, stock AI words, bold
run-in labels). `unslop` asks the cheap model to rewrite only the flagged
sentences, then keeps the edit only if every heading, URL and number survived,
so a style pass can never change a medical fact. Otherwise the original stays.

Run `python slop.py <report.md>...` to audit files without calling a model.
"""

from __future__ import annotations

import logging
import re
import sys
from collections import Counter
from pathlib import Path
from typing import NamedTuple

logger = logging.getLogger("slop")

# Shared with the generation prompt so the rules and the check never drift.
STYLE_RULES = """\
- Write like a careful science journalist: plain, specific, calm. State findings \
and let the reader judge them.
- No em dashes (—) or double hyphens. Use a comma, parentheses, a colon before a \
list, or a new sentence.
- Do not open paragraphs with a bold label such as `**Gene therapy.**`. Bold is \
only for a gene or drug name on first use, and rarely.
- Do not end sentences with an -ing clause that comments on meaning \
("highlighting…", "underscoring…", "illustrating why…", "reflecting…").
- No puffery or hype: avoid pivotal, groundbreaking, revolutionary, game-changer, \
paradigm shift, landscape, holds promise, paves the way, a beacon of hope, \
testament to, plays a vital/crucial role, indispensable, unprecedented.
- No stock AI words: delve, foster, leverage, utilize, facilitate, robust, \
cutting-edge, multifaceted, intricate, meticulous, paramount, transformative, \
crucial, notably, furthermore, moreover, tapestry, realm.
- No "it's worth noting", "it is important to note", "in conclusion", \
"overall,", or a closing sentence that restates the section.
- Prefer numbers, trial names, phases, dates and sponsors over adjectives: \
report what the source measured instead of calling results "encouraging"."""

_WORDS = (
    "delve", "delves", "foster", "fosters", "leverage", "leverages", "leveraging", "utilize",
    "utilizes", "utilizing", "facilitate", "facilitates", "robust", "cutting-edge", "multifaceted",
    "intricate", "meticulous", "meticulously", "paramount", "transformative", "tapestry", "realm",
    "pivotal", "groundbreaking", "revolutionary", "revolutionize", "game-changer", "game-changing",
    "landscape", "indispensable", "unprecedented", "crucial", "crucially", "notably", "furthermore",
    "moreover", "underscores", "underscoring", "underscore", "showcasing", "showcases",
)
_PHRASES = (
    "paradigm shift", "holds promise", "hold promise", "holds great promise", "pave the way",
    "paves the way", "paving the way", "beacon of hope", "testament to", "plays a vital role",
    "plays a crucial role", "play a vital role", "play a crucial role", "it's worth noting",
    "it is worth noting", "it is important to note", "in conclusion", "a new era", "ushering in",
)

PATTERNS: dict[str, re.Pattern[str]] = {
    "em dash": re.compile(r"—| -- "),
    "bold run-in label": re.compile(r"^\*\*[^*\n]{2,80}[.:]\*\*", re.M),
    "comment -ing clause": re.compile(
        r",\s(?:highlighting|underscoring|illustrating|reflecting|signaling|signalling|"
        r"showcasing|demonstrating the|emphasizing|marking)\b",
        re.I,
    ),
    "stock word": re.compile(r"\b(?:" + "|".join(map(re.escape, _WORDS)) + r")\b", re.I),
    "puffery": re.compile(r"\b(?:" + "|".join(map(re.escape, _PHRASES)) + r")\b", re.I),
}

_LINK = re.compile(r"\]\((\S+?)\)")
_NUMBER = re.compile(r"\d+(?:[.,]\d+)*")


class Hit(NamedTuple):
    pattern: str
    text: str  # the sentence (or line) it sits in


def _prose(markdown: str) -> str:
    """The report body without front matter, link targets and the reference list."""
    if markdown.startswith("---\n"):
        end = markdown.find("\n---\n", 4)
        if end != -1:
            markdown = markdown[end + 5:]
    markdown = re.split(r"^## References\s*$", markdown, maxsplit=1, flags=re.M)[0]
    return _LINK.sub("]()", markdown)


def find_slop(markdown: str) -> list[Hit]:
    hits: list[Hit] = []
    for line in _prose(markdown).splitlines():
        if not line.strip() or line.startswith("#"):
            continue
        for sentence in re.split(r"(?<=[.!?])\s+(?=[A-Z*\[])", line):
            for name, rx in PATTERNS.items():
                if rx.search(sentence):
                    hits.append(Hit(name, sentence.strip()))
    return hits


def facts(markdown: str) -> tuple[list[str], Counter, Counter]:
    """What a style edit must never change: headings, cited URLs, numbers."""
    headings = [ln for ln in markdown.splitlines() if ln.startswith("#")]
    return headings, Counter(_LINK.findall(markdown)), Counter(_NUMBER.findall(markdown))


_SYSTEM = (
    "You are a copy editor for a medical research website. Rewrite ONLY the flagged "
    "sentences of the report so they follow the style rules. Keep every fact, number, "
    "name, markdown link (anchor text and URL) and heading exactly as they are. Do not "
    "add, drop or reorder content. Return the whole report, nothing else.\n\nStyle rules:\n"
    + STYLE_RULES
)


def unslop(markdown: str, client, *, model: str | None = None) -> str:
    """Return `markdown` with flagged sentences rewritten, or unchanged if unsafe."""
    hits = find_slop(markdown)
    if not hits:
        return markdown
    flagged = "\n".join(f"- [{h.pattern}] {h.text}" for h in hits)
    try:
        edited = client.chat(
            [
                {"role": "system", "content": _SYSTEM},
                {"role": "user", "content": f"Flagged sentences:\n{flagged}\n\nReport:\n{markdown}"},
            ],
            model=model,
            temperature=0.2,
        )
    except Exception:  # noqa: BLE001 - a failed style pass must not lose the report
        logger.exception("Slop edit failed, keeping the original")
        return markdown
    edited = edited.strip().removeprefix("```markdown").removeprefix("```").removesuffix("```").strip()
    if facts(edited) != facts(markdown):
        logger.warning("Slop edit changed headings, links or numbers, keeping the original")
        return markdown
    left = find_slop(edited)
    logger.info("Slop edit: %d flagged -> %d left", len(hits), len(left))
    return edited if len(left) < len(hits) else markdown


if __name__ == "__main__":
    total = 0
    for arg in sys.argv[1:]:
        found = find_slop(Path(arg).read_text(encoding="utf-8"))
        total += len(found)
        for h in found:
            print(f"{arg}: [{h.pattern}] {h.text[:140]}")
    print(f"{total} hit(s)")
    sys.exit(1 if total else 0)
