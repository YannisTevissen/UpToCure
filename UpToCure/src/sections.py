"""Fixed report section headings: recognise them in any language, render them in one.

The table lives in data/section_headings.yaml. A heading matches whichever
language it was written in, so a French page whose translator left
"Major Breakthroughs and Emerging Therapies" in English still renders
"Avancées majeures et thérapies émergentes", and every language shares the
same anchor id (#breakthroughs).
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import yaml

DATA_PATH = Path(__file__).resolve().parent / "data" / "section_headings.yaml"


@dataclass(frozen=True)
class Section:
    id: str
    names: dict[str, str]  # language -> heading template ({start} = window start year)


def normalize(text: str) -> str:
    """Fold the variants translators and models produce: quotes, dashes, case, spacing."""
    text = unicodedata.normalize("NFKC", text)
    text = text.replace("’", "'").replace("‘", "'")
    text = re.sub(r"[\-\u2010-\u2015\u2212]", "–", text)  # every dash to an en dash
    text = re.sub(r"\s+", " ", text).strip().rstrip(".:：。").strip()
    return text.casefold()


def _pattern(template: str) -> re.Pattern:
    parts = normalize(template).split("{start}")
    body = r"(\d{4})".join(re.escape(part) for part in parts)
    return re.compile(rf"^{body}$")


@lru_cache(maxsize=1)
def _table() -> tuple[tuple[Section, tuple[tuple[re.Pattern, str], ...]], ...]:
    if not DATA_PATH.exists():
        return ()
    data = yaml.safe_load(DATA_PATH.read_text(encoding="utf-8")) or {}
    rows = []
    for entry in data.get("sections") or []:
        names = {k: str(v) for k, v in entry.items() if k != "id"}
        section = Section(id=str(entry["id"]), names=names)
        rows.append((section, tuple((_pattern(t), lang) for lang, t in names.items())))
    return tuple(rows)


def match(heading: str) -> tuple[Section, str | None] | None:
    """The section a heading names, in any language, with its year if it has one."""
    key = normalize(heading)
    for section, patterns in _table():
        for pattern, _lang in patterns:
            found = pattern.match(key)
            if found:
                return section, (found.group(1) if found.groups() else None)
    return None


def localize(heading: str, language: str) -> str | None:
    """`heading` rendered in `language`, or None when it is not a fixed section."""
    found = match(heading)
    if not found:
        return None
    section, start = found
    template = section.names.get(language) or section.names.get("en")
    if template is None:
        return None
    if "{start}" in template:
        if start is None:
            return None
        template = template.replace("{start}", start)
    return template


def section_id(heading: str) -> str | None:
    found = match(heading)
    return found[0].id if found else None
