"""Markdown parsing for UpToCure reports.

Produces structured metadata (title, slug, date, summary) plus parsed HTML
from a directory of markdown files organised by language.

Reports may optionally include YAML front-matter at the top of the file:

    ---
    date: 2025-02-25
    summary: Optional one-line summary shown in the listing.
    model: gpt-5
    cost_usd: 0.42
    ---

If the front-matter is missing, the file's modification time is used as the
date and the first paragraph after the H1 is used as the summary.
"""

from __future__ import annotations

import html as html_lib
import logging
import os
import re
import unicodedata
from collections.abc import Iterable
from dataclasses import asdict, dataclass, field
from datetime import datetime
from functools import lru_cache

import markdown
import yaml
from bs4 import BeautifulSoup

from src import conditions, sections

logger = logging.getLogger(__name__)

MARKDOWN_EXTENSIONS = [
    "markdown.extensions.tables",
    "markdown.extensions.fenced_code",
    "markdown.extensions.codehilite",
    "markdown.extensions.smarty",
]

FRONT_MATTER_RE = re.compile(r"^---\s*\n(.*?)\n---\s*\n", re.DOTALL)
H1_RE = re.compile(r"^# (.+?)$", re.MULTILINE)
SLUG_STRIP_RE = re.compile(r"[^a-z0-9]+")
# Markdown link: [visible text](url). Visible text may contain any character
# except `]`; the URL stops at the first `)` (no support for nested parens).
MD_LINK_RE = re.compile(r"\[([^\]]+)\]\(([^)\s]+)\)")
# Surviving emphasis markers and other inline cruft we strip from the plain
# text fallback (we don't try to render emphasis in summaries).
MD_INLINE_NOISE_RE = re.compile(r"[*_`]+")
SUMMARY_MAX_CHARS = 240
# Search engines show ~155-160 characters of a meta description, and about half
# as many CJK characters (each is roughly twice as wide).
META_DESCRIPTION_MAX_CHARS = 158
META_DESCRIPTION_MAX_CHARS_BY_LANG = {"zh": 80}
SUMMARY_MAX_CHARS_BY_LANG = {"zh": 120}

# Template summaries written into the front-matter by older generator versions.
# They say nothing specific, so the first real paragraph is used instead.
BOILERPLATE_SUMMARY_RE = re.compile(
    r"^(recent research efforts aimed at curing|des efforts de recherche r[ée]cents visant [àa] gu[ée]rir)\b"
    r"|^(近期|最近)?[^。]{0,12}(旨在|致力于)?治愈.{0,40}的(近期|最新)?研究(工作|努力)?。?$",
    re.IGNORECASE,
)

# Headings outside the fixed section table (src/data/section_headings.yaml)
# that older reports use.
LOCALIZED_HEADINGS: dict[str, dict[str, str]] = {
    "fr": {"sources": "Sources"},
    "zh": {"sources": "来源"},
}
REFERENCE_HEADINGS = {"references", "références", "sources", "bibliography", "bibliographie", "参考文献", "来源"}

# Lines we skip when looking for the first real paragraph inside a chunk.
_SKIP_LINE_PREFIXES = ("#", "---", ">")


@dataclass
class Report:
    """Public representation of one report."""

    slug: str
    title: str
    date: str
    summary: str  # plain text, safe for meta tags / JSON-LD
    filename: str
    language: str
    content: str = ""
    metadata: dict = field(default_factory=dict)
    # HTML-rendered version of the summary for visible UI: markdown links
    # are converted to safe `<a>` tags; everything else is HTML-escaped.
    summary_html: str = ""
    # Plain text cut to a search-result-friendly length.
    meta_description: str = ""
    # ISO dates: `date_iso` is the last update, `first_published_iso` the first
    # publication (falls back to `date_iso`).
    date_iso: str = ""
    first_published_iso: str = ""
    # In-page table of contents: [{"id": ..., "title": ...}] for each H2.
    toc: list = field(default_factory=list)
    # Number of distinct references the report cites.
    sources: int = 0

    def to_summary(self) -> dict:
        """Listing payload (no HTML content)."""
        return {
            "slug": self.slug,
            "title": self.title,
            "date": self.date,
            "summary": self.summary,
            "summary_html": self.summary_html,
            "filename": self.filename,
            "language": self.language,
            "metadata": self.metadata,
        }

    def to_detail(self) -> dict:
        """Full payload including parsed HTML."""
        data = self.to_summary()
        data["content"] = self.content
        return data


