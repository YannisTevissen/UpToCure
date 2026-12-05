"""UpToCure Flask application.

The server renders SEO-friendly pages (one URL per disease, per language) and
exposes a small JSON API consumed by the interactive carousel.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import logging
import os
import random
import re
import sys
import threading
from collections import deque
from pathlib import Path
from urllib.parse import quote

from flask import (
    Flask,
    Response,
    abort,
    jsonify,
    redirect,
    render_template,
    request,
    send_file,
    send_from_directory,
)
from werkzeug.middleware.proxy_fix import ProxyFix

from src import og, seo
from src import parser as report_parser
from src import search as report_search
from src.i18n import (
    DEFAULT_LANG,
    LANG_LOCALES,
    LANG_NAMES,
    LANG_SHORT,
    LANG_TAGS,
    SUPPORTED_LANGS,
    normalise_lang,
    t,
)

# ----- paths ------------------------------------------------------------------

BASE_DIR = Path(__file__).resolve().parent.parent
FRONTEND_DIR = BASE_DIR / "frontend"
# Content lives outside the git checkout in production so that server-side
# report generation survives `git reset --hard` deploys. The in-repo folders
# remain the defaults for local development.
REPORTS_DIR = Path(os.environ.get("UPTOCURE_REPORTS_DIR", str(BASE_DIR / "reports")))
REQUESTS_DIR = Path(os.environ.get("UPTOCURE_REQUESTS_DIR", str(BASE_DIR / "disease_requests")))
# Pipeline state (cost ledger, last-run info) written by reports_generator/refresh.py.
STATE_DIR = Path(os.environ.get("UPTOCURE_STATE_DIR", str(REPORTS_DIR / ".state")))
IMAGES_DIR = FRONTEND_DIR / "images"
OG_CACHE_DIR = Path(os.environ.get("UPTOCURE_OG_CACHE_DIR", str(STATE_DIR / "og-cache")))
TEMPLATES_DIR = BASE_DIR / "templates"

REQUESTS_DIR.mkdir(parents=True, exist_ok=True)

# ----- logging ----------------------------------------------------------------

logging.basicConfig(
    level=os.environ.get("LOG_LEVEL", "INFO").upper(),
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    handlers=[logging.StreamHandler(sys.stdout)],
)
logger = logging.getLogger("uptocure")

# ----- app --------------------------------------------------------------------

app = Flask(
    __name__,
    static_folder=str(FRONTEND_DIR),
    static_url_path="",
    template_folder=str(TEMPLATES_DIR),
)
# nginx terminates TLS: trust its X-Forwarded-* headers so request.scheme is
# https and generated redirects never downgrade to http.
app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)  # type: ignore[method-assign]

DISEASE_NAME_RE = re.compile(r"^[\w\s\-\'’.,()/&]{2,120}$", re.UNICODE)
ALLOWED_LANGS = set(SUPPORTED_LANGS)


# ----- template context -------------------------------------------------------

FR_MONTHS = (
    "janvier", "février", "mars", "avril", "mai", "juin",
    "juillet", "août", "septembre", "octobre", "novembre", "décembre",
)


def format_date(iso_date: str, lang: str) -> str:
    """'2026-11-13' -> 'November 13, 2026' / '13 novembre 2026' / '2026年11月13日'."""
    try:
        parsed = dt.date.fromisoformat(iso_date)
    except (TypeError, ValueError):
        return iso_date or ""
    if lang == "fr":
        day = "1er" if parsed.day == 1 else str(parsed.day)
        return f"{day} {FR_MONTHS[parsed.month - 1]} {parsed.year}"
    if lang == "zh":
        return f"{parsed.year}年{parsed.month}月{parsed.day}日"
    return f"{parsed.strftime('%B')} {parsed.day}, {parsed.year}"


_asset_versions: dict[str, tuple[int, str]] = {}


def asset_url(path: str) -> str:
    """URL with a content hash so the file can be cached for a year."""
    path = path.lstrip("/")
    file_path = FRONTEND_DIR / path
    try:
        mtime = file_path.stat().st_mtime_ns
    except OSError:
        return f"/{path}"
    cached = _asset_versions.get(path)
    if not cached or cached[0] != mtime:
        digest = hashlib.sha256(file_path.read_bytes()).hexdigest()[:10]
        cached = (mtime, digest)
        _asset_versions[path] = cached
    return f"/{path}?v={cached[1]}"


@app.context_processor
def _inject_globals():
    return {
        "site_name": "UpToCure",
        "site_url": seo.SITE_URL,
        "asset": asset_url,
        "page_url": seo.site_url(request.path),
    }


def available_langs(slug: str | None = None) -> list[str]:
    """Languages with content: those holding this report, or any report at all.

    A language appears in hreflang, the sitemap and the switcher only once it
    has pages, so a newly added language never exposes empty pages.
    """
    langs = []
    for code in SUPPORTED_LANGS:
        if slug:
            if report_parser.get_report(str(REPORTS_DIR), code, slug):
                langs.append(code)
        elif code == DEFAULT_LANG or report_parser.list_reports(str(REPORTS_DIR), code):
            langs.append(code)
    return langs


def _local(url: str) -> str:
    """Site-relative form of an absolute site URL, for links people click.

    Canonical, hreflang, sitemap and JSON-LD URLs stay absolute; on-page links
    are relative so a local or staging copy doesn't send visitors to production.
    """
    return url.removeprefix(seo.SITE_URL) or "/"


def _base_context(
    lang: str,
    *,
    slug: str | None = None,
    search_query: str | None = None,
    page: str = "home",
) -> dict:
    """Build common template context (i18n, alternates, JSON-LD)."""
    lang = normalise_lang(lang)
    langs = available_langs(slug)
    if lang not in langs:
        langs.append(lang)
    alternates = seo.language_alternates(slug=slug, langs=langs, page=page)
    lang_options = [
        {
            "code": a["lang"],
            "tag": a["hreflang"],
            "name": LANG_NAMES.get(a["lang"], a["lang"]),
            "short": LANG_SHORT.get(a["lang"], a["lang"].upper()),
            "url": _local(a["url"]),
        }
        for a in alternates
        if a["lang"] != "x-default"
    ]
    return {
        "lang": lang,
        "html_lang": LANG_TAGS.get(lang, lang),
        "locale": LANG_LOCALES.get(lang, "en_US"),
        "t": lambda key, **kw: t(key, lang, **kw),
        "alternates": alternates,
        "lang_options": lang_options,
        "home_url": _local(seo.home_url(lang)),
        "methodology_url": _local(seo.methodology_url(lang)),
        "feed_url": seo.feed_url(lang),
        "jsonld_website": seo.jsonld_website(lang),
        "jsonld_organization": seo.jsonld_organization(),
        "search_query": search_query,
    }


# ----- headers ----------------------------------------------------------------

def _security_headers(response: Response) -> Response:
    if seo.SITE_URL.startswith("https://"):
        # Browsers ignore HSTS received over plain http, so this is safe to
        # send unconditionally. No includeSubDomains: only this host is vouched for.
        response.headers.setdefault("Strict-Transport-Security", "max-age=31536000")
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    response.headers.setdefault(
        "Permissions-Policy",
        "geolocation=(), microphone=(), camera=()",
    )
    return response


def _cache(response: Response, *, seconds: int) -> Response:
    response.headers["Cache-Control"] = f"public, max-age={seconds}, stale-while-revalidate=60"
    return response


IMMUTABLE_CACHE = "public, max-age=31536000, immutable"


@app.after_request
def _apply_default_headers(response: Response) -> Response:
    # Versioned assets (?v=<hash>) never change under the same URL.
    if request.args.get("v") and response.status_code == 200 and request.endpoint == "static":
        response.headers["Cache-Control"] = IMMUTABLE_CACHE
    return _security_headers(response)


# Paths whose canonical form ends with a slash (language home pages).
_SLASH_CANONICAL = {"/"} | {f"/{code}/" for code in SUPPORTED_LANGS if code != DEFAULT_LANG}


@app.before_request
def _canonical_redirects():
    """301 duplicate URLs (trailing slash, uppercase slugs) to their canonical form."""
    path = request.path
    target = path
    if path.endswith("/") and path not in _SLASH_CANONICAL and not path.startswith("/api/"):
        target = path.rstrip("/") or "/"
    if target.startswith("/reports/") and target != target.lower():
        target = target.lower()
    if target in ("/index.html", "/index.htm"):
        target = "/"
    if target != path:
        query = request.query_string.decode("utf-8", "ignore")
        return redirect(seo.site_url(target) + (f"?{query}" if query else ""), code=301)
    return None


# ----- HTML pages -------------------------------------------------------------

RECENT_BADGE_DAYS = 14


def _recent_slugs(reports) -> set[str]:
    """Slugs of reports updated within the last RECENT_BADGE_DAYS days."""
    cutoff = (dt.date.today() - dt.timedelta(days=RECENT_BADGE_DAYS)).isoformat()
    return {r.slug for r in reports if (seo._iso_date(r.date) or "") >= cutoff}


def _featured_reports(reports, limit: int = 5):
    """The most recently updated reports, newest first, so "Recently updated" is true."""
    return sorted(reports, key=lambda r: seo._iso_date(r.date) or "", reverse=True)[:limit]


def _index_letters(reports) -> list[str]:
    letters: list[str] = []
    seen: set[str] = set()
    for report in reports:
        title = (report.title or "").strip()
        letter = title[0].upper() if title else "#"
        if letter not in seen:
            seen.add(letter)
            letters.append(letter)
    return letters


def _format_count(n: int, lang: str) -> str:
    return f"{n:,}".replace(",", "\u202f") if lang == "fr" else f"{n:,}"


def _render_home(lang: str):
    reports = report_parser.list_reports(str(REPORTS_DIR), lang)
    if lang == "zh":
        # Character order is meaningless to readers: keep the catalog order
        # shared with the other languages (by English name) and skip A–Z jumps.
        reports = sorted(reports, key=lambda r: r.slug)
    recent = _recent_slugs(reports)
    ctx = _base_context(lang)
    ctx.update(
        reports=reports,
        recent_slugs=recent,
        featured_reports=_featured_reports(reports),
        index_letters=[] if lang == "zh" else _index_letters(reports),
        sources_total=_format_count(sum(r.sources for r in reports), lang),
        # Non-breaking hyphens: the date never splits across lines on phones.
        last_update=max((r.date_iso for r in reports), default="").replace("-", "\u2011"),
        jsonld_list=seo.jsonld_item_list(reports, lang),
    )
    response = Response(render_template("home.html", **ctx))
    return _cache(response, seconds=300)


@app.route("/")
def home_en():
    return _render_home("en")


# Route converter matching only the non-default language codes ("fr", "zh"), so
# "/<lang>" never swallows top-level files like /styles.css.
LANG_PREFIX = "<any({}):lang>".format(", ".join(c for c in SUPPORTED_LANGS if c != DEFAULT_LANG))


def _require_lang_section(lang: str) -> None:
    """404 for unknown languages and for languages that have no reports yet."""
    if lang == DEFAULT_LANG or lang not in ALLOWED_LANGS or lang not in available_langs():
        abort(404)


@app.route(f"/{LANG_PREFIX}/")
def home_localized(lang: str):
    _require_lang_section(lang)
    return _render_home(lang)


@app.route(f"/{LANG_PREFIX}")
def home_localized_no_slash(lang: str):
    _require_lang_section(lang)
    return redirect(seo.home_url(lang), code=301)


def _render_methodology(lang: str):
    ctx = _base_context(lang, page="methodology")
    return _cache(Response(render_template("methodology.html", **ctx)), seconds=86400)


@app.route("/methodology")
@app.route("/methodology.html")  # legacy
def methodology_en():
    return _render_methodology("en")


@app.route(f"/{LANG_PREFIX}/methodology")
def methodology_localized(lang: str):
    _require_lang_section(lang)
    return _render_methodology(lang)


# Report URLs that changed but are still linked from search results and other
# sites (GA, 2026-12-05: the old PKAN URL was the most-read report before its
# slug gained "-pkan").
LEGACY_SLUGS = {
    "pantothenate-kinase-associated-neurodegeneration": "pantothenate-kinase-associated-neurodegeneration-pkan",
    "myofasciitis-a-macrophages": "macrophagic-myofasciitis",
}
# A truncated URL ("niemann-pick-diseas") redirects when it starts exactly one slug.
MIN_SLUG_PREFIX = 10


def _moved_report_slug(lang: str, slug: str) -> str | None:
    """Current slug for an old or truncated report URL, or None."""
    slugs = {r.slug for r in report_parser.list_reports(str(REPORTS_DIR), lang)}
    if LEGACY_SLUGS.get(slug) in slugs:
        return LEGACY_SLUGS[slug]
    if len(slug) >= MIN_SLUG_PREFIX:
        matches = [s for s in slugs if s.startswith(slug)]
        if len(matches) == 1:
            return matches[0]
    return None


@app.route("/reports/<lang>/<slug>")
def report_page(lang: str, slug: str):
    lang = normalise_lang(lang)
    if lang not in ALLOWED_LANGS:
        abort(404)

    report = report_parser.get_report(str(REPORTS_DIR), lang, slug)
    if not report:
        moved = _moved_report_slug(lang, slug)
        if moved:
            return redirect(seo.report_url(lang, moved), code=301)
        abort(404)

    # Related: pick a deterministic-but-varied set of other reports.
    all_reports = [r for r in report_parser.list_reports(str(REPORTS_DIR), lang) if r.slug != slug]
    rng = random.Random(slug)
    related = rng.sample(all_reports, k=min(6, len(all_reports))) if all_reports else []

    other_languages = []
    for code in SUPPORTED_LANGS:
        if code == lang:
            continue
        other = report_parser.get_report(str(REPORTS_DIR), code, slug)
        if other:
            other_languages.append({
                "code": code,
                "tag": LANG_TAGS.get(code, code),
                "url": _local(seo.report_url(code, slug)),
                "label": f"{other.title} ({LANG_NAMES.get(code, code)})",
            })

    ctx = _base_context(lang, slug=slug)
    canonical = seo.report_url(lang, slug)
    modified_iso = report.date_iso or seo._iso_date(report.date)
    published_iso = report.first_published_iso or modified_iso
    breadcrumb_items = [
        ("UpToCure", seo.home_url(lang)),
        (t("all_reports_heading", lang), seo.home_url(lang) + "#all-reports"),
        (report.title, canonical),
    ]
    ctx.update(
        report=report,
        canonical_url=canonical,
        published_iso=published_iso,
        modified_iso=modified_iso,
        updated_display=format_date(modified_iso, lang),
        report_year=(modified_iso or str(dt.date.today().year))[:4],
        og_image=seo.og_image_url(lang, slug),
        jsonld_report=seo.jsonld_report(report, lang),
        jsonld_breadcrumb=seo.jsonld_breadcrumb(breadcrumb_items),
        related=related[:6],
        other_languages=other_languages,
    )
    return _cache(Response(render_template("report.html", **ctx)), seconds=900)


@app.route("/search")
def search_page():
    query = (request.args.get("q") or "").strip()
    lang = normalise_lang(request.args.get("lang"))
    all_reports = report_parser.list_reports(str(REPORTS_DIR), lang)

    found = report_search.search(query, all_reports) if query else {"results": [], "mentions": [], "strong": False}
    results = [r for r, _score, _how in found["results"]]
    mentions = [r for r, _score, _how in found["mentions"]]

    ctx = _base_context(lang, search_query=query)
    ctx.update(
        query=query,
        results=results,
        mentions=mentions,
        # Offer a report request whenever no report clearly matches.
        offer_request=bool(query) and not found["strong"],
        request_url=f"{_local(seo.home_url(lang))}?request={quote(query)}#request" if query else None,
        all_reports=all_reports,
    )
    response = Response(render_template("search.html", **ctx))
    return _cache(response, seconds=300)


# ----- SEO infrastructure ----------------------------------------------------

@app.route("/robots.txt")
def robots_txt():
    body = (
        "# Search engines and AI assistants are welcome to read and cite the reports.\n"
        f"# A plain-text index for language models: {seo.SITE_URL}/llms.txt\n"
        "User-agent: *\n"
        "Allow: /\n"
        "Disallow: /api/\n"
        "Disallow: /search?q=\n"
        f"Sitemap: {seo.SITE_URL}/sitemap.xml\n"
    )
    return Response(body, mimetype="text/plain")


LLMS_INTRO = (
    "> Free, open-source summaries of recent research toward treatments and cures for rare diseases, "
    "in English, French and Simplified Chinese. Each report is written by an AI research agent, refreshed "
    "on a rolling basis, and links every claim to its source (peer-reviewed papers, clinical-trial registries, "
    "regulators, patient organisations). Reports are not medical advice."
)
LLMS_SECTIONS = (
    "Every report has the same sections: Overview, Scope of Recent Research, Major Breakthroughs and Emerging "
    "Therapies, Clinical Trials and Experimental Approaches, Methodologies and Scientific Approaches, Leading "
    "Institutions and Funding, Strengths, Limitations, and Challenges, Outlook and Future Directions, References. "
    "Section anchors are the same in every language: #overview, #recent-research, #breakthroughs, "
    "#clinical-trials, #methods, #institutions, #limitations, #outlook, #references."
)


def _llms_lines(lang: str) -> list[str]:
    lines = []
    for r in report_parser.list_reports(str(REPORTS_DIR), lang):
        summary = " ".join((r.meta_description or r.summary or "").split())
        updated = f" (updated {r.date_iso})" if r.date_iso else ""
        lines.append(f"- [{r.title}]({seo.report_url(lang, r.slug)}): {summary}{updated}")
    return lines


@app.route("/llms.txt")
def llms_txt():
    """An index of every report for AI assistants (https://llmstxt.org)."""
    langs = available_langs()
    english = _llms_lines("en")
    parts = [
        "# UpToCure",
        "",
        LLMS_INTRO,
        "",
        f"UpToCure covers {len(english)} rare diseases. {LLMS_SECTIONS}",
        "",
        "## Reports",
        "",
        *english,
        "",
        "## About",
        "",
        f"- [Methodology]({seo.methodology_url('en')}): how reports are researched, written, translated and refreshed, and their limits",
        f"- [Sitemap]({seo.site_url('/sitemap.xml')}): every page in every language",
        "- [Source code](https://github.com/yannistevissen/UpToCure): the site and the report generator",
    ]
    names = {"fr": "Reports in French", "zh": "Reports in Simplified Chinese"}
    optional = [code for code in langs if code != DEFAULT_LANG]
    if optional:
        parts += ["", "## Optional", ""]
        for code in optional:
            parts.append(f"- [{names.get(code, code)}]({seo.home_url(code)}): the same reports, translated")
        for code in optional:
            parts += ["", f"### {names.get(code, code)}", "", *_llms_lines(code)]
    response = Response("\n".join(parts) + "\n", mimetype="text/plain")
    response.headers["Content-Type"] = "text/plain; charset=utf-8"
    return _cache(response, seconds=3600)


@app.route("/sitemap.xml")
def sitemap_xml():
    urls: list[dict] = []
    langs = available_langs()
    reports_by_lang = {code: report_parser.list_reports(str(REPORTS_DIR), code) for code in langs}
    slugs_by_lang = {code: {r.slug for r in reports} for code, reports in reports_by_lang.items()}

    for lang in langs:
        urls.append({
            "loc": seo.home_url(lang),
            "changefreq": "daily",
            "priority": "1.0",
            "alternates": seo.language_alternates(langs=langs),
        })
        urls.append({
            "loc": seo.methodology_url(lang),
            "changefreq": "monthly",
            "priority": "0.4",
            "alternates": seo.language_alternates(langs=langs, page="methodology"),
        })
        for report in reports_by_lang[lang]:
            report_langs = [code for code in langs if report.slug in slugs_by_lang[code]]
            urls.append({
                "loc": seo.report_url(lang, report.slug),
                "lastmod": report.date_iso or dt.date.today().isoformat(),
                "changefreq": "weekly",
                "priority": "0.8",
                "alternates": seo.language_alternates(slug=report.slug, langs=report_langs),
            })

    lines = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9" '
        'xmlns:xhtml="http://www.w3.org/1999/xhtml">',
    ]
    for entry in urls:
        lines.append("  <url>")
        lines.append(f"    <loc>{entry['loc']}</loc>")
        if entry.get("lastmod"):
            lines.append(f"    <lastmod>{entry['lastmod']}</lastmod>")
        lines.append(f"    <changefreq>{entry['changefreq']}</changefreq>")
        lines.append(f"    <priority>{entry['priority']}</priority>")
        for alt in entry["alternates"]:
            lines.append(
                f'    <xhtml:link rel="alternate" hreflang="{alt["hreflang"]}" href="{alt["url"]}"/>'
            )
        lines.append("  </url>")
    lines.append("</urlset>")
    return Response("\n".join(lines), mimetype="application/xml")


