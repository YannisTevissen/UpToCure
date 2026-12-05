#!/usr/bin/env python3
"""Markdown report translator for UpToCure.

By default the translator uses the configurable LLM client from `llm.py`.
A `--provider deepl` flag is kept for backwards compatibility if a DeepL key
is set in DEEPL_API_KEY.
"""

from __future__ import annotations

import argparse
import logging
import os
import re
import sys
import unicodedata
from pathlib import Path
from typing import Iterable

import yaml
from dotenv import load_dotenv
from tqdm import tqdm

from llm import LLMClient, untranslated_lines

load_dotenv()

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
logger = logging.getLogger("translator")

LANG_NAMES = {
    "en": "English", "fr": "French", "es": "Spanish", "de": "German",
    "it": "Italian", "pt": "Portuguese", "nl": "Dutch", "ru": "Russian",
    "zh": "Chinese (Simplified)", "ja": "Japanese", "ar": "Arabic",
    "pl": "Polish", "tr": "Turkish", "ko": "Korean", "uk": "Ukrainian",
}


def lang_name(code: str) -> str:
    return LANG_NAMES.get(code.lower(), code)


# Reviewed common disease names per language (built from Wikidata, see
# UpToCure/scripts/build_conditions.py). A literal translation is often not the
# name readers search for: "Cystic Fibrosis" is "Mucoviscidose" in French.
CONDITIONS_PATH = Path(__file__).resolve().parent.parent / "UpToCure" / "src" / "data" / "conditions.yaml"

# Fixed `## ` section headings in every language, shared with the site
# (UpToCure/src/data/section_headings.yaml). The line translator skips `## `
# lines so these names stay identical across reports.
SECTIONS_PATH = CONDITIONS_PATH.parent / "section_headings.yaml"


def _normalize_heading(text: str) -> str:
    text = unicodedata.normalize("NFKC", text).replace("\u2019", "'")
    text = re.sub(r"[\-\u2010-\u2015\u2212]", "\u2013", text)
    return re.sub(r"\s+", " ", text).strip().rstrip(".:").strip().casefold()


def section_heading(english: str, target_lang: str) -> str | None:
    """Translated name of a fixed section heading, or None for any other heading."""
    try:
        data = yaml.safe_load(SECTIONS_PATH.read_text(encoding="utf-8")) or {}
    except (OSError, yaml.YAMLError):
        return None
    key = _normalize_heading(english)
    for entry in data.get("sections") or []:
        template, target = str(entry.get("en", "")), entry.get(target_lang)
        if not target:
            continue
        parts = _normalize_heading(template).split("{start}")
        found = re.fullmatch(r"(\d{4})".join(re.escape(part) for part in parts), key)
        if found:
            return str(target).replace("{start}", found.group(1)) if found.groups() else str(target)
    return None


def known_name(english_title: str, target_lang: str) -> str | None:
    """Reviewed name for `english_title` in `target_lang`, if any."""
    try:
        data = yaml.safe_load(CONDITIONS_PATH.read_text(encoding="utf-8")) or {}
    except (OSError, yaml.YAMLError):
        return None
    wanted = english_title.strip().lower()
    for entry in data.values():
        if isinstance(entry, dict) and str(entry.get("name_en", "")).strip().lower() == wanted:
            return entry.get(f"name_{target_lang}")
    return None


def _capitalize(text: str) -> str:
    """Uppercase a leading Latin letter only: 'α1-…' must not become 'Α1-…'."""
    first = text[:1]
    if first.isascii() or "LATIN" in unicodedata.name(first, ""):
        return first.upper() + text[1:]
    return text


def _translate_headings(body: str, src: str, tgt: str, client: LLMClient | None = None) -> str:
    """Translate the `## ` lines the line translator skipped.

    Fixed section names come from the shared table; any other `## ` heading
    (none in today's template) is sent to the model so it never stays English.
    """
    lines = body.split("\n")
    for i, line in enumerate(lines):
        if not line.startswith("## "):
            continue
        text = line[3:].strip()
        known = section_heading(text, tgt)
        if known:
            lines[i] = "## " + known
        elif client is not None:
            lines[i] = "## " + client.translate(text, lang_name(src), lang_name(tgt)).strip()
    return "\n".join(lines)


