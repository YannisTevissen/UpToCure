#!/usr/bin/env python3
"""Build `src/data/conditions.yaml` from Wikipedia + Wikidata.

For every English report title, this resolves the English Wikipedia article
(following redirects), reads its Wikidata item, and records:

- the common French name (French Wikipedia article title, else the French label),
- Orphanet, OMIM, ICD-10 and MeSH identifiers,
- English and French Wikipedia URLs.

The output is committed and reviewed by hand: rerun this script, then check the
diff before committing. Entries can be pinned with `wikipedia_en` (exact article
title) when the report title does not resolve to the right article.

Usage (from the UpToCure/ folder):
    python scripts/build_conditions.py            # rebuild from reports/en
    python scripts/build_conditions.py --check    # print entries missing data
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from src.parser import list_reports  # noqa: E402

OUT_PATH = ROOT / "src" / "data" / "conditions.yaml"
USER_AGENT = "uptocure-conditions-builder/1.0 (https://uptocure.com)"
WIKIDATA_SPARQL = "https://query.wikidata.org/sparql"

# Report titles whose English Wikipedia article has a different name.
WIKIPEDIA_TITLE_OVERRIDES: dict[str, str] = {
    "Ataxia-Telangiectasia": "Ataxia–telangiectasia",
    "Batten Disease": "Neuronal ceroid lipofuscinosis",
    "Hemophilia": "Haemophilia",
    "Lupus": "Lupus",
    "Leukodystrophies": "Leukodystrophy",
    "Lysosomal Storage Diseases": "Lysosomal storage disease",
    "Progeria": "Progeria",
    "Hutchinson-Gilford Progeria Syndrome": "Progeria",
    "Mucopolysaccharidosis Type I (Hurler Syndrome)": "Mucopolysaccharidosis type I",
    "Mucopolysaccharidosis Type II (Hunter Syndrome)": "Hunter syndrome",
    "Pantothenate Kinase-Associated Neurodegeneration (PKAN)": "Pantothenate kinase-associated neurodegeneration",
    "Kartagener Syndrome": "Primary ciliary dyskinesia",
    "Small Intestinal Bacterial Overgrowth": "Small intestinal bacterial overgrowth",
    "Hyper IgM Syndrome": "Hyper IgM syndrome",
    "MELAS Syndrome": "MELAS syndrome",
}


# Hand-reviewed French names where the Wikipedia article title is not the name
# a French reader would search for, or is broader/narrower than the report.
FR_NAME_OVERRIDES: dict[str, str] = {
    "batten-disease": "Maladie de Batten",
    "digeorge-syndrome": "Syndrome de DiGeorge",
    "familial-mediterranean-fever": "Fièvre méditerranéenne familiale",
    "hutchinson-gilford-progeria-syndrome": "Progéria de Hutchinson-Gilford",
    "kartagener-syndrome": "Syndrome de Kartagener",
    "primary-ciliary-dyskinesia": "Dyskinésie ciliaire primitive",
    "leukodystrophies": "Leucodystrophies",
    "lysosomal-storage-diseases": "Maladies lysosomales",
    "lupus": "Lupus",
    "niemann-pick-disease": "Maladie de Niemann-Pick",
    "mccune-albright-syndrome": "Syndrome de McCune-Albright",
    "mucopolysaccharidosis-type-i-hurler-syndrome": "Mucopolysaccharidose de type I (syndrome de Hurler)",
    "mucopolysaccharidosis-type-ii-hunter-syndrome": "Mucopolysaccharidose de type II (syndrome de Hunter)",
    "pantothenate-kinase-associated-neurodegeneration-pkan": (
        "Neurodégénérescence associée à la pantothénate kinase (PKAN)"
    ),
}

# Reports whose Wikipedia article is a broader or different concept: keep the
# French name only: its identifiers and links would describe the wrong condition.
NO_CODES: set[str] = {"kartagener-syndrome", "pulmonary-arterial-hypertension"}

ICD10_RE = re.compile(r"^[A-Z][0-9]{2}(\.[0-9]{1,2})?$")


def _get_json(url: str, params: dict | None = None) -> dict:
    if params:
        url = f"{url}?{urllib.parse.urlencode(params)}"
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=60) as resp:
        return json.load(resp)


def resolve_qids(titles: list[str]) -> dict[str, tuple[str, str]]:
    """Map Wikipedia title -> (qid, resolved enwiki title)."""
    out: dict[str, tuple[str, str]] = {}
    for i in range(0, len(titles), 40):
        batch = titles[i : i + 40]
        data = _get_json(
            "https://en.wikipedia.org/w/api.php",
            {
                "action": "query",
                "titles": "|".join(batch),
                "redirects": 1,
                "prop": "pageprops",
                "ppprop": "wikibase_item",
                "format": "json",
            },
        )
        query = data.get("query", {})
        mapping = {t: t for t in batch}
        for norm in query.get("normalized", []):
            for k, v in mapping.items():
                if v == norm["from"]:
                    mapping[k] = norm["to"]
        for red in query.get("redirects", []):
            for k, v in mapping.items():
                if v == red["from"]:
                    mapping[k] = red["to"]
        pages = {p["title"]: p for p in query.get("pages", {}).values()}
        for original, final in mapping.items():
            page = pages.get(final)
            qid = (page or {}).get("pageprops", {}).get("wikibase_item")
            if qid:
                out[original] = (qid, final)
        time.sleep(0.5)
    return out


def _sentence_case(title: str) -> str:
    """'Alagille Syndrome' -> 'Alagille syndrome' (Wikipedia titles are case-sensitive)."""
    first, _, rest = title.partition(" ")
    return f"{first} {rest.lower()}" if rest else title


def fetch_properties(qids: list[str]) -> dict[str, dict]:
    values = " ".join(f"wd:{q}" for q in qids)
    query = f"""
    SELECT ?item ?frLabel ?frArticle ?enArticle
           (GROUP_CONCAT(DISTINCT ?orpha; separator="|") AS ?orphas)
           (GROUP_CONCAT(DISTINCT ?omim; separator="|") AS ?omims)
           (GROUP_CONCAT(DISTINCT ?icd10; separator="|") AS ?icd10s)
           (GROUP_CONCAT(DISTINCT ?mesh; separator="|") AS ?meshs)
    WHERE {{
      VALUES ?item {{ {values} }}
      OPTIONAL {{ ?item rdfs:label ?frLabel FILTER(LANG(?frLabel) = "fr") }}
      OPTIONAL {{ ?frArticle schema:about ?item ; schema:isPartOf <https://fr.wikipedia.org/> }}
      OPTIONAL {{ ?enArticle schema:about ?item ; schema:isPartOf <https://en.wikipedia.org/> }}
      OPTIONAL {{ ?item wdt:P1550 ?orpha }}
      OPTIONAL {{ ?item wdt:P492 ?omim }}
      OPTIONAL {{ ?item wdt:P494 ?icd10 }}
      OPTIONAL {{ ?item wdt:P486 ?mesh }}
    }}
    GROUP BY ?item ?frLabel ?frArticle ?enArticle
    """
    data = _get_json(WIKIDATA_SPARQL, {"query": query, "format": "json"})
    out: dict[str, dict] = {}
    for row in data["results"]["bindings"]:
        qid = row["item"]["value"].rsplit("/", 1)[-1]
        out[qid] = {k: v["value"] for k, v in row.items()}
    return out


def _split(value: str | None, limit: int = 3) -> list[str]:
    return sorted({v for v in (value or "").split("|") if v})[:limit]


def _fr_name(row: dict) -> str | None:
    article = row.get("frArticle")
    if article:
        title = urllib.parse.unquote(article.rsplit("/", 1)[-1]).replace("_", " ")
        # Drop disambiguation suffixes like "Lupus (maladie)".
        if title.endswith(")") and " (" in title:
            title = title[: title.rfind(" (")]
        return title[:1].upper() + title[1:]
    label = row.get("frLabel")
    return label[:1].upper() + label[1:] if label else None


def build(reports_dir: Path) -> dict:
    reports = list_reports(str(reports_dir), "en")
    titles = {r.slug: r.title for r in reports}
    wiki_titles = {slug: WIKIPEDIA_TITLE_OVERRIDES.get(title, title) for slug, title in titles.items()}
    qids = resolve_qids(sorted(set(wiki_titles.values())))
    retry = {t: _sentence_case(t) for t in wiki_titles.values() if t not in qids and _sentence_case(t) != t}
    retried = resolve_qids(sorted(set(retry.values())))
    for original, variant in retry.items():
        if variant in retried:
            qids[original] = retried[variant]
    props = fetch_properties(sorted({q for q, _ in qids.values()}))

    conditions: dict[str, dict] = {}
    for slug, title in sorted(titles.items()):
        entry: dict = {"name_en": title}
        resolved = qids.get(wiki_titles[slug])
        if resolved:
            qid, _ = resolved
            row = props.get(qid, {})
            entry["wikidata"] = qid
            if name_fr := _fr_name(row):
                entry["name_fr"] = name_fr.replace("–", "-")
            for key, field in (("orphanet", "orphas"), ("omim", "omims"), ("icd10", "icd10s"), ("mesh", "meshs")):
                if slug in NO_CODES:
                    break
                values = _split(row.get(field))
                if key == "icd10":
                    values = [v for v in values if ICD10_RE.match(v)]
                if values:
                    entry[key] = values
            if row.get("enArticle"):
                entry["wikipedia_en"] = urllib.parse.unquote(row["enArticle"])
            if row.get("frArticle"):
                entry["wikipedia_fr"] = urllib.parse.unquote(row["frArticle"])
        if slug in NO_CODES:
            entry = {k: v for k, v in entry.items() if k in ("name_en", "name_fr")}
        if slug in FR_NAME_OVERRIDES:
            entry["name_fr"] = FR_NAME_OVERRIDES[slug]
        conditions[slug] = entry
    return conditions


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--reports-dir", default=str(ROOT / "reports"))
    ap.add_argument("--check", action="store_true")
    args = ap.parse_args()

    conditions = build(Path(args.reports_dir))
    if args.check:
        for slug, entry in conditions.items():
            if "name_fr" not in entry or "orphanet" not in entry:
                print(slug, entry)
        return
    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    header = (
        "# Generated by scripts/build_conditions.py from Wikipedia + Wikidata, then reviewed by hand.\n"
        "# Keyed by report slug. name_fr is the common French name used for FR titles.\n"
    )
    OUT_PATH.write_text(
        header + yaml.safe_dump(conditions, sort_keys=False, allow_unicode=True),
        encoding="utf-8",
    )
    print(f"Wrote {len(conditions)} conditions to {OUT_PATH}")


if __name__ == "__main__":
    main()
