"""Open Graph cards: one 1200x630 PNG per report, rendered with Pillow.

Cards are cached on disk by a hash of their text, so each one is drawn once
per title/date and then served as a static file.
"""

from __future__ import annotations

import hashlib
import logging
import re
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

logger = logging.getLogger(__name__)

WIDTH, HEIGHT = 1200, 630
MARGIN = 80
BACKGROUND = (243, 247, 248)
ACCENT = (15, 118, 110)  # --color-primary
TEXT = (20, 48, 60)  # --color-heading
MUTED = (74, 93, 106)  # --color-text-muted

# First font found wins. Ubuntu (production) ships DejaVu; macOS paths help local dev.
_BOLD_FONTS = (
    "/usr/share/fonts/truetype/dejavu/DejaVuSerif-Bold.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/System/Library/Fonts/Supplemental/Georgia Bold.ttf",
    "/Library/Fonts/Arial Bold.ttf",
)
# CJK-capable fonts, used when the text contains Chinese/Japanese/Korean.
# Production installs fonts-noto-cjk (see .github/workflows/deploy.yml).
_CJK_BOLD_FONTS = (
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc",
    "/usr/share/fonts/opentype/noto/NotoSerifCJK-Bold.ttc",
    "/System/Library/Fonts/PingFang.ttc",
    "/System/Library/Fonts/STHeiti Medium.ttc",
)
_CJK_REGULAR_FONTS = (
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    "/System/Library/Fonts/PingFang.ttc",
    "/System/Library/Fonts/STHeiti Light.ttc",
)
_CJK_RE = re.compile(r"[\u2e80-\u9fff\uf900-\ufaff\uff00-\uffef]")
_REGULAR_FONTS = (
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/System/Library/Fonts/Supplemental/Arial.ttf",
    "/Library/Fonts/Arial.ttf",
)


def _has_cjk(text: str) -> bool:
    return bool(_CJK_RE.search(text))


@lru_cache(maxsize=32)
def _font(bold: bool, size: int, cjk: bool = False) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    if cjk:
        candidates = _CJK_BOLD_FONTS if bold else _CJK_REGULAR_FONTS
    else:
        candidates = _BOLD_FONTS if bold else _REGULAR_FONTS
    for candidate in candidates:
        if Path(candidate).exists():
            return ImageFont.truetype(candidate, size)
    if cjk:
        logger.warning("No CJK font installed; Chinese OG text will not render")
    return ImageFont.load_default(size=size)


def _tokens(text: str) -> list[str]:
    """Words for Latin text; single characters for CJK runs (no spaces there)."""
    tokens: list[str] = []
    for word in text.split():
        if _has_cjk(word):
            tokens.extend(re.findall(r"[\u2e80-\u9fff\uf900-\ufaff\uff00-\uffef]|[^\u2e80-\u9fff\uf900-\ufaff\uff00-\uffef]+", word))
        else:
            tokens.append(word)
    return tokens


def _wrap(draw: ImageDraw.ImageDraw, text: str, font, max_width: int) -> list[str]:
    lines: list[str] = []
    current = ""
    for word in _tokens(text):
        joiner = "" if (_has_cjk(word) or _has_cjk(current[-1:])) else " "
        candidate = f"{current}{joiner}{word}".strip()
        if draw.textlength(candidate, font=font) <= max_width or not current:
            current = candidate
        else:
            lines.append(current)
            current = word
    if current:
        lines.append(current)
    return lines


def _fit_title(draw: ImageDraw.ImageDraw, title: str, max_width: int, max_lines: int = 3):
    cjk = _has_cjk(title)
    for size in (84, 76, 68, 60, 54, 48):
        font = _font(True, size, cjk)
        lines = _wrap(draw, title, font, max_width)
        if len(lines) <= max_lines:
            return font, lines, size
    font = _font(True, 48, cjk)
    lines = _wrap(draw, title, font, max_width)[:max_lines]
    lines[-1] = lines[-1].rstrip(".,;: ") + "…"
    return font, lines, 48


def _draw(title: str, subtitle: str, footer: str, logo_path: Path | None) -> Image.Image:
    image = Image.new("RGB", (WIDTH, HEIGHT), BACKGROUND)
    draw = ImageDraw.Draw(image)
    draw.rectangle([0, 0, 18, HEIGHT], fill=ACCENT)

    x = MARGIN
    y = MARGIN
    if logo_path and logo_path.exists():
        try:
            logo = Image.open(logo_path).convert("RGBA")
            logo.thumbnail((72, 72))
            image.paste(logo, (x, y), logo)
        except OSError:
            logger.warning("Could not load OG logo %s", logo_path)
    draw.text((x + 92, y + 14), "UpToCure", font=_font(True, 40), fill=TEXT)

    font, lines, size = _fit_title(draw, title, WIDTH - 2 * MARGIN)
    line_height = int(size * 1.18)
    block_height = line_height * len(lines)
    y = max(210, (HEIGHT - block_height) // 2 + 10)
    for line in lines:
        draw.text((x, y), line, font=font, fill=TEXT)
        y += line_height

    draw.text((x, y + 18), subtitle, font=_font(False, 34, _has_cjk(subtitle)), fill=ACCENT)
    draw.text((x, HEIGHT - MARGIN - 28), footer, font=_font(False, 28, _has_cjk(footer)), fill=MUTED)
    return image


def render_card(
    *, title: str, subtitle: str, footer: str, cache_dir: Path, logo_path: Path | None = None
) -> Path:
    """Return the path of the PNG card, rendering it on first request."""
    key = hashlib.sha256(f"v2|{title}|{subtitle}|{footer}".encode()).hexdigest()[:24]
    target = cache_dir / f"{key}.png"
    if target.exists():
        return target
    cache_dir.mkdir(parents=True, exist_ok=True)
    tmp = target.with_suffix(".tmp")
    _draw(title, subtitle, footer, logo_path).save(tmp, "PNG", optimize=True)
    tmp.replace(target)
    return target