def slugify(value: str) -> str:
    """Lowercase, hyphenated slug suitable for URLs and deep links.

    Transliterates accented characters first (Alström → Alstrom) so URLs stay
    readable and SEO-friendly.
    """
    decomposed = unicodedata.normalize("NFKD", value.strip())
    ascii_only = decomposed.encode("ascii", "ignore").decode("ascii")
    normalised = SLUG_STRIP_RE.sub("-", ascii_only.lower()).strip("-")
    return normalised or "report"


def _parse_front_matter(text: str) -> tuple[dict, str]:
    match = FRONT_MATTER_RE.match(text)
    if not match:
        return {}, text
    try:
        meta = yaml.safe_load(match.group(1)) or {}
        if not isinstance(meta, dict):
            meta = {}
    except yaml.YAMLError as exc:
        logger.warning("Invalid YAML front-matter ignored: %s", exc)
        meta = {}
    return meta, text[match.end():]


def _force_external_links(html: str) -> str:
    """Make every anchor open in a new tab with safe rel attributes."""
    soup = BeautifulSoup(html, "html.parser")
    for link in soup.find_all("a"):
        link["target"] = "_blank"
        link["rel"] = "noopener noreferrer"
    return str(soup)


def _strip_leading_h1(markdown_body: str) -> str:
    """Drop the body's `# Title` line: the page template renders the only H1."""
    lines = markdown_body.split("\n")
    for i, line in enumerate(lines):
        if not line.strip():
            continue
        if line.startswith("# "):
            del lines[i]
        break
    return "\n".join(lines).lstrip("\n")


def _localize_headings(markdown_body: str, language: str) -> str:
    """Render the fixed `## ` section names in the page's language.

    The translator leaves `## ` lines in English and relies on the shared table,
    so this also repairs translations published before that table existed.
    """
    extra = LOCALIZED_HEADINGS.get(language, {})

    def _swap(match: re.Match) -> str:
        text = match.group(2)
        replacement = sections.localize(text, language)
        if replacement is None and match.group(1) == "## ":
            replacement = extra.get(text.strip().lower())
        return f"{match.group(1)}{replacement}" if replacement else match.group(0)

    return re.sub(r"^(#{2} )(.+?)\s*$", _swap, markdown_body, flags=re.MULTILINE)


# `**Gene therapy.** Text…` at the start of a paragraph: a bold run-in label.
RUN_IN_LABEL_RE = re.compile(r"^\*\*([^*\n]{2,80}?)[.:。：]\*\*[ \t]*", re.MULTILINE)
EM_DASH_RE = re.compile(r"\s*—\s*")
# "<English paragraph> Translation: <French paragraph>": the translator echoed its source.
TRANSLATION_ECHO_RE = re.compile(r"^[^#\n][^\n]*\b(?:Translation|Traduction)\s*:\s*", re.MULTILINE)


def _tidy_prose(markdown_body: str, language: str) -> str:
    """Undo machine-writing tells in reports already published.

    In translations, an echoed English source before "Translation:" is dropped.
    Bold run-in labels become real `###` subheadings, and em dashes become
    commas (not in Chinese, where —— is ordinary punctuation). Reference
    bullets keep their `— Author, year` separator. New reports are written
    without either (see reports_generator/slop.py), so this only matters
    until the monthly refresh has regenerated the catalog.
    """
    if language != "en":
        markdown_body = TRANSLATION_ECHO_RE.sub("", markdown_body)
    markdown_body = RUN_IN_LABEL_RE.sub(lambda m: f"### {m.group(1).strip()}\n\n", markdown_body)
    if language == "zh":
        return markdown_body
    # ponytail: comma for every em dash; a rare dash that introduces a list reads a bit flat
    return "\n".join(
        line if line.lstrip().startswith(("- ", "* ")) else EM_DASH_RE.sub(", ", line)
        for line in markdown_body.split("\n")
    )