# ----- RSS feed ----------------------------------------------------------------

def _rfc822(iso_date: str) -> str:
    try:
        parsed = dt.datetime.strptime(iso_date, "%Y-%m-%d")
    except (ValueError, TypeError):
        parsed = dt.datetime.utcnow()
    return parsed.strftime("%a, %d %b %Y 00:00:00 +0000")


def _render_feed(lang: str):
    from xml.sax.saxutils import escape

    reports = report_parser.list_reports(str(REPORTS_DIR), lang)
    latest = sorted(reports, key=lambda r: seo._iso_date(r.date) or "", reverse=True)[:20]

    items = []
    for report in latest:
        url = seo.report_url(lang, report.slug)
        items.append(
            "    <item>\n"
            f"      <title>{escape(report.title)}</title>\n"
            f"      <link>{escape(url)}</link>\n"
            f"      <guid isPermaLink=\"true\">{escape(url)}</guid>\n"
            f"      <pubDate>{_rfc822(seo._iso_date(report.date))}</pubDate>\n"
            f"      <description>{escape(report.meta_description or report.summary or '')}</description>\n"
            "    </item>"
        )

    body = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<rss version="2.0" xmlns:atom="http://www.w3.org/2005/Atom">\n'
        "  <channel>\n"
        f"    <title>UpToCure — {escape(t('all_reports_heading', lang))}</title>\n"
        f"    <link>{escape(seo.home_url(lang))}</link>\n"
        f"    <description>{escape(t('site_description', lang))}</description>\n"
        f"    <language>{LANG_TAGS.get(lang, lang).lower()}</language>\n"
        f'    <atom:link href="{escape(seo.feed_url(lang))}" rel="self" type="application/rss+xml"/>\n'
        + "\n".join(items) + "\n"
        "  </channel>\n"
        "</rss>\n"
    )
    return _cache(Response(body, mimetype="application/rss+xml"), seconds=900)