# ---- LLM-based translation ---------------------------------------------------

def _split_front_matter(content: str) -> tuple[str | None, str]:
    """Return (front_matter_yaml, body). Front matter is None when absent."""
    if content.startswith("---\n"):
        end = content.find("\n---\n", 4)
        if end != -1:
            return content[4:end], content[end + 5:].lstrip("\n")
    return None, content


def translate_markdown_llm(content: str, src: str, tgt: str, client: LLMClient) -> str:
    # Front matter is translated structurally (only human-readable values);
    # feeding it through line translation corrupts the YAML.
    fm_raw, body = _split_front_matter(content)
    lines = body.split("\n")
    translated_body = "\n".join(client.translate_lines(lines, lang_name(src), lang_name(tgt)))
    translated_body = _translate_headings(translated_body, src, tgt, client)
    if fm_raw is None:
        return translated_body
    try:
        meta = yaml.safe_load(fm_raw) or {}
    except yaml.YAMLError:
        meta = {}
    if not isinstance(meta, dict):
        meta = {}
    source_title = meta.get("title") if isinstance(meta.get("title"), str) else None
    # Old generator versions wrote a template summary ("Recent research efforts
    # aimed at curing X."). Translating it only spreads it; the site falls back to
    # the first paragraph when there is no summary.
    if str(meta.get("summary", "")).lower().startswith("recent research efforts aimed at curing"):
        meta.pop("summary")
    for key in ("title", "summary"):
        value = meta.get(key)
        if isinstance(value, str) and value.strip():
            translated = client.translate(value, lang_name(src), lang_name(tgt)).strip()
            meta[key] = _capitalize(translated)
    if source_title and (reviewed := known_name(source_title, tgt)):
        meta["title"] = reviewed
    # Lets the refresh job re-translate the catalog when the model changes.
    meta["translated_with"] = client.config.translation_model
    # English lines still left after the per-line retry (0 when clean). Its
    # presence also tells the refresh job this file went through that check.
    meta["untranslated_lines"] = untranslated_lines(translated_body)
    # Keep the body H1 in sync with the translated title: the line translator
    # occasionally leaves headings in the source language.
    title = meta.get("title")
    if isinstance(title, str) and title.strip():
        body_lines = translated_body.split("\n")
        for i, line in enumerate(body_lines):
            if line.startswith("# "):
                body_lines[i] = f"# {title}"
                break
            if line.strip():
                break
        translated_body = "\n".join(body_lines)
    fm = yaml.safe_dump(meta, sort_keys=False, allow_unicode=True).strip()
    return f"---\n{fm}\n---\n\n{translated_body}"


# ---- Optional DeepL fallback -------------------------------------------------

def translate_markdown_deepl(content: str, src: str, tgt: str) -> str:
    try:
        import deepl  # type: ignore
    except ImportError as exc:
        raise RuntimeError("DeepL provider requested but 'deepl' package not installed") from exc

    api_key = os.environ.get("DEEPL_API_KEY")
    if not api_key:
        raise RuntimeError("DEEPL_API_KEY not set")

    translator = deepl.Translator(api_key)
    lines = content.split("\n")
    non_empty: list[tuple[int, str]] = [(i, line) for i, line in enumerate(lines) if line.strip()]
    if non_empty:
        results = translator.translate_text(
            [line for _, line in non_empty],
            source_lang=src.upper() if src.upper() != "AUTO" else None,
            target_lang=tgt.upper(),
            preserve_formatting=True,
            tag_handling="html",
        )
        if not isinstance(results, list):
            results = [results]
        for (idx, _), result in zip(non_empty, results):
            lines[idx] = result.text
    return "\n".join(lines)