def _ref_key(href: str) -> str:
    return href.rstrip("/").lower()


def _enhance_html(html: str) -> tuple[str, list[dict], int]:
    """Add H2 anchors, number the reference list and turn inline sources into citations.

    Inline links to a listed reference become journal-style numbered
    superscripts (`¹`) that still open the source, with its title on hover.
    Returns the new HTML, the table of contents and the number of references.
    """
    soup = BeautifulSoup(html, "html.parser")
    toc: list[dict] = []
    used: set[str] = set()
    ref_list = None
    for heading in soup.find_all("h2"):
        text = heading.get_text(" ", strip=True)
        # Fixed sections share one anchor in every language (#outlook); other
        # headings use their slug, or a numbered id when the slug is empty
        # (Chinese text has no ASCII to keep).
        anchor = sections.section_id(text) or slugify(text)
        if anchor == "report" and not re.search(r"[a-z0-9]", text.lower()):
            anchor = f"section-{len(toc) + 1}"
        base, n = anchor, 2
        while anchor in used:
            anchor, n = f"{base}-{n}", n + 1
        used.add(anchor)
        heading["id"] = anchor
        toc.append({"id": anchor, "title": text})

        if anchor == "references" or text.strip().lower() in REFERENCE_HEADINGS:
            ref_list = heading.find_next_sibling(["ul", "ol"])

    numbers: dict[str, int] = {}
    if ref_list is not None:
        ref_list.name = "ol"
        ref_list["class"] = "references"
        for item in ref_list.find_all("li", recursive=False):
            link = item.find("a")
            key = _ref_key(link.get("href")) if link else item.get_text(strip=True).lower()
            if key in numbers:
                item.decompose()
                continue
            numbers[key] = len(numbers) + 1
            item["id"] = f"ref-{numbers[key]}"

        for link in soup.find_all("a", href=True):
            n = numbers.get(_ref_key(link["href"]))
            if not n or link.find_parent("ol", class_="references"):
                continue
            prev = link.previous_sibling
            if isinstance(prev, str):
                prev.replace_with(prev.rstrip())
            title = link.get_text(" ", strip=True)
            cite = soup.new_tag("sup", attrs={"class": "cite"})
            link.replace_with(cite)
            link.string = str(n)
            link["title"] = title
            link["aria-label"] = f"[{n}] {title}"
            cite.append(link)

    for link in soup.find_all("a"):
        link["target"] = "_blank"
        link["rel"] = "noopener noreferrer"
    return str(soup), toc, len(numbers)


def _to_iso(value) -> str:
    if hasattr(value, "strftime"):
        return value.strftime("%Y-%m-%d")
    if isinstance(value, str):
        for fmt in ("%Y-%m-%d", "%Y/%m/%d", "%B %d, %Y"):
            try:
                return datetime.strptime(value.strip(), fmt).strftime("%Y-%m-%d")
            except ValueError:
                continue
    return ""


def _first_paragraph(markdown_body: str) -> str:
    """Return the first real (non-heading) paragraph from a markdown body.

    Robust to chunks that mix a heading and a paragraph without a blank line in
    between (e.g. ``## Introduction\\n<paragraph>``): leading heading / HR /
    blockquote lines are skipped inside each chunk before the rest is joined
    back into a single line.
    """
    for chunk in markdown_body.split("\n\n"):
        lines = chunk.strip().split("\n")
        # Strip leading heading / HR / blockquote / blank lines.
        while lines and (not lines[0].strip() or lines[0].lstrip().startswith(_SKIP_LINE_PREFIXES)):
            lines.pop(0)
        text = "\n".join(lines).strip()
        if not text:
            continue
        # Skip pure list / bullet chunks: a paragraph that *opens* with a
        # bullet usually means the section has no prose intro yet.
        if text.lstrip().startswith(("- ", "* ", "• ", "+ ")):
            continue
        return re.sub(r"\s+", " ", text)
    return ""


def _safe_url(url: str) -> str | None:
    """Return an attribute-escaped URL if it uses a safe scheme, else None."""
    url = url.strip()
    if not re.match(r"^(https?:|mailto:|/)", url, re.IGNORECASE):
        return None
    return html_lib.escape(url, quote=True)


