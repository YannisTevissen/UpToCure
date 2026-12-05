"""Forgiving search: typos, accents, spacing, abbreviations, genes, other languages."""

import pytest

from src import parser, search

ROOT = "reports"  # the dev catalog shipped with the repo


@pytest.fixture(scope="module")
def reports():
    from pathlib import Path

    root = Path(__file__).resolve().parent.parent / ROOT
    return {lang: parser.list_reports(str(root), lang) for lang in ("en", "fr")}


@pytest.mark.parametrize(
    ("query", "slug"),
    [
        # Terms visitors typed that used to find nothing (GA, 2026-12-05).
        ("Leurodistrophir", "leukodystrophies"),
        ("Paralysie supra nucléaire progressive", "progressive-supranuclear-palsy"),
        ("myo7a", "usher-syndrome"),
        ("CLASSICAL EDS", "ehlers-danlos-syndrome"),
        ("Alkaptonuria screening", "alkaptonuria"),
        ("Psp", "progressive-supranuclear-palsy"),
        # Typos, accents, other languages, abbreviations.
        ("mucovisidose", "cystic-fibrosis"),
        ("huntingtn", "huntington-s-disease"),
        ("behcet", "behcet-s-disease"),
        ("sma", "spinal-muscular-atrophy"),
        ("ALS", "amyotrophic-lateral-sclerosis"),
        ("PKAN", "pantothenate-kinase-associated-neurodegeneration-pkan"),
        ("drepanocytose", "sickle-cell-disease"),
    ],
)
@pytest.mark.parametrize("lang", ["en", "fr"])
def test_finds_the_right_report_first(reports, query, slug, lang):
    found = search.search(query, reports[lang])
    assert found["results"], query
    assert found["results"][0][0].slug == slug


@pytest.mark.parametrize("query", ["prostatite", "alzheimer's disease", "hoptkins", "zzzz"])
def test_out_of_scope_queries_find_nothing(reports, query):
    found = search.search(query, reports["en"])
    assert not found["results"]
    assert not found["strong"]


def test_french_initials_do_not_make_abbreviations(reports):
    # "Syndrome de McCune-Albright" must not answer to "sma".
    slugs = [r.slug for r, _s, _h in search.search("sma", reports["fr"])["results"]]
    assert "mccune-albright-syndrome" not in slugs


def test_search_page_offers_request_when_nothing_matches(client):
    html = client.get("/search?q=prostatite").get_data(as_text=True)
    assert "Request a report on “prostatite”" in html
    assert 'href="/?request=prostatite#request"' in html


def test_search_page_shows_closest_matches_for_typos(client, tmp_reports_dir):
    (tmp_reports_dir / "en" / "Huntington's Disease.md").write_text(
        "---\ntitle: Huntington's Disease\ndate: '2026-11-01'\n---\n\n# Huntington's Disease\n\nA disease caused by HTT.\n"
    )
    html = client.get("/search?q=huntingtn").get_data(as_text=True)
    assert "/reports/en/huntington-s-disease" in html
    assert "No exact match" in html


def test_api_search(client, tmp_reports_dir):
    res = client.get("/api/search?lang=en&q=sample%20disese")
    body = res.get_json()
    assert res.status_code == 200
    assert body["results"][0]["slug"] == "sample-disease"
    assert client.get("/api/search?lang=xx&q=abc").status_code == 400
    assert client.get("/api/search?lang=en&q=a").get_json()["results"] == []