@app.route("/feed.xml")
def feed_en():
    return _render_feed("en")


@app.route(f"/{LANG_PREFIX}/feed.xml")
def feed_localized(lang: str):
    _require_lang_section(lang)
    return _render_feed(lang)


# ----- legacy hash redirect --------------------------------------------------

@app.route("/_redirect/<slug>")
def _legacy_hash_redirect(slug):
    return redirect(f"/reports/en/{quote(slug)}", code=301)


# ----- static media -----------------------------------------------------------

@app.route("/images/<path:filename>")
def serve_image(filename):
    response = send_from_directory(IMAGES_DIR, filename)
    return _cache(response, seconds=60 * 60 * 24 * 7)


@app.route("/favicon.ico")
def favicon():
    response = send_from_directory(IMAGES_DIR, "logo.ico", mimetype="image/x-icon")
    return _cache(response, seconds=60 * 60 * 24 * 30)


@app.route("/manifest.webmanifest")
def web_manifest():
    payload = {
        "name": "UpToCure",
        "short_name": "UpToCure",
        "description": t("site_description", "en"),
        "start_url": "/",
        "scope": "/",
        "display": "standalone",
        "background_color": "#f3f7f8",
        "theme_color": "#f3f7f8",
        "icons": [{"src": "/images/logo.png", "sizes": "512x512", "type": "image/png"}],
    }
    response = Response(json.dumps(payload, ensure_ascii=False), mimetype="application/manifest+json")
    return _cache(response, seconds=60 * 60 * 24)


