"""Forgiving report search, shared by /search and the home page's search box.

Visitors type names with typos ("Leurodistrophir"), extra spaces ("supra
nucléaire"), no accents, abbreviations ("PSP", "SMA"), other languages, or a
gene ("myo7a"). Plain substring matching found nothing for 11 of the first 17
terms people typed (GA, 2026-12-05). This module scores each report against
the query on:

- its names in every site language (src/data/conditions.yaml) and its title,
- abbreviations built from the English name (Progressive Supranuclear Palsy ->
  PSP) or written in it ("(PKAN)"), plus src/data/search_aliases.yaml,
- gene-like words in the report itself (CFTR, MYO7A, SMN1),
- and, weakly, any mention of the query in the report text.
"""

from __future__ import annotations

import difflib
import re
import unicodedata
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

import yaml
from bs4 import BeautifulSoup

from src import conditions

ALIASES_PATH = Path(__file__).resolve().parent / "data" / "search_aliases.yaml"

# Words too common in disease names to identify one.
STOPWORDS = {
    "disease", "diseases", "syndrome", "syndromes", "disorder", "deficiency", "type", "the", "of", "and", "with",
    "maladie", "maladies", "de", "du", "des", "la", "le", "les", "d", "l", "a", "en", "et",
    "病", "症", "综合征",
}
ACRONYM_SKIP = {"of", "with", "and", "the", "type", "de", "du", "des", "la", "le"}

STRONG = 50  # shown as results
MENTION = 30  # shown as "also mentioned in"


def normalize(text: str) -> str:
    """Lowercase, strip accents, turn punctuation into spaces: "Behçet’s" -> "behcet s"."""
    text = unicodedata.normalize("NFKD", text or "")
    text = "".join(c for c in text if not unicodedata.combining(c))
    text = text.lower().replace("’", "'").replace("'", " ")
    return re.sub(r"[^\w]+", " ", text, flags=re.UNICODE).strip()


def fold(token: str) -> str:
    """Ignore a plural "s" when comparing words: leucodystrophies ~ leucodystrophie."""
    return token[:-1] if len(token) > 4 and token.endswith("s") else token


def folded(text: str) -> str:
    return " ".join(fold(t) for t in normalize(text).split())


def acronyms(name: str) -> set[str]:
    """PSP from "Progressive Supranuclear Palsy", PKAN from "... (PKAN)"."""
    found = {m.lower() for m in re.findall(r"\(([A-Za-z0-9-]{2,10})\)", name)}
    base = re.sub(r"\(.*?\)", " ", name)
    words = [w for w in re.split(r"[\s\-–]+", base) if w and w.lower() not in ACRONYM_SKIP]
    if len(words) >= 3:
        found.add("".join(w[0] for w in words).lower())
    return found


@lru_cache(maxsize=1)
def _aliases() -> dict[str, list[str]]:
    if not ALIASES_PATH.exists():
        return {}
    data = yaml.safe_load(ALIASES_PATH.read_text(encoding="utf-8")) or {}
    return {k: [str(a) for a in (v or [])] for k, v in data.items() if isinstance(v, list)}


GENE_RE = re.compile(r"\b[A-Z][A-Z0-9]{1,7}[0-9][A-Z0-9]{0,3}\b|\b[A-Z]{3,6}\b")


@dataclass
class Entry:
    slug: str
    names: list[str]  # every name, normalized
    name_tokens: set[str]
    aliases: set[str]  # normalized abbreviations and synonyms
    genes: set[str]  # lowercased gene-like words found in the report
    text: str = field(repr=False)  # normalized report text


