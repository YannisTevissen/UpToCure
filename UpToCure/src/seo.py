"""SEO helpers: canonical URLs, hreflang, and JSON-LD structured data builders."""

from __future__ import annotations

import json
import os
from collections.abc import Iterable
from urllib.parse import quote

from src import conditions
from src.i18n import DEFAULT_LANG, LANG_TAGS, SUPPORTED_LANGS, t

SITE_URL = os.environ.get("SITE_URL", "https://uptocure.com").rstrip("/")
SITE_ORG_NAME = "UpToCure"
GITHUB_REPO_URL = "https://github.com/yannistevissen/UpToCure"

# The person who builds and runs the project. Reports are machine-written, so
# this is the maintainer, not the author of each text.
MAINTAINER = {
    "@type": "Person",
    "name": "Yannis Tevissen",
    "url": "https://github.com/yannistevissen",
}


# ---- URL helpers -------------------------------------------------------------

def site_url(path: str = "") -> str:
    return f"{SITE_URL}{path}" if path.startswith("/") else f"{SITE_URL}/{path}"


def home_url(lang: str) -> str:
    return site_url("/") if lang == DEFAULT_LANG else site_url(f"/{lang}/")


def report_url(lang: str, slug: str) -> str:
    return site_url(f"/reports/{lang}/{quote(slug)}")


def methodology_url(lang: str) -> str:
    return site_url("/methodology") if lang == DEFAULT_LANG else site_url(f"/{lang}/methodology")


def feed_url(lang: str) -> str:
    return site_url("/feed.xml") if lang == DEFAULT_LANG else site_url(f"/{lang}/feed.xml")


def og_image_url(lang: str, slug: str) -> str:
    return site_url(f"/og/{lang}/{quote(slug)}.png")


def language_alternates(
    slug: str | None = None,
    langs: Iterable[str] | None = None,
    *,
    page: str = "home",
) -> list[dict]:
    """hreflang descriptors for a page, limited to the languages it exists in.

    `lang` is the internal code (en/fr/zh), `hreflang` the BCP 47 tag (zh-Hans).
    """
    wanted = set(langs) if langs is not None else set(SUPPORTED_LANGS)
    items = []
    for lang in SUPPORTED_LANGS:
        if lang not in wanted:
            continue
        if slug:
            url = report_url(lang, slug)
        elif page == "methodology":
            url = methodology_url(lang)
        else:
            url = home_url(lang)
        items.append({"lang": lang, "hreflang": LANG_TAGS.get(lang, lang), "url": url})
    if items:
        default = next((i for i in items if i["lang"] == DEFAULT_LANG), items[0])
        items.append({"lang": "x-default", "hreflang": "x-default", "url": default["url"]})
    return items


# ---- JSON-LD builders --------------------------------------------------------

def _dumps(payload: dict | list) -> str:
    return json.dumps(payload, ensure_ascii=False, indent=2)


def jsonld_website(lang: str) -> str:
    payload = {
        "@context": "https://schema.org",
        "@type": "WebSite",
        "name": SITE_ORG_NAME,
        "alternateName": t("site_tagline", lang),
        "url": SITE_URL,
        "description": t("site_description", lang),
        "inLanguage": list(SUPPORTED_LANGS),
        "publisher": {
            "@type": "Organization",
            "name": SITE_ORG_NAME,
            "url": SITE_URL,
            "logo": {"@type": "ImageObject", "url": site_url("/images/logo.png")},
        },
        "potentialAction": {
            "@type": "SearchAction",
            "target": {
                "@type": "EntryPoint",
                "urlTemplate": site_url("/search?q={search_term_string}"),
            },
            "query-input": "required name=search_term_string",
        },
    }
    return _dumps(payload)


def jsonld_organization() -> str:
    payload = {
        "@context": "https://schema.org",
        "@type": "Organization",
        "name": SITE_ORG_NAME,
        "url": SITE_URL,
        "logo": site_url("/images/logo.png"),
        "sameAs": [GITHUB_REPO_URL],
        "founder": MAINTAINER,
    }
    return _dumps(payload)


def jsonld_breadcrumb(items: Iterable[tuple[str, str]]) -> str:
    """`items` is an iterable of (label, url) pairs in order."""
    payload = {
        "@context": "https://schema.org",
        "@type": "BreadcrumbList",
        "itemListElement": [
            {"@type": "ListItem", "position": i + 1, "name": label, "item": url}
            for i, (label, url) in enumerate(items)
        ],
    }
    return _dumps(payload)


def jsonld_condition(report, lang: str) -> dict:
    """MedicalCondition with reviewed identifiers (Orphanet, OMIM, ICD-10, MeSH)."""
    condition: dict = {"@type": "MedicalCondition", "name": report.title}
    english = conditions.localized_name(report.slug, "en")
    if lang != "en" and english and english != report.title:
        condition["alternateName"] = english
    codes = conditions.medical_codes(report.slug)
    if codes:
        condition["code"] = codes
    links = conditions.same_as(report.slug)
    if links:
        condition["sameAs"] = links
    return condition


def jsonld_report(report, lang: str) -> str:
    """Build MedicalScholarlyArticle + MedicalCondition JSON-LD for a report."""
    url = report_url(lang, report.slug)
    updated = report.date_iso or _iso_date(report.date)
    payload = {
        "@context": "https://schema.org",
        "@type": ["MedicalScholarlyArticle", "MedicalWebPage"],
        "headline": report.title,
        "name": report.title,
        "description": report.meta_description or report.summary or t("site_description", lang),
        "url": url,
        "image": og_image_url(lang, report.slug),
        "inLanguage": lang,
        "datePublished": report.first_published_iso or updated,
        "dateModified": updated,
        "isAccessibleForFree": True,
        "publishingPrinciples": methodology_url(lang),
        "maintainer": MAINTAINER,
        "audience": {"@type": "MedicalAudience", "audienceType": ["Patient", "Researcher"]},
        "publisher": {
            "@type": "Organization",
            "name": SITE_ORG_NAME,
            "url": SITE_URL,
            "logo": {"@type": "ImageObject", "url": site_url("/images/logo.png")},
        },
        "mainEntityOfPage": {"@type": "WebPage", "@id": url},
        "about": jsonld_condition(report, lang),
    }
    if report.metadata.get("model"):
        payload["creator"] = {"@type": "SoftwareApplication", "name": str(report.metadata["model"])}
    return _dumps(payload)


def jsonld_item_list(reports, lang: str) -> str:
    payload = {
        "@context": "https://schema.org",
        "@type": "ItemList",
        "name": t("all_reports_heading", lang),
        "numberOfItems": len(reports),
        "itemListElement": [
            {
                "@type": "ListItem",
                "position": i + 1,
                "url": report_url(lang, r.slug),
                "name": r.title,
            }
            for i, r in enumerate(reports)
        ],
    }
    return _dumps(payload)


def _iso_date(human_date: str) -> str:
    """Best-effort conversion of "February 15, 2025" -> "2025-02-15"."""
    import datetime as dt
    for fmt in ("%B %d, %Y", "%Y-%m-%d"):
        try:
            return dt.datetime.strptime(human_date, fmt).date().isoformat()
        except (ValueError, TypeError):
            continue
    return ""