@app.route("/og/<lang>/<slug>.png")
def og_image(lang: str, slug: str):
    """1200x630 social card for one report, rendered once and cached on disk."""
    if lang not in ALLOWED_LANGS:
        abort(404)
    report = report_parser.get_report(str(REPORTS_DIR), lang, slug)
    if not report:
        abort(404)
    path = og.render_card(
        title=report.title,
        subtitle=t("og_subtitle", lang),
        footer=f"uptocure.com · {format_date(report.date_iso, lang)}",
        cache_dir=OG_CACHE_DIR,
        logo_path=IMAGES_DIR / "logo.png",
    )
    return _cache(send_file(path, mimetype="image/png"), seconds=60 * 60 * 24)


# ----- JSON API ---------------------------------------------------------------

@app.route("/healthz")
def healthz():
    return jsonify(status="ok", time=dt.datetime.utcnow().isoformat() + "Z")


@app.route("/api")
def api_root():
    return jsonify(name="UpToCure", version="2.1.0")


@app.route("/api/status")
def api_status():
    """Pipeline transparency: last refresh run and month-to-date spend."""
    payload: dict = {
        "reports": {
            lang: len(report_parser.list_reports(str(REPORTS_DIR), lang))
            for lang in SUPPORTED_LANGS
        },
    }

    last_run_path = STATE_DIR / "last_run.json"
    if last_run_path.exists():
        try:
            run = json.loads(last_run_path.read_text(encoding="utf-8"))
            payload["last_run"] = {
                "started": run.get("started"),
                "finished": run.get("finished"),
                "generated": len(run.get("generated") or []),
                "translated": len(run.get("translated") or []),
                "errors": len(run.get("errors") or []),
                "stopped_by_budget": run.get("stopped_by_budget", False),
            }
        except (json.JSONDecodeError, OSError):
            logger.exception("Unreadable last_run.json")

    ledger_path = STATE_DIR / "cost-ledger.json"
    if ledger_path.exists():
        try:
            ledger = json.loads(ledger_path.read_text(encoding="utf-8"))
            month = dt.date.today().strftime("%Y-%m")
            payload["month_spend_usd"] = (ledger.get(month) or {}).get("total_usd", 0.0)
        except (json.JSONDecodeError, OSError):
            logger.exception("Unreadable cost ledger")

    return _cache(jsonify(payload), seconds=300)


