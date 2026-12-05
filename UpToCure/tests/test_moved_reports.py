"""Old and truncated report URLs redirect to the current one instead of 404."""

import pytest

PKAN = "---\ntitle: Pantothenate Kinase-Associated Neurodegeneration (PKAN)\ndate: '2026-11-01'\n---\n\n# PKAN\n\nText.\n"


@pytest.fixture()
def moved_client(client, tmp_reports_dir):
    (tmp_reports_dir / "en" / "Pantothenate Kinase-Associated Neurodegeneration (PKAN).md").write_text(PKAN)
    (tmp_reports_dir / "en" / "Niemann-Pick Disease.md").write_text(PKAN.replace("PKAN", "NP"))
    (tmp_reports_dir / "fr" / "Macrophagic Myofasciitis.md").write_text(PKAN.replace("PKAN", "MMF"))
    return client


@pytest.mark.parametrize(
    ("path", "target"),
    [
        ("/reports/en/pantothenate-kinase-associated-neurodegeneration",
         "/reports/en/pantothenate-kinase-associated-neurodegeneration-pkan"),
        ("/reports/en/niemann-pick-diseas", "/reports/en/niemann-pick-disease"),
        ("/reports/fr/myofasciitis-a-macrophages", "/reports/fr/macrophagic-myofasciitis"),
    ],
)
def test_moved_report_urls_redirect(moved_client, path, target):
    res = moved_client.get(path)
    assert res.status_code == 301
    assert res.headers["Location"] == "https://uptocure.com" + target


def test_ambiguous_or_short_prefixes_still_404(moved_client):
    assert moved_client.get("/reports/en/niemann").status_code == 404  # too short
    assert moved_client.get("/reports/en/unknown-disease").status_code == 404


def test_analytics_only_on_production_host():
    from pathlib import Path

    js = (Path(__file__).resolve().parent.parent / "frontend" / "js" / "analytics.js").read_text()
    config = (Path(__file__).resolve().parent.parent / "frontend" / "js" / "config.js").read_text()
    assert "analyticsHosts.includes(window.location.hostname)" in js.replace("(config.analyticsHosts || [])", "analyticsHosts")
    assert "analyticsHosts: ['uptocure.com']" in config
