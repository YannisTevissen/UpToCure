#!/usr/bin/env python3
"""Build `src/data/conditions.yaml` from Wikipedia + Wikidata.

For every English report title, this resolves the English Wikipedia article
(following redirects), reads its Wikidata item, and records:

- the common French name (French Wikipedia article title, else the French label),
- the Simplified Chinese name (Wikidata zh-hans label, else zh-cn, else zh),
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
import urllib.error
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

# Simplified Chinese names, written by hand in mainland usage (综合征, not the
# Taiwanese 症候群). Wikidata's Chinese labels are often Traditional, so they are
# only a fallback. Eponyms stay in Latin script where Chinese medical writing
# usually keeps them ("Alagille综合征"). To be reviewed by a native speaker.
ZH_NAME_OVERRIDES: dict[str, str] = {
    "achondroplasia": "软骨发育不全",
    "acromegaly": "肢端肥大症",
    "acute-intermittent-porphyria": "急性间歇性卟啉病",
    "adrenoleukodystrophy": "肾上腺脑白质营养不良",
    "alagille-syndrome": "Alagille综合征",
    "alkaptonuria": "尿黑酸尿症",
    "alpha-1-antitrypsin-deficiency": "α1-抗胰蛋白酶缺乏症",
    "alstrom-syndrome": "Alström综合征",
    "amyloidosis": "淀粉样变性",
    "amyotrophic-lateral-sclerosis": "肌萎缩侧索硬化",
    "angelman-syndrome": "天使综合征",
    "ataxia-telangiectasia": "共济失调-毛细血管扩张症",
    "bardet-biedl-syndrome": "Bardet-Biedl综合征",
    "batten-disease": "巴滕病",
    "behcet-s-disease": "白塞病",
    "cadasil": "CADASIL",
    "charge-syndrome": "CHARGE综合征",
    "canavan-disease": "Canavan病",
    "castleman-disease": "Castleman病",
    "charcot-marie-tooth-disease": "腓骨肌萎缩症",
    "chronic-granulomatous-disease": "慢性肉芽肿病",
    "cockayne-syndrome": "Cockayne综合征",
    "cornelia-de-lange-syndrome": "Cornelia de Lange综合征",
    "creutzfeldt-jakob-disease": "克雅病",
    "cystic-fibrosis": "囊性纤维化",
    "digeorge-syndrome": "DiGeorge综合征",
    "dravet-syndrome": "Dravet综合征",
    "duchenne-muscular-dystrophy": "杜氏肌营养不良",
    "ehlers-danlos-syndrome": "Ehlers-Danlos综合征",
    "eosinophilic-granulomatosis-with-polyangiitis": "嗜酸性肉芽肿性多血管炎",
    "epidermolysis-bullosa": "大疱性表皮松解症",
    "fabry-disease": "法布雷病",
    "familial-mediterranean-fever": "家族性地中海热",
    "fanconi-anemia": "范可尼贫血",
    "fibrodysplasia-ossificans-progressiva": "进行性骨化性纤维发育不良",
    "fragile-x-syndrome": "脆性X综合征",
    "friedreich-s-ataxia": "弗里德赖希共济失调",
    "galactosemia": "半乳糖血症",
    "gaucher-disease": "戈谢病",
    "hemophilia": "血友病",
    "hereditary-hemorrhagic-telangiectasia": "遗传性出血性毛细血管扩张症",
    "hereditary-spastic-paraplegia": "遗传性痉挛性截瘫",
    "huntington-s-disease": "亨廷顿病",
    "hutchinson-gilford-progeria-syndrome": "哈钦森-吉尔福德早衰综合征",
    "hyper-igm-syndrome": "高IgM综合征",
    "hypophosphatasia": "低磷酸酯酶症",
    "joubert-syndrome": "Joubert综合征",
    "kartagener-syndrome": "Kartagener综合征",
    "kawasaki-disease": "川崎病",
    "kleine-levin-syndrome": "Kleine-Levin综合征",
    "krabbe-disease": "Krabbe病",
    "langerhans-cell-histiocytosis": "朗格汉斯细胞组织细胞增生症",
    "leber-congenital-amaurosis": "莱伯先天性黑矇",
    "leigh-syndrome": "Leigh综合征",
    "lesch-nyhan-syndrome": "Lesch-Nyhan综合征",
    "leukodystrophies": "脑白质营养不良",
    "li-fraumeni-syndrome": "Li-Fraumeni综合征",
    "loeys-dietz-syndrome": "Loeys-Dietz综合征",
    "lupus": "狼疮",
    "lysosomal-storage-diseases": "溶酶体贮积症",
    "melas-syndrome": "MELAS综合征",
    "macrophagic-myofasciitis": "巨噬细胞性肌筋膜炎",
    "maple-syrup-urine-disease": "枫糖尿症",
    "marfan-syndrome": "马方综合征",
    "mccune-albright-syndrome": "McCune-Albright综合征",
    "menkes-disease": "Menkes病",
    "metachromatic-leukodystrophy": "异染性脑白质营养不良",
    "moyamoya-disease": "烟雾病",
    "mucopolysaccharidosis-type-i-hurler-syndrome": "黏多糖贮积症I型（Hurler综合征）",
    "mucopolysaccharidosis-type-ii-hunter-syndrome": "黏多糖贮积症II型（Hunter综合征）",
    "multiple-sclerosis": "多发性硬化",
    "multiple-system-atrophy": "多系统萎缩",
    "myasthenia-gravis": "重症肌无力",
    "narcolepsy": "发作性睡病",
    "neurofibromatosis-type-1": "1型神经纤维瘤病",
    "neuromyelitis-optica": "视神经脊髓炎",
    "niemann-pick-disease": "尼曼-匹克病",
    "noonan-syndrome": "努南综合征",
    "osteogenesis-imperfecta": "成骨不全",
    "pantothenate-kinase-associated-neurodegeneration-pkan": "泛酸激酶相关神经变性（PKAN）",
    "paroxysmal-nocturnal-hemoglobinuria": "阵发性睡眠性血红蛋白尿症",
    "phenylketonuria": "苯丙酮尿症",
    "pompe-disease": "庞贝病",
    "prader-willi-syndrome": "普拉德-威利综合征",
    "primary-ciliary-dyskinesia": "原发性纤毛运动障碍",
    "progeria": "早衰症",
    "progressive-supranuclear-palsy": "进行性核上性麻痹",
    "pulmonary-arterial-hypertension": "肺动脉高压",
    "rett-syndrome": "Rett综合征",
    "sandhoff-disease": "Sandhoff病",
    "sarcoidosis": "结节病",
    "sickle-cell-disease": "镰状细胞病",
    "sjogren-s-syndrome": "干燥综合征",
    "small-intestinal-bacterial-overgrowth": "小肠细菌过度生长",
    "spinal-muscular-atrophy": "脊髓性肌萎缩症",
    "systemic-sclerosis": "系统性硬化症",
    "tay-sachs-disease": "Tay-Sachs病",
    "thrombotic-thrombocytopenic-purpura": "血栓性血小板减少性紫癜",
    "tourette-syndrome": "抽动秽语综合征",
    "treacher-collins-syndrome": "Treacher Collins综合征",
    "tuberous-sclerosis-complex": "结节性硬化症",
    "turner-syndrome": "特纳综合征",
    "usher-syndrome": "Usher综合征",
    "von-hippel-lindau-disease": "希佩尔-林道病",
    "von-willebrand-disease": "血管性血友病",
    "williams-syndrome": "威廉斯综合征",
    "wilson-disease": "肝豆状核变性（威尔逊病）",
    "wiskott-aldrich-syndrome": "Wiskott-Aldrich综合征",
    "wolfram-syndrome": "Wolfram综合征",
    "x-linked-agammaglobulinemia": "X连锁无丙种球蛋白血症",
    "zellweger-syndrome": "Zellweger综合征",
}

# Reports whose Wikipedia article is a broader or different concept: keep the
# French name only: its identifiers and links would describe the wrong condition.
NO_CODES: set[str] = {"kartagener-syndrome", "pulmonary-arterial-hypertension"}

ICD10_RE = re.compile(r"^[A-Z][0-9]{2}(\.[0-9]{1,2})?$")


def _get_json(url: str, params: dict | None = None, *, post: bool = False, attempts: int = 5) -> dict:
    """GET (or form POST) returning JSON, backing off on HTTP 429/503."""
    data = None
    if params and post:
        data = urllib.parse.urlencode(params).encode()
    elif params:
        url = f"{url}?{urllib.parse.urlencode(params)}"
    for attempt in range(attempts):
        req = urllib.request.Request(
            url, data=data, headers={"User-Agent": USER_AGENT, "Accept": "application/json"}
        )
        try:
            with urllib.request.urlopen(req, timeout=90) as resp:
                return json.load(resp)
        except urllib.error.HTTPError as exc:
            if exc.code not in (429, 503) or attempt == attempts - 1:
                raise
            wait = int(exc.headers.get("Retry-After") or 0) or 10 * (attempt + 1)
            print(f"HTTP {exc.code}, retrying in {wait}s", file=sys.stderr)
            time.sleep(wait)
    raise RuntimeError("unreachable")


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
    SELECT ?item ?frLabel ?frArticle ?enArticle ?zhHansLabel ?zhCnLabel ?zhLabel
           (GROUP_CONCAT(DISTINCT ?orpha; separator="|") AS ?orphas)
           (GROUP_CONCAT(DISTINCT ?omim; separator="|") AS ?omims)
           (GROUP_CONCAT(DISTINCT ?icd10; separator="|") AS ?icd10s)
           (GROUP_CONCAT(DISTINCT ?mesh; separator="|") AS ?meshs)
    WHERE {{
      VALUES ?item {{ {values} }}
      OPTIONAL {{ ?item rdfs:label ?frLabel FILTER(LANG(?frLabel) = "fr") }}
      OPTIONAL {{ ?item rdfs:label ?zhHansLabel FILTER(LANG(?zhHansLabel) = "zh-hans") }}
      OPTIONAL {{ ?item rdfs:label ?zhCnLabel FILTER(LANG(?zhCnLabel) = "zh-cn") }}
      OPTIONAL {{ ?item rdfs:label ?zhLabel FILTER(LANG(?zhLabel) = "zh") }}
      OPTIONAL {{ ?frArticle schema:about ?item ; schema:isPartOf <https://fr.wikipedia.org/> }}
      OPTIONAL {{ ?enArticle schema:about ?item ; schema:isPartOf <https://en.wikipedia.org/> }}
      OPTIONAL {{ ?item wdt:P1550 ?orpha }}
      OPTIONAL {{ ?item wdt:P492 ?omim }}
      OPTIONAL {{ ?item wdt:P494 ?icd10 }}
      OPTIONAL {{ ?item wdt:P486 ?mesh }}
    }}
    GROUP BY ?item ?frLabel ?frArticle ?enArticle ?zhHansLabel ?zhCnLabel ?zhLabel
    """
    data = _get_json(WIKIDATA_SPARQL, {"query": query, "format": "json"}, post=True)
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
            # Simplified Chinese label: zh-hans, then zh-cn, then plain zh.
            name_zh = row.get("zhHansLabel") or row.get("zhCnLabel") or row.get("zhLabel")
            if name_zh:
                entry["name_zh"] = name_zh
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
            entry = {k: v for k, v in entry.items() if k in ("name_en", "name_fr", "name_zh")}
        if slug in FR_NAME_OVERRIDES:
            entry["name_fr"] = FR_NAME_OVERRIDES[slug]
        if slug in ZH_NAME_OVERRIDES:
            entry["name_zh"] = ZH_NAME_OVERRIDES[slug]
        elif slug in NO_CODES:
            entry.pop("name_zh", None)  # the label belongs to the broader concept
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