@app.route("/api/search")
def api_search():
    """Ranked matches for the home page's search box (same engine as /search)."""
    query = (request.args.get("q") or "").strip()[:120]
    lang = request.args.get("lang", "en")
    if lang not in ALLOWED_LANGS:
        return jsonify(error=True, message=f"Unsupported language '{lang}'"), 400
    if len(query) < 2:
        return jsonify(error=False, query=query, results=[])
    found = report_search.search(query, report_parser.list_reports(str(REPORTS_DIR), lang), limit=10)
    results = [{"slug": r.slug, "title": r.title, "score": score, "match": how} for r, score, how in found["results"]]
    return _cache(jsonify(error=False, query=query, results=results, strong=found["strong"]), seconds=300)


@app.route("/api/reports")
def reports_list():
    lang = request.args.get("lang", "en")
    if lang not in ALLOWED_LANGS:
        return jsonify(error=True, message=f"Unsupported language '{lang}'"), 400

    reports = report_parser.list_reports(str(REPORTS_DIR), lang)
    response = jsonify(
        error=False,
        language=lang,
        count=len(reports),
        reports=[r.to_summary() for r in reports],
    )
    return _cache(response, seconds=60)


@app.route("/api/reports/<lang>/<slug>")
def report_detail(lang: str, slug: str):
    if lang not in ALLOWED_LANGS:
        abort(404)

    report = report_parser.get_report(str(REPORTS_DIR), lang, slug)
    if not report:
        abort(404)

    response = jsonify(error=False, report=report.to_detail())
    return _cache(response, seconds=300)


