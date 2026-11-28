"""Checks for the 2026-11 SEO and quality pass (one H1, real descriptions, redirects...)."""

import json
import re

import pytest

EN_CF = """---
title: Cystic Fibrosis
date: '2026-11-13'
first_published: '2026-08-08'
summary: Recent research efforts aimed at curing Cystic Fibrosis.
model: gpt-5.6-terra
---

# Cystic Fibrosis

## Overview

Cystic fibrosis (CF) is an inherited, progressive disease caused by harmful variants in the CFTR gene. CFTR normally helps move chloride and water across cell surfaces, and when it does not work mucus becomes thick.

## Major Breakthroughs

Triple combination modulators changed outcomes ([PubMed](https://pubmed.ncbi.nlm.nih.gov/1/)).

## Outlook

More to come.

## References

- [Paper one](https://pubmed.ncbi.nlm.nih.gov/1/) — Smith, 2025.
- [Paper two](https://pubmed.ncbi.nlm.nih.gov/2/) — Doe, 2026.
- [Paper one again](https://pubmed.ncbi.nlm.nih.gov/1) — Smith, 2025.
"""

FR_CF = """---
title: Fibrose kystique
date: '2026-11-13'
summary: Des efforts de recherche récents visant à guérir la mucoviscidose.
---

# Fibrose kystique

## Aperçu

La mucoviscidose est une maladie héréditaire et progressive causée par des variants du gène CFTR, qui épaissit le mucus dans les poumons et le pancréas.

## Perspectives

À suivre.

## References

- [Article](https://pubmed.ncbi.nlm.nih.gov/1/) — Smith, 2025.
"""


@pytest.fixture()
def cf_client(tmp_reports_dir, tmp_path, monkeypatch):
    (tmp_reports_dir / "en" / "Cystic Fibrosis.md").write_text(EN_CF, encoding="utf-8")
    (tmp_reports_dir / "fr" / "Cystic Fibrosis.md").write_text(FR_CF, encoding="utf-8")
    from src import app as app_module

    monkeypatch.setattr(app_module, "OG_CACHE_DIR", tmp_path / "og")
    app_module.app.config.update(TESTING=True)
    return app_module.app.test_client()


def _jsonld(html: str, type_name: str) -> dict:
    for block in re.findall(r'<script type="application/ld\+json">(.*?)</script>', html, re.S):
        data = json.loads(block)
        types = data["@type"] if isinstance(data["@type"], list) else [data["@type"]]
        if type_name in types:
            return data
    raise AssertionError(f"no {type_name} JSON-LD")


def test_report_has_single_h1(cf_client):
    html = cf_client.get("/reports/en/cystic-fibrosis").get_data(as_text=True)
    assert html.count("<h1") == 1


def test_boilerplate_summary_replaced_by_first_paragraph(cf_client):
    html = cf_client.get("/reports/en/cystic-fibrosis").get_data(as_text=True)
    description = re.search(r'<meta name="description" content="([^"]*)"', html).group(1)
    assert "Recent research efforts" not in description
    assert description.startswith("Cystic fibrosis (CF) is an inherited")
    assert len(description) <= 160


def test_report_title_is_descriptive(cf_client):
    html = cf_client.get("/reports/en/cystic-fibrosis").get_data(as_text=True)
    assert "<title>Cystic Fibrosis: Latest Research &amp; Clinical Trials (2026) | UpToCure</title>" in html


def test_french_report_uses_common_name_and_translated_headings(cf_client):
    html = cf_client.get("/reports/fr/cystic-fibrosis").get_data(as_text=True)
    assert re.search(r"<h1>Mucoviscidose</h1>", html)
    assert "Fibrose kystique" not in html
    assert ">Références</h2>" in html
    assert ">References</h2>" not in html
    assert "13 novembre 2026" in html


def test_table_of_contents_links_to_section_anchors(cf_client):
    html = cf_client.get("/reports/en/cystic-fibrosis").get_data(as_text=True)
    assert 'class="report-toc"' in html
    assert '<a href="#overview">Overview</a>' in html
    assert '<h2 id="overview">' in html


