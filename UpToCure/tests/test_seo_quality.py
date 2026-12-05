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
    references = html.split('id="references"')[1].split("</ol>")[0]
    assert references.count("<li ") == 2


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


# ---- Simplified Chinese -------------------------------------------------------

ZH_CF = """---
title: 囊肿性纤维化
date: '2026-11-13'
summary: 近期旨在治愈囊性纤维化的研究工作。
---

# 囊肿性纤维化

## 概述

囊性纤维化（CF）是一种遗传性、进行性疾病，由 CFTR 基因的有害变异引起。CFTR 通常帮助氯离子和水在细胞表面移动；当它不能正常工作时，黏液会变得异常黏稠，损害肺部、胰腺和消化系统。

## 展望

更多进展值得期待。

## References

- [Paper one](https://pubmed.ncbi.nlm.nih.gov/1/) — Smith, 2025.
"""


def test_chinese_is_hidden_until_reports_exist(cf_client):
    home = cf_client.get("/").get_data(as_text=True)
    assert 'hreflang="zh-Hans"' not in home
    assert ">简体中文<" not in home
    assert cf_client.get("/zh/").status_code == 404
    assert cf_client.get("/zh/methodology").status_code == 404
    assert "/zh/" not in cf_client.get("/sitemap.xml").get_data(as_text=True)


@pytest.fixture()
def zh_client(cf_client, tmp_reports_dir):
    (tmp_reports_dir / "zh").mkdir()
    (tmp_reports_dir / "zh" / "Cystic Fibrosis.md").write_text(ZH_CF, encoding="utf-8")
    return cf_client


def test_chinese_report_page(zh_client):
    html = zh_client.get("/reports/zh/cystic-fibrosis").get_data(as_text=True)
    assert '<html lang="zh-Hans">' in html
    assert re.search(r"<h1>囊性纤维化</h1>", html)  # reviewed name, not the translator's
    assert "<title>囊性纤维化：最新研究与临床试验（2026）| UpToCure</title>" in html
    assert "2026年11月13日" in html
    assert ">参考文献</h2>" in html
    description = re.search(r'<meta name="description" content="([^"]*)"', html).group(1)
    assert description.startswith("囊性纤维化（CF）")
    assert len(description) <= 82
    assert 'hreflang="zh-Hans" href="https://uptocure.com/reports/zh/cystic-fibrosis"' in html
    condition = _jsonld(html, "MedicalScholarlyArticle")["about"]
    assert condition["name"] == "囊性纤维化"
    assert condition["alternateName"] == "Cystic Fibrosis"


def test_reports_link_every_other_language(zh_client):
    html = zh_client.get("/reports/en/cystic-fibrosis").get_data(as_text=True)
    assert 'hreflang="fr" lang="fr" rel="alternate">Mucoviscidose (Français)</a>' in html
    assert 'hreflang="zh-Hans" lang="zh-Hans" rel="alternate">囊性纤维化 (简体中文)</a>' in html
    assert '<option value="zh" data-url="/reports/zh/cystic-fibrosis"' in html


def test_chinese_sections_and_sitemap(zh_client):
    assert zh_client.get("/zh/").status_code == 200
    assert zh_client.get("/zh/methodology").get_data(as_text=True).count("<h1>方法说明</h1>") == 1
    assert zh_client.get("/zh").headers["Location"] == "https://uptocure.com/zh/"
    assert "<language>zh-hans</language>" in zh_client.get("/zh/feed.xml").get_data(as_text=True)
    xml = zh_client.get("/sitemap.xml").get_data(as_text=True)
    assert "<loc>https://uptocure.com/reports/zh/cystic-fibrosis</loc>" in xml
    assert 'hreflang="zh-Hans" href="https://uptocure.com/zh/methodology"' in xml
    # Reports without a Chinese version don't claim one.
    sample = xml.split("<loc>https://uptocure.com/reports/en/sample-disease</loc>")[1].split("</url>")[0]
    assert "zh-Hans" not in sample


def test_chinese_og_card_renders(zh_client):
    res = zh_client.get("/og/zh/cystic-fibrosis.png")
    assert res.status_code == 200
    assert res.data[:8] == b"\x89PNG\r\n\x1a\n"


def test_top_level_static_files_not_taken_by_language_routes(zh_client):
    assert zh_client.get("/styles.css").status_code == 200
    assert zh_client.get("/xx/").status_code in (301, 404)


def test_llms_txt_lists_every_report(cf_client):
    res = cf_client.get("/llms.txt")
    assert res.status_code == 200
    assert res.mimetype == "text/plain"
    text = res.get_data(as_text=True)
    assert text.startswith("# UpToCure\n\n> ")
    assert "- [Cystic Fibrosis](https://uptocure.com/reports/en/cystic-fibrosis): Cystic fibrosis (CF) is" in text
    assert "(updated 2026-11-13)" in text
    assert "## Optional" in text and "Reports in French" in text
    assert "- [Mucoviscidose](https://uptocure.com/reports/fr/cystic-fibrosis)" in text


def test_robots_points_to_llms_txt(cf_client):
    text = cf_client.get("/robots.txt").get_data(as_text=True)
    assert "https://uptocure.com/llms.txt" in text
    assert "User-agent: *\nAllow: /" in text


def test_report_pages_load_the_phone_contents_button(cf_client):
    html = cf_client.get("/reports/en/cystic-fibrosis").get_data(as_text=True)
    assert 'src="/js/report-nav.js?v=' in html
    assert "report-nav.js" not in cf_client.get("/").get_data(as_text=True)


def test_search_console_verification_tag(cf_client):
    html = cf_client.get("/").get_data(as_text=True)
    assert '<meta name="google-site-verification" content="UXwknaSN2xhGOTEOVAuZbn78JaHTRph7k7u7RRu92pA">' in html
