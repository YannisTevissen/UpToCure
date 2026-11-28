"""Reviewed per-disease reference data (French names, medical codes, links).

Built by `scripts/build_conditions.py` from Wikipedia + Wikidata and keyed by
report slug. Every lookup is optional: a report without an entry renders as
before.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

import yaml

DATA_PATH = Path(__file__).resolve().parent / "data" / "conditions.yaml"

# schema.org MedicalCode.codingSystem values.
CODING_SYSTEMS = {
    "orphanet": "ORPHANET",
    "omim": "OMIM",
    "icd10": "ICD-10",
    "mesh": "MeSH",
}


@lru_cache(maxsize=1)
def _load() -> dict[str, dict]:
    if not DATA_PATH.exists():
        return {}
    data = yaml.safe_load(DATA_PATH.read_text(encoding="utf-8")) or {}
    return data if isinstance(data, dict) else {}


def get(slug: str) -> dict:
    return _load().get(slug, {})


def localized_name(slug: str, lang: str) -> str | None:
    """Common name for the condition in `lang`, if reviewed data has one."""
    return get(slug).get(f"name_{lang}")


def medical_codes(slug: str) -> list[dict]:
    entry = get(slug)
    codes = []
    for key, system in CODING_SYSTEMS.items():
        for value in entry.get(key) or []:
            codes.append({"@type": "MedicalCode", "codeValue": str(value), "codingSystem": system})
    return codes


def same_as(slug: str) -> list[str]:
    entry = get(slug)
    links = []
    if entry.get("wikidata"):
        links.append(f"https://www.wikidata.org/wiki/{entry['wikidata']}")
    for key in ("wikipedia_en", "wikipedia_fr"):
        if entry.get(key):
            links.append(entry[key])
    for value in entry.get("orphanet") or []:
        links.append(f"https://www.orpha.net/en/disease/detail/{value}")
    return links