# ----- request endpoint with token-bucket rate limit --------------------------

_RATE_LIMIT_PER_HOUR = int(os.environ.get("REQUEST_REPORT_HOURLY_LIMIT", "20"))
_rate_lock = threading.Lock()
_recent_requests: dict[str, deque[float]] = {}


def _rate_limit_ok(client_ip: str) -> bool:
    now = dt.datetime.utcnow().timestamp()
    window = 3600
    with _rate_lock:
        bucket = _recent_requests.setdefault(client_ip, deque())
        while bucket and bucket[0] < now - window:
            bucket.popleft()
        if len(bucket) >= _RATE_LIMIT_PER_HOUR:
            return False
        bucket.append(now)
    return True


@app.route("/api/request-report", methods=["POST"])
def request_report():
    payload = request.get_json(silent=True) or {}
    disease = (payload.get("disease") or "").strip()
    if not disease:
        return jsonify(success=False, message="Missing 'disease' field"), 400
    if not DISEASE_NAME_RE.match(disease):
        return jsonify(success=False, message="Invalid disease name"), 400

    client_ip = request.headers.get("X-Forwarded-For", request.remote_addr or "unknown").split(",")[0].strip()
    if not _rate_limit_ok(client_ip):
        return jsonify(success=False, message="Too many requests, please try again later"), 429

    record = {
        "disease": disease,
        "language": payload.get("language", "en"),
        "client_timestamp": payload.get("timestamp"),
        "server_timestamp": dt.datetime.utcnow().isoformat() + "Z",
        "client_ip": client_ip,
        "user_agent": request.headers.get("User-Agent", ""),
    }

    timestamp = dt.datetime.utcnow().strftime("%Y%m%d_%H%M%S_%f")
    target = REQUESTS_DIR / f"request_{timestamp}.json"
    target.write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")
    logger.info("Saved disease request for %r from %s", disease, client_ip)
    return jsonify(success=True, message="Request received")


# ----- error handlers ---------------------------------------------------------

@app.errorhandler(404)
def not_found(_e):
    # Serve JSON for API paths, HTML otherwise
    if request.path.startswith("/api/") or request.accept_mimetypes.best == "application/json":
        return jsonify(error=True, message="Not found"), 404
    lang = normalise_lang(request.args.get("lang") or request.path.split("/", 2)[1] if "/" in request.path else "en")
    if lang not in SUPPORTED_LANGS:
        lang = "en"
    suggestions = report_parser.list_reports(str(REPORTS_DIR), lang)[:10]
    ctx = _base_context(lang)
    ctx.update(suggestions=suggestions)
    return render_template("404.html", **ctx), 404


@app.errorhandler(500)
def server_error(_e):
    logger.exception("Unhandled server error")
    if request.path.startswith("/api/"):
        return jsonify(error=True, message="Internal server error"), 500
    return "Internal server error", 500


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 8000))
    debug = os.environ.get("FLASK_DEBUG", "0") == "1"
    app.run(host="0.0.0.0", port=port, debug=debug)
