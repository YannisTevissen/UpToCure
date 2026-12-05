"""Fixed report section headings render in the page language with shared anchors."""

import re

import pytest

from src import sections

ENGLISH_HEADINGS_FR = """---
title: Fibrose kystique
date: '2026-12-01'
translated_with: gpt-6-luna
---

# Fibrose kystique

## Vue d'ensemble

La mucoviscidose est une maladie héréditaire qui touche les poumons et le pancréas, causée par des variants du gène CFTR.

## Scope of Recent Research (2021–present)

Texte.

## Major Breakthroughs and Emerging Therapies

### Thérapie génique

Texte.

## Outlook and Future Directions

Texte.

## References

- [Article](https://pubmed.ncbi.nlm.nih.gov/1/) — Smith, 2025.
"""


@pytest.mark.parametrize(
    ("heading", "lang", "expected"),
    [
        ("Major Breakthroughs and Emerging Therapies", "fr", "Avancées majeures et thérapies émergentes"),
        ("major breakthroughs and emerging therapies.", "zh", "重大突破与新兴疗法"),
        ("Scope of Recent Research (2021–present)", "zh", "近期研究范围（2021年至今）"),
        ("Scope of Recent Research (2020-present)", "fr", "Portée de la recherche récente (2020 à aujourd'hui)"),
        ("Points forts, limites et défis", "zh", "优势、局限与挑战"),
        ("参考文献", "fr", "Références"),
        ("Gene therapy", "fr", None),
    ],
)
def test_localize(heading, lang, expected):
    assert sections.localize(heading, lang) == expected


def test_same_anchor_in_every_language():
    assert sections.section_id("Outlook and Future Directions") == "outlook"
    assert sections.section_id("Perspectives et orientations futures") == "outlook"
    assert sections.section_id("展望与未来方向") == "outlook"
    assert sections.section_id("Gene therapy") is None


@pytest.fixture()
def fr_page(client, tmp_reports_dir):
    (tmp_reports_dir / "fr" / "Cystic Fibrosis.md").write_text(ENGLISH_HEADINGS_FR, encoding="utf-8")
    (tmp_reports_dir / "zh").mkdir(exist_ok=True)
    zh = (ENGLISH_HEADINGS_FR.replace("## Vue d'ensemble", "## 概述").replace("# Fibrose kystique", "# 囊性纤维化"))
    (tmp_reports_dir / "zh" / "Cystic Fibrosis.md").write_text(zh, encoding="utf-8")
    (tmp_reports_dir / "en" / "Cystic Fibrosis.md").write_text(
        ENGLISH_HEADINGS_FR.replace("## Vue d'ensemble", "## Overview"), encoding="utf-8"
    )
    return client


def _h2(html):
    return re.findall(r'<h2 id="([^"]+)">([^<]+)</h2>', html)


def test_french_page_shows_french_section_names(fr_page):
    html = fr_page.get("/reports/fr/cystic-fibrosis").get_data(as_text=True)
    assert _h2(html)[:5] == [
        ("overview", "Vue d’ensemble"),  # Markdown's smarty turns ' into ’
        ("recent-research", "Portée de la recherche récente (2021 à aujourd’hui)"),
        ("breakthroughs", "Avancées majeures et thérapies émergentes"),
        ("outlook", "Perspectives et orientations futures"),
        ("references", "Références"),
    ]
    assert "Major Breakthroughs" not in html
    assert '<a href="#breakthroughs">Avancées majeures et thérapies émergentes</a>' in html
    assert "Thérapie génique" in html  # ### subheadings are left to the translator


def test_chinese_page_shows_chinese_section_names(fr_page):
    html = fr_page.get("/reports/zh/cystic-fibrosis").get_data(as_text=True)
    ids_titles = _h2(html)
    assert ("recent-research", "近期研究范围（2021年至今）") in ids_titles
    assert ("references", "参考文献") in ids_titles
    assert 'id="report"' not in html
    assert 'class="references"' in html  # reference list still recognised


def test_english_anchors_are_stable(fr_page):
    html = fr_page.get("/reports/en/cystic-fibrosis").get_data(as_text=True)
    assert [i for i, _ in _h2(html)][:5] == ["overview", "recent-research", "breakthroughs", "outlook", "references"]