def _truncate_segment(text: str, limit: int) -> tuple[str, bool]:
    """Cut `text` at the last sentence or word boundary within `limit` chars.

    Returns (cut_text, was_truncated). The cut text never exceeds `limit`.
    """
    if len(text) <= limit:
        return text, False
    window = text[:limit].rstrip()
    # Prefer a sentence-ish break in the back half of the window.
    soft_floor = int(limit * 0.55)
    for sep in (". ", "。", "; ", "；", " — ", " – ", ", ", "，"):
        idx = window.rfind(sep)
        if idx >= soft_floor:
            return window[: idx + 1].rstrip(), True
    # Otherwise cut at the last whitespace, falling back to a hard slice.
    space = window.rfind(" ")
    cut = window[:space] if space > 0 else window
    return cut.rstrip(".,;:—– "), True


def _build_summary(raw_paragraph: str, limit: int = SUMMARY_MAX_CHARS) -> tuple[str, str]:
    """From a single markdown paragraph, produce ``(plain_text, html)``.

    - Markdown links are inlined as their visible text in the plain version and
      rendered as `<a>` tags (with safe ``target=_blank rel=...``) in the HTML
      version.
    - Both versions are smart-truncated at the same boundary so the visible
      length is consistent, with `…` appended when content is dropped.
    - Anything that isn't a markdown link is HTML-escaped in the HTML version
      so we never accidentally inject markup.
    """
    if not raw_paragraph:
        return "", ""

    raw = MD_INLINE_NOISE_RE.sub("", raw_paragraph)

    # Split into alternating text / link segments without overlap.
    segments: list[tuple[str, str, str | None]] = []
    cursor = 0
    for match in MD_LINK_RE.finditer(raw):
        if match.start() > cursor:
            segments.append(("text", raw[cursor : match.start()], None))
        segments.append(("link", match.group(1), match.group(2)))
        cursor = match.end()
    if cursor < len(raw):
        segments.append(("text", raw[cursor:], None))

    plain_parts: list[str] = []
    html_parts: list[str] = []
    visible = 0
    truncated = False

    for kind, text, url in segments:
        remaining = limit - visible
        if remaining <= 0:
            truncated = True
            break

        if len(text) <= remaining:
            plain_parts.append(text)
            html_parts.append(_render_segment(kind, text, url))
            visible += len(text)
            continue

        if kind == "link":
            # Don't render a half-cut link: drop it entirely and stop here.
            truncated = True
            break

        cut, was_cut = _truncate_segment(text, remaining)
        if cut:
            plain_parts.append(cut)
            html_parts.append(_render_segment("text", cut, None))
        truncated = truncated or was_cut
        break

    plain = "".join(plain_parts)
    html = "".join(html_parts)
    if truncated:
        # Trim trailing whitespace + dangling punctuation only when we actually
        # cut content off, then add the ellipsis. If nothing was truncated we
        # preserve the source paragraph as-is (incl. its terminal period).
        plain = plain.rstrip(" .,;:—–") + " …"
        html = html.rstrip(" .,;:—–") + " …"
    return plain, html


def _render_segment(kind: str, text: str, url: str | None) -> str:
    """Render one prepared segment to its HTML form."""
    if kind == "link" and url:
        safe_url = _safe_url(url)
        escaped = html_lib.escape(text)
        if safe_url is None:
            return escaped
        return f'<a href="{safe_url}" target="_blank" rel="noopener noreferrer">{escaped}</a>'
    return html_lib.escape(text)


def _format_date(value) -> str:
    if isinstance(value, datetime):
        return value.strftime("%B %d, %Y")
    if hasattr(value, "strftime"):  # datetime.date
        return value.strftime("%B %d, %Y")
    if isinstance(value, str):
        for fmt in ("%Y-%m-%d", "%Y/%m/%d", "%B %d, %Y"):
            try:
                return datetime.strptime(value, fmt).strftime("%B %d, %Y")
            except ValueError:
                continue
        return value
    return ""