# ---- file orchestration ------------------------------------------------------

def _find_source_files(source_dir: Path) -> list[Path]:
    if not source_dir.is_dir():
        return []
    return sorted(source_dir.glob("*.md"))


def translate_file(
    src_path: Path,
    target_dir: Path,
    *,
    source_lang: str,
    target_lang: str,
    provider: str = "llm",
    client: LLMClient | None = None,
    force: bool = False,
    translate_filename: bool = False,
) -> Path | None:
    """Translate one markdown report.

    The filename stem is kept identical to the source by default so that both
    language versions share the same URL slug — the site's hreflang pairing
    and language switcher rely on same-slug matching.
    """
    target_dir.mkdir(parents=True, exist_ok=True)

    if translate_filename:
        stem = src_path.stem
        if provider == "llm":
            translated_stem = (client or LLMClient()).translate(
                stem, lang_name(source_lang), lang_name(target_lang)
            ).strip().strip(".")
        else:
            translated_stem = stem  # DeepL path keeps original to avoid extra calls
        target_path = target_dir / f"{translated_stem}.md"
    else:
        target_path = target_dir / src_path.name

    if target_path.exists() and not force:
        logger.info("Skip (exists): %s", target_path.name)
        return target_path

    logger.info("Translating %s -> %s", src_path.name, target_path.name)
    content = src_path.read_text(encoding="utf-8")

    if provider == "deepl":
        translated = translate_markdown_deepl(content, source_lang, target_lang)
    else:
        translated = translate_markdown_llm(content, source_lang, target_lang, client or LLMClient())

    target_path.write_text(translated, encoding="utf-8")
    return target_path


def translate_all(
    source_dir: Path,
    target_dir: Path,
    *,
    source_lang: str,
    target_lang: str,
    provider: str,
    force: bool,
) -> None:
    files = _find_source_files(source_dir)
    if not files:
        logger.warning("No markdown files in %s", source_dir)
        return
    client = LLMClient() if provider == "llm" else None
    for path in tqdm(files, desc=f"{source_lang}->{target_lang}"):
        try:
            translate_file(
                path, target_dir,
                source_lang=source_lang, target_lang=target_lang,
                provider=provider, client=client, force=force,
            )
        except Exception:
            logger.exception("Failed translating %s", path.name)


# ---- CLI ---------------------------------------------------------------------

def main(argv: Iterable[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description="Translate UpToCure markdown reports.")
    ap.add_argument("--source-lang", default="en")
    ap.add_argument("--target-lang", required=True)
    ap.add_argument("--source-dir", default=None, help="Directory containing source markdown files")
    ap.add_argument("--target-dir", default=None, help="Output directory (defaults under UpToCure/reports/<lang>)")
    ap.add_argument("--file", default=None, help="Translate a single file instead of a directory")
    ap.add_argument("--provider", choices=["llm", "deepl"], default="llm")
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--debug", action="store_true")
    args = ap.parse_args(list(argv) if argv is not None else None)

    if args.debug:
        logger.setLevel(logging.DEBUG)

    repo_root = Path(__file__).resolve().parent.parent
    source_dir = Path(args.source_dir) if args.source_dir else repo_root / "UpToCure" / "reports" / args.source_lang
    target_dir = Path(args.target_dir) if args.target_dir else repo_root / "UpToCure" / "reports" / args.target_lang

    if args.file:
        src_path = Path(args.file)
        if not src_path.exists():
            src_path = source_dir / args.file
        if not src_path.exists():
            logger.error("File not found: %s", args.file)
            sys.exit(1)
        client = LLMClient() if args.provider == "llm" else None
        translate_file(
            src_path, target_dir,
            source_lang=args.source_lang, target_lang=args.target_lang,
            provider=args.provider, client=client, force=args.force,
        )
    else:
        translate_all(
            source_dir, target_dir,
            source_lang=args.source_lang, target_lang=args.target_lang,
            provider=args.provider, force=args.force,
        )


if __name__ == "__main__":
    main()