def test_reference_list_is_deduplicated(cf_client):
    html = cf_client.get("/reports/en/cystic-fibrosis").get_data(as_text=True)
    references = html.split('id="references"')[1].split("</ul>")[0]
    assert references.count("<li>") == 2


def test_report_jsonld_language_dates_codes(cf_client):
    html = cf_client.get("/reports/en/cystic-fibrosis").get_data(as_text=True)
    article = _jsonld(html, "MedicalScholarlyArticle")
    assert article["inLanguage"] == "en"
    assert article["datePublished"] == "2026-08-08"
    assert article["dateModified"] == "2026-11-13"
    assert article["publishingPrinciples"].endswith("/methodology")
    assert article["maintainer"]["@type"] == "Person"
    condition = article["about"]
    assert {"@type": "MedicalCode", "codeValue": "586", "codingSystem": "ORPHANET"} in condition["code"]
    assert any("wikidata.org" in link for link in condition["sameAs"])


def test_french_jsonld_keeps_english_alternate_name(cf_client):
    html = cf_client.get("/reports/fr/cystic-fibrosis").get_data(as_text=True)
    condition = _jsonld(html, "MedicalScholarlyArticle")["about"]
    assert condition["name"] == "Mucoviscidose"
    assert condition["alternateName"] == "Cystic Fibrosis"


def test_per_report_og_image(cf_client):
    html = cf_client.get("/reports/en/cystic-fibrosis").get_data(as_text=True)
    assert 'property="og:image" content="https://uptocure.com/og/en/cystic-fibrosis.png"' in html
    res = cf_client.get("/og/en/cystic-fibrosis.png")
    assert res.status_code == 200
    assert res.mimetype == "image/png"
    assert res.data[:8] == b"\x89PNG\r\n\x1a\n"
    assert cf_client.get("/og/en/unknown.png").status_code == 404


@pytest.mark.parametrize(
    ("path", "location"),
    [
        ("/reports/en/cystic-fibrosis/", "https://uptocure.com/reports/en/cystic-fibrosis"),
        ("/reports/en/Cystic-Fibrosis", "https://uptocure.com/reports/en/cystic-fibrosis"),
        ("/methodology/", "https://uptocure.com/methodology"),
        ("/fr", "https://uptocure.com/fr/"),
        ("/index.html", "https://uptocure.com/"),
    ],
)
def test_duplicate_urls_redirect_permanently_to_https(cf_client, path, location):
    res = cf_client.get(path)
    assert res.status_code == 301
    assert res.headers["Location"] == location


def test_canonical_urls(cf_client):
    home = cf_client.get("/").get_data(as_text=True)
    assert '<link rel="canonical" href="https://uptocure.com/">' in home
    methodology = cf_client.get("/fr/methodology").get_data(as_text=True)
    assert '<link rel="canonical" href="https://uptocure.com/fr/methodology">' in methodology
    assert "<title>Méthodologie — UpToCure</title>" in methodology


def test_favicon_manifest_and_hsts(cf_client):
    favicon = cf_client.get("/favicon.ico")
    assert favicon.status_code == 200
    manifest = cf_client.get("/manifest.webmanifest")
    assert manifest.status_code == 200
    assert manifest.get_json()["name"] == "UpToCure"
    assert cf_client.get("/").headers["Strict-Transport-Security"].startswith("max-age=")


def test_versioned_assets_are_cached_for_a_year(cf_client):
    html = cf_client.get("/").get_data(as_text=True)
    href = re.search(r'<link rel="stylesheet" href="(/styles\.css\?v=[0-9a-f]+)">', html).group(1)
    res = cf_client.get(href)
    assert res.status_code == 200
    assert res.headers["Cache-Control"] == "public, max-age=31536000, immutable"


def test_sitemap_methodology_has_hreflang(cf_client):
    xml = cf_client.get("/sitemap.xml").get_data(as_text=True)
    assert 'hreflang="fr" href="https://uptocure.com/fr/methodology"' in xml