@lru_cache(maxsize=512)
def _parse_file(path: str, mtime_ns: int, language: str) -> Report:
    """Read + parse a single markdown file. Cached on (path, mtime)."""
    with open(path, encoding="utf-8") as fh:
        raw = fh.read()

    meta, body = _parse_front_matter(raw)

    filename = os.path.basename(path)
    slug = slugify(meta.get("slug") or os.path.splitext(filename)[0])

    title_match = H1_RE.search(body)
    title = (meta.get("title") or (title_match.group(1) if title_match else "Untitled")).strip()
    # Reviewed common names (e.g. "Mucoviscidose", not "Fibrose kystique").
    if language != "en":
        title = conditions.localized_name(slug, language) or title

    date_value = meta.get("date")
    if not date_value:
        date_value = datetime.fromtimestamp(os.path.getmtime(path))
    date_str = _format_date(date_value)
    date_iso = _to_iso(date_value)
    first_published_iso = _to_iso(meta.get("first_published")) or date_iso

    body = body.replace("] (", "](")  # legacy fix for stray spaces in links
    body = _strip_leading_h1(body)
    body = _localize_headings(body, language)
    body = _tidy_prose(body, language)

    front_summary = str(meta.get("summary") or "").strip()
    if BOILERPLATE_SUMMARY_RE.match(front_summary):
        front_summary = ""
    summary_source = (front_summary or _first_paragraph(body)).strip()
    summary_text, summary_html = _build_summary(
        summary_source, limit=SUMMARY_MAX_CHARS_BY_LANG.get(language, SUMMARY_MAX_CHARS)
    )
    meta_description, _ = _build_summary(
        summary_source,
        limit=META_DESCRIPTION_MAX_CHARS_BY_LANG.get(language, META_DESCRIPTION_MAX_CHARS),
    )

    html = markdown.markdown(body, extensions=MARKDOWN_EXTENSIONS)
    html, toc, sources = _enhance_html(html)

    return Report(
        slug=slug,
        title=title,
        date=date_str,
        summary=summary_text,
        summary_html=summary_html,
        meta_description=meta_description,
        date_iso=date_iso,
        first_published_iso=first_published_iso,
        toc=toc,
        sources=sources,
        filename=filename,
        language=language,
        content=html,
        metadata={
            k: v for k, v in meta.items() if k not in {"title", "date", "summary", "slug", "first_published"}
        },
    )


def _iter_markdown_files(directory: str) -> Iterable[str]:
    if not os.path.isdir(directory):
        return []
    return sorted(
        os.path.join(directory, name)
        for name in os.listdir(directory)
        if name.endswith(".md")
    )


def list_reports(reports_root: str, language: str) -> list[Report]:
    """Return all reports for a language, ordered by title."""
    lang_dir = os.path.join(reports_root, language)
    if not os.path.isdir(lang_dir):
        logger.info("Language directory missing: %s", lang_dir)
        return []

    reports: list[Report] = []
    for path in _iter_markdown_files(lang_dir):
        try:
            reports.append(_parse_file(path, os.stat(path).st_mtime_ns, language))
        except Exception:  # noqa: BLE001 - we log and skip individual files
            logger.exception("Failed to parse %s", path)
    reports.sort(key=lambda r: r.title.lower())
    return reports


def get_report(reports_root: str, language: str, slug: str) -> Report | None:
    """Look up one report by slug for a given language."""
    for report in list_reports(reports_root, language):
        if report.slug == slug:
            return report
    return None


def clear_cache() -> None:
    """Reset the parse cache (used in tests / hot-reload)."""
    _parse_file.cache_clear()


# ---- backwards-compatible helpers ----

def process_reports(reports_dir: str = "reports", lang: str = "en") -> list[dict]:
    """Legacy helper kept for any caller relying on dict output."""
    return [asdict(r) for r in list_reports(reports_dir, lang)]


def parse_markdown(markdown_content: str, links_in_new_tab: bool = True) -> str:
    """Parse a raw markdown string to HTML (used by tests and tools)."""
    html = markdown.markdown(markdown_content, extensions=MARKDOWN_EXTENSIONS)
    if links_in_new_tab:
        html = _force_external_links(html)
    return html