@lru_cache(maxsize=1024)
def _entry(slug: str, title: str, date: str, html: str) -> Entry:
    info = conditions.get(slug)
    english = info.get("name_en") or slug.replace("-", " ")
    raw_names = [title, slug.replace("-", " ")] + [info[k] for k in ("name_en", "name_fr", "name_zh") if info.get(k)]
    names = sorted({folded(n) for n in raw_names if n})
    name_tokens = {t for n in names for t in n.split() if t not in STOPWORDS}
    # Abbreviations come from the English name only: initials of a French
    # name ("Syndrome de McCune-Albright" -> SMA) would collide with real ones.
    aliases = acronyms(english)
    for n in raw_names:
        aliases |= {m.lower() for m in re.findall(r"\(([A-Za-z0-9-]{2,10})\)", n)}
    aliases |= {normalize(a) for a in _aliases().get(slug, [])}
    plain = BeautifulSoup(html or "", "html.parser").get_text(" ")
    genes = {g.lower() for g in GENE_RE.findall(plain) if any(ch.isdigit() for ch in g) or len(g) >= 4}
    return Entry(slug=slug, names=names, name_tokens=name_tokens, aliases=aliases, genes=genes, text=normalize(plain))


def _token_similarity(q: str, candidates: set[str]) -> float:
    best = 0.0
    for c in candidates:
        if q == c or (len(q) >= 3 and c.startswith(q)):
            return 1.0
        if len(q) >= 4 and len(c) >= 4:
            best = max(best, difflib.SequenceMatcher(None, q, c).ratio())
    return best


def _strong(token: str, similarity: float) -> bool:
    """A word that names the disease, allowing more typos in longer words."""
    if len(token) < 4:
        return False
    return similarity >= (0.78 if len(token) >= 10 else 0.8 if len(token) >= 5 else 0.85)


def score(query: str, entry: Entry) -> tuple[int, str]:
    """(score 0-100, what matched) for one report."""
    qn = folded(query)
    qc = qn.replace(" ", "")
    if not qc:
        return 0, ""
    best, how = 0, ""

    def take(value: float, reason: str):
        nonlocal best, how
        if value > best:
            best, how = int(value), reason

    for name in entry.names:
        nc = name.replace(" ", "")
        if qc == nc:
            take(100, "name")
        elif len(qc) >= 4 and qc in nc:
            take(85, "name")
        elif len(qc) == 3 and any(t.startswith(qc) for t in name.split()):
            take(80, "name")
        elif len(qc) >= 5:
            ratio = difflib.SequenceMatcher(None, qc, nc).ratio()
            if ratio >= 0.8:
                take(55 + 150 * (ratio - 0.8), "similar name")
    if qn in entry.aliases or qc in entry.aliases:
        take(95, "abbreviation")

    q_tokens = [t for t in qn.split() if t not in STOPWORDS]
    if q_tokens:
        sims = [_token_similarity(t, entry.name_tokens) for t in q_tokens]
        strong = [t for t, s in zip(q_tokens, sims, strict=True) if _strong(t, s)]
        if strong:
            coverage = sum(s if s >= 0.75 else 0 for s in sims) / len(q_tokens)
            take(50 + 30 * coverage, "name")
        if any(t in entry.aliases for t in q_tokens):
            take(70, "abbreviation")
        genes = [t for t in q_tokens if t in entry.genes]
        if genes and (len(genes[0]) >= 3):
            take(60, "gene")
    if len(qn) >= 4 and re.search(rf"\b{re.escape(normalize(query))}\b", entry.text):
        take(MENTION + 5, "mention")
    return best, how


def closeness(query: str, entry: Entry) -> float:
    qc = folded(query).replace(" ", "")
    return max((difflib.SequenceMatcher(None, qc, n.replace(" ", "")).ratio() for n in entry.names), default=0.0)


def search(query: str, reports, limit: int = 20) -> dict:
    """{"results": [(report, score, how)], "mentions": [...], "strong": bool}."""
    scored = []
    for r in reports:
        entry = _entry(r.slug, r.title, r.date_iso, r.content)
        s, how = score(query, entry)
        if s >= MENTION:
            scored.append((r, s, how, closeness(query, entry)))
    # Ties go to the report whose whole name is closest to the whole query, so
    # "leurodistrophir" ranks Leukodystrophies above Metachromatic Leukodystrophy.
    scored.sort(key=lambda x: (-x[1], -x[3], x[0].title.lower()))
    scored = [x[:3] for x in scored]
    results = [x for x in scored if x[1] >= STRONG][:limit]
    mentions = [x for x in scored if x[1] < STRONG][:8]
    return {"results": results, "mentions": mentions, "strong": bool(results) and results[0][1] >= 80}
