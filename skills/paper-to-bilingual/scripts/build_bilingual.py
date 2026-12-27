#!/usr/bin/env python3
"""Build a standalone bilingual (EN/ZH) paper edition from a paired Markdown source.

Zero third-party dependencies (Python 3.11+ standard library only).

Input contract
--------------
Accepts either a Markdown file directly (e.g. ``paper.md`` or ``bilingual.md``)
or a directory containing ``bilingual.md`` (or ``bilingual/bilingual.md``):

    ---
    title_en: ...
    title_zh: ...
    authors: ...
    venue: ...
    year: ...
    source_url: ...
    source_lang: en        # en | zh
    layout: split          # split | stacked
    ---

    ## 1. Introduction / 1. 引言

    <!-- EN -->
    English Markdown paragraph.
    <!-- ZH -->
    中文 Markdown 段落。

Usage
-----
    python3 scripts/build_bilingual.py <input.md | dir>
        [--output-dir DIR] [--formats md,html,pdf] [--layout split|stacked]
        [--source-lang en|zh] [--shared-assets-dir DIR ...] [--macros FILE]
        [--chrome PATH] [--katex-archive FILE] [--katex-dir DIR] [--no-katex]
        [--single-file] [--log-path FILE] [--strict]
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import html
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Iterable
from urllib.parse import unquote, urlsplit

SKILL_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_CSS = SKILL_ROOT / "assets" / "style.css"
DEFAULT_KATEX_ARCHIVE = SKILL_ROOT / "assets" / "katex-0.16.22.tar.gz"

MARKER_RE = re.compile(r"^\s*<!--\s*(EN|ZH)\s*-->\s*$", re.IGNORECASE)
HEADING_RE = re.compile(r"^(#{1,6})\s+(.*\S)\s*$")
FENCE_OPEN_RE = re.compile(r"^ {0,3}(`{3,}|~{3,})([^\n]*)$")
HR_RE = re.compile(r"^ {0,3}(?:(\*\s*){3,}|(-\s*){3,}|(_\s*){3,})$")
UL_ITEM_RE = re.compile(r"^( *)([-*+])\s+(.*)$")
OL_ITEM_RE = re.compile(r"^( *)(\d+)[.)]\s+(.*)$")
TABLE_SEP_CELL_RE = re.compile(r"^:?-{3,}:?$")

# Matches ![alt](target) or ![alt](<target with spaces> "optional title")
IMAGE_LINK_RE = re.compile(
    r"!\[([^\]]*)\]\((?:<([^>\n]+)>|([^)\s]+))(?:\s+(?:\"[^\"]*\"|'[^']*'))?\)"
)
PLACEHOLDER_RE = re.compile(
    r"(\bTODO\b|\bTBD\b|待翻译|待补|\[translation\]|\[中文\]|Lorem ipsum|〈[^〉]+〉)"
)
CJK_RE = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff]")
LATIN_RE = re.compile(r"[A-Za-z]")

_MATH_DISPLAY_PATTERNS = (
    re.compile(r"(?<!\\)\$\$(.+?)(?<!\\)\$\$", re.DOTALL),
    re.compile(r"\\\[(.+?)\\\]", re.DOTALL),
)
_MATH_INLINE_PATTERNS = (
    re.compile(r"(?<!\\)\$(?!\$)([^\n$]+?)(?<!\\)\$"),
    re.compile(r"\\\((.+?)\\\)", re.DOTALL),
)
_URL_SCHEME_RE = re.compile(r"^([A-Za-z][A-Za-z0-9+.-]*):")
_SAFE_DATA_IMAGE_RE = re.compile(
    r"^data:image/(?:png|jpeg|jpg|gif|webp|avif);base64,[A-Za-z0-9+/=\s]+$",
    re.IGNORECASE,
)
_CTRL_CHAR_RE = re.compile(r"[\x00-\x1f\x7f]")
_WINDOWS_DRIVE_RE = re.compile(r"^[A-Za-z]:[\\/]")
_INLINE_IMAGE_MIMES: dict[str, str] = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".gif": "image/gif",
    ".webp": "image/webp",
    ".avif": "image/avif",
}
_INLINE_FONT_MIMES: dict[str, str] = {
    ".woff2": "font/woff2",
    ".woff": "font/woff",
    ".ttf": "font/ttf",
    ".otf": "font/otf",
}
_FONT_FACE_RE = re.compile(r"@font-face\s*\{([^}]*)\}", re.IGNORECASE)
_CSS_SRC_PROP_RE = re.compile(r"(src\s*:\s*)([^;]+)", re.IGNORECASE)
_CSS_URL_RE = re.compile(r"url\(\s*['\"]?([^)'\"\s]+)['\"]?\s*\)", re.IGNORECASE)


class BilingualError(RuntimeError):
    """A user-facing source, format, or build error."""


class ImagePathEscapeError(BilingualError):
    """Raised when a local image reference escapes allowed source/shared roots."""


class UnsafeImageSchemeError(BilingualError):
    """Raised when an image reference uses a forbidden or unsupported URL scheme."""


@dataclass
class Heading:
    level: int
    en: str
    zh: str
    line: int = 0
    kind: str = "heading"


@dataclass
class Pair:
    en: str
    zh: str
    line: int = 0
    kind: str = "pair"


@dataclass
class Section:
    heading: Heading | None
    elements: list[Heading | Pair] = field(default_factory=list)

    @property
    def pairs(self) -> list[Pair]:
        return [element for element in self.elements if isinstance(element, Pair)]


@dataclass
class Document:
    meta: dict[str, str]
    sections: list[Section]
    source_path: Path

    @property
    def pairs(self) -> list[Pair]:
        return [pair for section in self.sections for pair in section.pairs]


def _is_fence_close(line: str, fence_char: str, fence_len: int) -> bool:
    stripped = line.lstrip(" ")
    leading = len(line) - len(stripped)
    if leading > 3:
        return False
    core = stripped.rstrip()
    return len(core) >= fence_len and set(core) == {fence_char}


def _strip_quotes(value: str) -> str:
    value = value.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
        return value[1:-1]
    return value


def parse_front_matter(lines: list[str]) -> tuple[dict[str, str], int]:
    """Return (metadata, first body line index)."""
    if not lines or lines[0].strip() != "---":
        return {}, 0
    end = None
    for index in range(1, len(lines)):
        if lines[index].strip() == "---":
            end = index
            break
    if end is None:
        raise BilingualError("front matter opened with '---' but never closed")
    meta: dict[str, str] = {}
    for index in range(1, end):
        raw = lines[index]
        if not raw.strip() or raw.lstrip().startswith("#"):
            continue
        if ":" not in raw:
            raise BilingualError(
                f"front matter line {index + 1} is not 'key: value': {raw!r}"
            )
        key, value = raw.split(":", 1)
        meta[key.strip()] = _strip_quotes(value)
    return meta, end + 1


def split_heading(text: str, source_lang: str = "en") -> tuple[str, str]:
    """Split 'A / B' into (en, zh); respect source_lang when Chinese leads."""
    if " / " in text:
        left, right = text.split(" / ", 1)
        left, right = left.strip(), right.strip()
        if left and right:
            if (
                source_lang == "zh"
                and CJK_RE.search(left)
                and not CJK_RE.search(right)
                and LATIN_RE.search(right)
            ):
                return right, left
            return left, right
    cleaned = text.strip()
    return cleaned, cleaned


def parse_document(text: str, source_path: Path | str = "<memory>") -> Document:
    """Parse a paired bilingual Markdown document with code-fence awareness."""
    if text.startswith("\ufeff"):
        text = text[1:]
    lines = text.splitlines()
    meta, start = parse_front_matter(lines)
    source_path = Path(source_path)

    source_lang = meta.get("source_lang", "en").strip().lower() or "en"
    if source_lang not in ("en", "zh"):
        raise BilingualError("front matter source_lang must be 'en' or 'zh'")
    meta["source_lang"] = source_lang

    layout = meta.get("layout", "split").strip().lower() or "split"
    if layout not in ("split", "stacked"):
        raise BilingualError("front matter layout must be 'split' or 'stacked'")
    meta["layout"] = layout

    raw_blocks: list[Heading] = []
    current_lang: str | None = None
    buffer: list[str] = []
    buffer_line = 0
    fence_char: str | None = None
    fence_len = 0
    fence_open_line = 0

    def flush(lang: str | None, line: int) -> None:
        nonlocal buffer
        content = "\n".join(buffer).strip()
        buffer = []
        if lang is None:
            return
        if not content:
            raise BilingualError(f"empty <!-- {lang} --> block near line {line}")
        raw_blocks.append(
            Heading(
                level=-1,
                en=content if lang == "EN" else "",
                zh=content if lang == "ZH" else "",
                line=line,
                kind=lang,
            )
        )

    for offset, raw in enumerate(lines[start:], start=start + 1):
        if fence_char is not None:
            buffer.append(raw)
            if _is_fence_close(raw, fence_char, fence_len):
                fence_char = None
                fence_len = 0
            continue

        marker_match = MARKER_RE.match(raw)
        if marker_match:
            flush(current_lang, buffer_line or offset)
            current_lang = marker_match.group(1).upper()
            buffer_line = offset
            continue

        heading_match = HEADING_RE.match(raw)
        if heading_match:
            flush(current_lang, buffer_line or offset)
            current_lang = None
            level = len(heading_match.group(1))
            en, zh = split_heading(heading_match.group(2), source_lang=source_lang)
            raw_blocks.append(Heading(level=level, en=en, zh=zh, line=offset))
            continue

        if current_lang is None:
            if raw.strip():
                raise BilingualError(
                    f"content outside a language block at line {offset}: "
                    f"{raw.strip()[:80]!r}; wrap it in <!-- EN --> / <!-- ZH -->"
                )
            continue

        fence_match = FENCE_OPEN_RE.match(raw)
        if fence_match:
            fence_token = fence_match.group(1)
            info = fence_match.group(2)
            # Backtick info strings cannot contain backticks per CommonMark.
            if not (fence_token[0] == "`" and "`" in info):
                fence_char = fence_token[0]
                fence_len = len(fence_token)
                fence_open_line = offset
        buffer.append(raw)

    if fence_char is not None:
        raise BilingualError(
            f"unclosed fenced code block opened at line {fence_open_line}"
        )

    flush(current_lang, buffer_line)

    sections: list[Section] = []
    current: Section | None = None
    pending: dict[str, tuple[str, int]] = {}

    def finish_pending() -> None:
        if pending:
            langs = ", ".join(sorted(pending))
            first_line = min(line for _, line in pending.values())
            raise BilingualError(
                f"unpaired language block(s) {langs} before section end "
                f"(line {first_line})"
            )

    for block in raw_blocks:
        if block.kind == "heading":
            finish_pending()
            if block.level == 1:
                meta.setdefault("title_en", block.en)
                meta.setdefault("title_zh", block.zh)
                continue
            if block.level == 2:
                current = Section(heading=block)
                sections.append(current)
                continue
            if current is None:
                current = Section(heading=None)
                sections.append(current)
            current.elements.append(block)
            continue

        lang = block.kind
        text_part = block.en if lang == "EN" else block.zh
        if lang in pending:
            other = "ZH" if lang == "EN" else "EN"
            raise BilingualError(
                f"two consecutive <!-- {lang} --> blocks near line {block.line}; "
                f"expected <!-- {other} --> between them"
            )
        pending[lang] = (text_part, block.line)
        if "EN" in pending and "ZH" in pending:
            en_text, en_line = pending.pop("EN")
            zh_text, zh_line = pending.pop("ZH")
            if current is None:
                current = Section(heading=None)
                sections.append(current)
            current.elements.append(
                Pair(en=en_text, zh=zh_text, line=min(en_line, zh_line))
            )

    finish_pending()

    if not sections:
        raise BilingualError("no '## Section / 小节' headings found")
    if not any(section.pairs for section in sections):
        raise BilingualError("no <!-- EN --> / <!-- ZH --> pairs found")

    return Document(meta=meta, sections=sections, source_path=source_path)


def strip_code_segments(text: str) -> str:
    """Remove fenced code blocks and inline code spans for prose-only inspection."""
    out_lines: list[str] = []
    fence_char: str | None = None
    fence_len = 0
    for line in text.splitlines():
        if fence_char is not None:
            if _is_fence_close(line, fence_char, fence_len):
                fence_char = None
                fence_len = 0
            continue
        fence_match = FENCE_OPEN_RE.match(line)
        if fence_match:
            token = fence_match.group(1)
            info = fence_match.group(2)
            if not (token[0] == "`" and "`" in info):
                fence_char = token[0]
                fence_len = len(token)
                continue
        out_lines.append(line)
    joined = "\n".join(out_lines)
    return re.sub(r"(`+)([^`]|(?<!`)(?!\1)`)*?\1", " ", joined)


def extract_image_targets(text: str) -> list[str]:
    """Extract Markdown image link targets outside fenced and inline code."""
    cleaned = strip_code_segments(text)
    targets: list[str] = []
    for match in IMAGE_LINK_RE.finditer(cleaned):
        raw = (match.group(2) or match.group(3) or "").strip()
        if raw:
            targets.append(raw)
    return targets


def _rewrite_image_paths(text: str, image_map: dict[str, str]) -> str:
    """Rewrite Markdown image paths outside code blocks using image_map."""
    if not image_map:
        return text

    out_lines: list[str] = []
    fence_char: str | None = None
    fence_len = 0

    def repl_img(match: re.Match[str]) -> str:
        alt = match.group(1)
        angle_target = match.group(2)
        plain_target = match.group(3)
        raw = (angle_target or plain_target or "").strip()
        mapped = image_map.get(raw, raw)
        full = match.group(0)
        if angle_target is not None:
            return full.replace(f"<{angle_target}>", f"<{mapped}>", 1)
        if " " in mapped:
            return full.replace(f"({plain_target}", f"(<{mapped}>", 1)
        return full.replace(f"({plain_target}", f"({mapped}", 1)

    for line in text.splitlines(keepends=True):
        raw_line = line.rstrip("\r\n")
        if fence_char is not None:
            out_lines.append(line)
            if _is_fence_close(raw_line, fence_char, fence_len):
                fence_char = None
                fence_len = 0
            continue
        fence_match = FENCE_OPEN_RE.match(raw_line)
        if fence_match:
            token = fence_match.group(1)
            info = fence_match.group(2)
            if not (token[0] == "`" and "`" in info):
                fence_char = token[0]
                fence_len = len(token)
                out_lines.append(line)
                continue
        # Preserve inline code spans on this line.
        parts = re.split(r"(`+[^`]*?`+)", line)
        for idx in range(0, len(parts), 2):
            parts[idx] = IMAGE_LINK_RE.sub(repl_img, parts[idx])
        out_lines.append("".join(parts))

    return "".join(out_lines)


def _strip_images(text: str) -> str:
    return IMAGE_LINK_RE.sub("", text).strip()


def _esc(value: str) -> str:
    return html.escape(value, quote=True)


def _normalize_url_for_scheme_check(url: str) -> str:
    """Apply WHATWG URL basic-parser preprocessing: unescape, trim C0/space, strip TAB/CR/LF."""
    decoded = html.unescape(url)
    trimmed = re.sub(r"^[\x00-\x20]+|[\x00-\x20]+$", "", decoded)
    return trimmed.replace("\t", "").replace("\n", "").replace("\r", "")


def sanitize_url(url: str, *, mode: str = "link") -> str:
    """Validate and sanitize URLs per WHATWG scheme parsing rules.

    Modes:
      - ``http_only``: only valid ``http://`` or ``https://`` with non-empty host; else ``""``.
      - ``link``: ``http``, ``https``, ``mailto``, or relative/fragment paths; else ``"#"``.
      - ``image``: ``http``, ``https``, safe raster base64 ``data:image/...``, or relative paths; else ``""``.
    """
    fallback = "#" if mode == "link" else ""
    cleaned = _normalize_url_for_scheme_check(url)
    if not cleaned:
        return fallback
    if _CTRL_CHAR_RE.search(cleaned):
        return fallback

    scheme_match = _URL_SCHEME_RE.match(cleaned)
    if mode == "http_only":
        if not scheme_match:
            return ""
        scheme = scheme_match.group(1).lower()
        if scheme not in ("http", "https"):
            return ""
        parsed = urlsplit(cleaned)
        if parsed.scheme.lower() not in ("http", "https") or not parsed.netloc:
            return ""
        if any(ch.isspace() for ch in parsed.netloc):
            return ""
        return cleaned

    if scheme_match:
        scheme = scheme_match.group(1).lower()
        if mode == "link":
            if scheme in ("http", "https"):
                parsed = urlsplit(cleaned)
                return cleaned if parsed.netloc else "#"
            if scheme == "mailto":
                return cleaned
            return "#"
        if mode == "image":
            if scheme in ("http", "https"):
                parsed = urlsplit(cleaned)
                return cleaned if parsed.netloc else ""
            if scheme == "data":
                return cleaned if _SAFE_DATA_IMAGE_RE.match(cleaned) else ""
            return ""
        return fallback

    if cleaned.startswith("//") or cleaned.startswith("\\\\"):
        return fallback
    return cleaned


def _safe_href(url: str) -> str:
    return sanitize_url(url, mode="link")


def _apply_custom_macros(text: str, macros: dict[str, str] | None) -> str:
    """Apply user-supplied LaTeX macro expansions (never runs unless explicitly given)."""
    if not macros:
        return text
    for source, target in macros.items():
        if not source:
            continue
        text = re.sub(
            re.escape(source) + r"(?![A-Za-z])",
            lambda _m, replacement=target: replacement,
            text,
        )
    return text


def _normalize_prose_latex(text: str) -> str:
    """Convert common LaTeX prose markup outside code and math blocks only."""
    text = re.sub(
        r"\\(?:citep|citet|cite)\{([^{}]*)\}",
        lambda m: "[" + ", ".join(p.strip() for p in m.group(1).split(",") if p.strip()) + "]",
        text,
    )
    text = re.sub(r"\\(?:eqref|ref)\{([^{}]*)\}", r"[\1]", text)
    text = re.sub(r"\\textbf\{([^{}]*)\}", r"**\1**", text)
    text = re.sub(r"\\(?:emph|textit)\{([^{}]*)\}", r"*\1*", text)
    text = re.sub(r"\\texttt\{([^{}]*)\}", r"`\1`", text)
    return text


def _extract_fenced_blocks(text: str) -> tuple[str, list[tuple[str, str]]]:
    """Replace fenced code blocks with unique tokens before any other parsing."""
    lines = text.splitlines()
    out: list[str] = []
    fences: list[tuple[str, str]] = []
    i = 0
    while i < len(lines):
        match = FENCE_OPEN_RE.match(lines[i])
        if match:
            token = match.group(1)
            info = match.group(2).strip()
            if not (token[0] == "`" and "`" in info):
                fence_char = token[0]
                fence_len = len(token)
                code_lines: list[str] = []
                i += 1
                while i < len(lines) and not _is_fence_close(lines[i], fence_char, fence_len):
                    code_lines.append(lines[i])
                    i += 1
                idx = len(fences)
                lang = info.split()[0] if info else ""
                fences.append((lang, "\n".join(code_lines)))
                out.append(f"@@P2BFENCE{idx}END@@")
                i += 1
                continue
        out.append(lines[i])
        i += 1
    return "\n".join(out), fences


def _protect_inline_code_and_math(
    text: str, macros: dict[str, str] | None = None
) -> tuple[str, list[str], list[str]]:
    """Protect inline code and math spans in strict order so prose parsing cannot corrupt them."""
    inline_codes: list[str] = []
    math_store: list[str] = []

    def sub_inline_code(match: re.Match[str]) -> str:
        raw = match.group(2)
        if len(raw) >= 2 and raw.startswith(" ") and raw.endswith(" ") and raw.strip():
            raw = raw[1:-1]
        idx = len(inline_codes)
        inline_codes.append(raw)
        return f"@@P2BICODE{idx}END@@"

    # 1. Inline code spans (handles single and multi-backtick spans).
    text = re.sub(r"(`+)(.+?)\1", sub_inline_code, text)

    def sub_math(match: re.Match[str]) -> str:
        formula = _apply_custom_macros(match.group(0), macros)
        idx = len(math_store)
        math_store.append(formula)
        return f"@@P2BMATH{idx}END@@"

    # 2. Display math (multi-line safe) before inline math.
    for pattern in _MATH_DISPLAY_PATTERNS:
        text = pattern.sub(sub_math, text)
    for pattern in _MATH_INLINE_PATTERNS:
        text = pattern.sub(sub_math, text)

    # 3. Apply safe prose-level LaTeX normalization & optional custom macros
    #    ONLY on the remaining non-code, non-math text.
    text = _apply_custom_macros(text, macros)
    text = _normalize_prose_latex(text)

    # Re-protect any `...` produced by \texttt{...} normalization.
    text = re.sub(r"(`+)(.+?)\1", sub_inline_code, text)
    return text, inline_codes, math_store


def _restore_tokens(
    html_text: str,
    fences: list[tuple[str, str]],
    inline_codes: list[str],
    math_store: list[str],
) -> str:
    for idx, (lang, code) in enumerate(fences):
        cls = f' class="language-{_esc(lang)}"' if lang else ""
        block = f"<pre><code{cls}>{html.escape(code, quote=False)}</code></pre>"
        html_text = html_text.replace(f"<p>@@P2BFENCE{idx}END@@</p>", block)
        html_text = html_text.replace(f"@@P2BFENCE{idx}END@@", block)
    for idx, code in enumerate(inline_codes):
        html_text = html_text.replace(
            f"@@P2BICODE{idx}END@@", f"<code>{html.escape(code, quote=False)}</code>"
        )
    for idx, formula in enumerate(math_store):
        html_text = html_text.replace(
            f"@@P2BMATH{idx}END@@", html.escape(formula, quote=False)
        )
    return html_text


def _render_inline(
    text: str,
    image_map: dict[str, str] | None = None,
) -> str:
    """Render Markdown inline elements on already code/math-protected text."""
    image_map = image_map or {}
    inline_html_store: list[str] = []

    def stash(snippet: str) -> str:
        idx = len(inline_html_store)
        inline_html_store.append(snippet)
        return f"@@P2BHTML{idx}END@@"

    # Images first so links do not consume them.
    def repl_image(match: re.Match[str]) -> str:
        alt = match.group(1)
        raw_target = (match.group(2) or match.group(3) or "").strip()
        mapped = image_map.get(raw_target, raw_target)
        safe_src = sanitize_url(mapped, mode="image")
        return stash(f'<img src="{_esc(safe_src)}" alt="{_esc(alt)}">')

    text = IMAGE_LINK_RE.sub(repl_image, text)

    # Links: [label](url "title")
    link_re = re.compile(
        r"\[([^\]]+)\]\((?:<([^>\n]+)>|([^)\s]+))(?:\s+(?:\"([^\"]*)\"|'([^']*)'))?\)"
    )

    def repl_link(match: re.Match[str]) -> str:
        label = _render_inline(match.group(1), image_map)
        href = sanitize_url((match.group(2) or match.group(3) or "").strip(), mode="link")
        title = match.group(4) or match.group(5) or ""
        title_attr = f' title="{_esc(title)}"' if title else ""
        return stash(f'<a href="{_esc(href)}"{title_attr}>{label}</a>')

    text = link_re.sub(repl_link, text)

    # Escape raw HTML characters in remaining prose.
    escaped = html.escape(text, quote=False)

    # Emphasis, strong, strikethrough.
    escaped = re.sub(r"\*\*\*([^\n*]+?)\*\*\*", r"<strong><em>\1</em></strong>", escaped)
    escaped = re.sub(r"\*\*([^\n]+?)\*\*", r"<strong>\1</strong>", escaped)
    escaped = re.sub(r"(?<!\w)__([^\n]+?)__(?!\w)", r"<strong>\1</strong>", escaped)
    escaped = re.sub(r"(?<!\*)\*([^\n*]+?)\*(?!\*)", r"<em>\1</em>", escaped)
    escaped = re.sub(r"(?<!\w)_([^\n_]+?)_(?!\w)", r"<em>\1</em>", escaped)
    escaped = re.sub(r"~~([^\n~]+?)~~", r"<del>\1</del>", escaped)

    # Restore stashed inline HTML tags.
    for idx, snippet in enumerate(inline_html_store):
        escaped = escaped.replace(f"@@P2BHTML{idx}END@@", snippet)
    return escaped


def _split_table_row(line: str) -> list[str]:
    """Split a GFM pipe table row while honoring escaped pipes."""
    stripped = line.strip()
    if stripped.startswith("|"):
        stripped = stripped[1:]
    if stripped.endswith("|") and not stripped.endswith("\\|"):
        stripped = stripped[:-1]
    cells: list[str] = []
    current: list[str] = []
    i = 0
    while i < len(stripped):
        if stripped[i] == "\\" and i + 1 < len(stripped) and stripped[i + 1] == "|":
            current.append("|")
            i += 2
            continue
        if stripped[i] == "|":
            cells.append("".join(current).strip())
            current = []
            i += 1
            continue
        current.append(stripped[i])
        i += 1
    cells.append("".join(current).strip())
    return cells


def _parse_table_alignments(sep_line: str) -> list[str] | None:
    if "|" not in sep_line:
        return None
    cells = _split_table_row(sep_line)
    if not cells:
        return None
    aligns: list[str] = []
    for cell in cells:
        cleaned = cell.replace(" ", "")
        if not TABLE_SEP_CELL_RE.match(cleaned):
            return None
        if cleaned.startswith(":") and cleaned.endswith(":"):
            aligns.append("center")
        elif cleaned.endswith(":"):
            aligns.append("right")
        elif cleaned.startswith(":"):
            aligns.append("left")
        else:
            aligns.append("")
    return aligns


def _is_list_start(line: str) -> bool:
    return bool(UL_ITEM_RE.match(line) or OL_ITEM_RE.match(line))


def _render_blocks(
    text: str,
    image_map: dict[str, str] | None = None,
    wrap_tables: bool = True,
) -> str:
    """Pure-stdlib block-level Markdown renderer."""
    lines = text.splitlines()
    out: list[str] = []
    i = 0
    n = len(lines)

    while i < n:
        line = lines[i]
        stripped = line.strip()
        if not stripped:
            i += 1
            continue

        # Standalone fenced code token.
        if re.fullmatch(r"@@P2BFENCE\d+END@@", stripped):
            out.append(stripped)
            i += 1
            continue

        # ATX Heading inside block.
        h_match = HEADING_RE.match(stripped)
        if h_match:
            lvl = len(h_match.group(1))
            out.append(f"<h{lvl}>{_render_inline(h_match.group(2), image_map)}</h{lvl}>")
            i += 1
            continue

        # Horizontal rule.
        if HR_RE.match(line):
            out.append("<hr>")
            i += 1
            continue

        # Blockquote.
        if re.match(r"^ {0,3}>", line):
            bq_lines: list[str] = []
            while i < n and (re.match(r"^ {0,3}>", lines[i]) or (lines[i].strip() and bq_lines and not _is_list_start(lines[i]))):
                if re.match(r"^ {0,3}>", lines[i]):
                    bq_lines.append(re.sub(r"^ {0,3}>\s?", "", lines[i], count=1))
                else:
                    bq_lines.append(lines[i])
                i += 1
            inner = _render_blocks("\n".join(bq_lines), image_map, wrap_tables)
            out.append(f"<blockquote>{inner}</blockquote>")
            continue

        # GFM Pipe Table (header + separator + 0+ body rows).
        if i + 1 < n and "|" in line:
            aligns = _parse_table_alignments(lines[i + 1])
            if aligns is not None:
                headers = _split_table_row(line)
                if len(headers) == len(aligns):
                    i += 2
                    body_rows: list[list[str]] = []
                    while i < n and lines[i].strip() and "|" in lines[i]:
                        if re.fullmatch(r"@@P2BFENCE\d+END@@", lines[i].strip()):
                            break
                        row = _split_table_row(lines[i])
                        while len(row) < len(aligns):
                            row.append("")
                        body_rows.append(row[: len(aligns)])
                        i += 1

                    thead_cells = []
                    for cell, align in zip(headers, aligns):
                        attr = f' style="text-align:{align}"' if align else ""
                        thead_cells.append(f"<th{attr}>{_render_inline(cell, image_map)}</th>")
                    tbody_rows = []
                    for row in body_rows:
                        tds = []
                        for cell, align in zip(row, aligns):
                            attr = f' style="text-align:{align}"' if align else ""
                            tds.append(f"<td{attr}>{_render_inline(cell, image_map)}</td>")
                        tbody_rows.append(f"<tr>{''.join(tds)}</tr>")
                    table_html = (
                        f"<table><thead><tr>{''.join(thead_cells)}</tr></thead>"
                        f"<tbody>{''.join(tbody_rows)}</tbody></table>"
                    )
                    if wrap_tables:
                        table_html = f'<div class="table-wrap">{table_html}</div>'
                    out.append(table_html)
                    continue

        # Lists (ordered / unordered, supporting nested sub-lists).
        ul_m = UL_ITEM_RE.match(line)
        ol_m = OL_ITEM_RE.match(line)
        if ul_m or ol_m:
            is_ordered = ol_m is not None
            base_indent = len((ol_m or ul_m).group(1))  # type: ignore[union-attr]
            tag = "ol" if is_ordered else "ul"
            items: list[list[str]] = []
            while i < n:
                cur = lines[i]
                if not cur.strip():
                    # Look ahead to see if list continues.
                    if i + 1 < n:
                        nxt = lines[i + 1]
                        nxt_m = OL_ITEM_RE.match(nxt) if is_ordered else UL_ITEM_RE.match(nxt)
                        if nxt_m and len(nxt_m.group(1)) == base_indent:
                            i += 1
                            continue
                        if nxt.startswith(" " * (base_indent + 2)):
                            if items:
                                items[-1].append("")
                            i += 1
                            continue
                    break
                cur_m = OL_ITEM_RE.match(cur) if is_ordered else UL_ITEM_RE.match(cur)
                if cur_m and len(cur_m.group(1)) == base_indent:
                    items.append([cur_m.group(3)])
                    i += 1
                    continue
                # Indented continuation or nested list.
                if len(cur) - len(cur.lstrip(" ")) > base_indent:
                    if items:
                        dedent = min(len(cur) - len(cur.lstrip(" ")), base_indent + 2)
                        items[-1].append(cur[dedent:])
                        i += 1
                        continue
                break

            li_parts: list[str] = []
            for item_lines in items:
                if len(item_lines) == 1 and not _is_list_start(item_lines[0]):
                    li_parts.append(f"<li>{_render_inline(item_lines[0], image_map)}</li>")
                else:
                    # Render nested blocks cleanly.
                    first = item_lines[0]
                    rest = "\n".join(item_lines[1:]).strip()
                    if rest and (
                        _is_list_start(rest.splitlines()[0])
                        or "\n\n" in "\n".join(item_lines)
                    ):
                        rendered = (
                            f"<p>{_render_inline(first, image_map)}</p>"
                            + _render_blocks(rest, image_map, wrap_tables)
                        )
                    else:
                        rendered = _render_inline(
                            " ".join(part.strip() for part in item_lines if part.strip()),
                            image_map,
                        )
                    li_parts.append(f"<li>{rendered}</li>")
            out.append(f"<{tag}>{''.join(li_parts)}</{tag}>")
            continue

        # Paragraph.
        para_lines: list[str] = [stripped]
        i += 1
        while i < n:
            nxt = lines[i]
            nxt_s = nxt.strip()
            if not nxt_s:
                break
            if (
                re.fullmatch(r"@@P2BFENCE\d+END@@", nxt_s)
                or HEADING_RE.match(nxt_s)
                or HR_RE.match(nxt)
                or re.match(r"^ {0,3}>", nxt)
                or _is_list_start(nxt)
            ):
                break
            if i + 1 < n and "|" in nxt and _parse_table_alignments(lines[i + 1]) is not None:
                break
            para_lines.append(nxt_s)
            i += 1
        out.append(f"<p>{_render_inline(' '.join(para_lines), image_map)}</p>")

    return "\n".join(out)


def md_to_html(
    text: str,
    image_map: dict[str, str] | None = None,
    wrap_tables: bool = True,
    macros: dict[str, str] | None = None,
) -> str:
    """Convert Markdown to HTML using only Python standard library with strict code/math protection."""
    rewritten = _rewrite_image_paths(text, image_map or {})
    no_fences, fences = _extract_fenced_blocks(rewritten)
    protected, inline_codes, math_store = _protect_inline_code_and_math(no_fences, macros=macros)
    html_text = _render_blocks(protected, image_map=image_map, wrap_tables=wrap_tables)
    return _restore_tokens(html_text, fences, inline_codes, math_store).strip()


def _figure_pair_html(
    en: str,
    zh: str,
    image_map: dict[str, str] | None,
    source_lang: str = "en",
    macros: dict[str, str] | None = None,
) -> str | None:
    """Merge a pair referencing the same single figure into one full-width figure + paired captions."""
    image_map = image_map or {}
    en_images = [image_map.get(raw, raw) for raw in extract_image_targets(en)]
    zh_images = [image_map.get(raw, raw) for raw in extract_image_targets(zh)]
    if not en_images or en_images != zh_images or len(en_images) != 1:
        return None
    primary_text = zh if source_lang == "zh" else en
    alt_match = IMAGE_LINK_RE.search(strip_code_segments(primary_text))
    alt = alt_match.group(1) if alt_match else ""
    caption_en = md_to_html(_strip_images(en), image_map, macros=macros)
    caption_zh = md_to_html(_strip_images(zh), image_map, macros=macros)
    captions = ""
    if caption_en or caption_zh:
        en_div = f'<div class="figure-caption en" lang="en">{caption_en}</div>'
        zh_div = f'<div class="figure-caption zh" lang="zh-CN">{caption_zh}</div>'
        ordered = f"{zh_div}{en_div}" if source_lang == "zh" else f"{en_div}{zh_div}"
        captions = f'<div class="figure-caption-pair">{ordered}</div>'
    return (
        '<figure class="bilingual-figure">'
        f'<img src="{_esc(sanitize_url(en_images[0], mode="image"))}" alt="{_esc(alt)}">'
        f"{captions}"
        "</figure>"
    )


def _assert_no_symlink_under(output_root: Path, rel_path: Path) -> Path:
    """Refuse to traverse, delete, or overwrite any symlink component under output_root."""
    root = output_root.resolve()
    if rel_path.is_absolute() or ".." in rel_path.parts:
        raise BilingualError(f"unsafe relative output path: {rel_path}")
    cur = root
    for part in rel_path.parts:
        if part in ("", "."):
            continue
        cur = cur / part
        if cur.is_symlink():
            raise BilingualError(
                f"refusing to traverse or modify symlink inside output directory: {cur}"
            )
    if not cur.resolve(strict=False).is_relative_to(root):
        raise BilingualError(f"output path escapes output directory: {cur}")
    return cur


def _remove_verified_output_dir(output_root: Path, rel_path: Path) -> None:
    """Safely remove an existing non-symlink target inside output_root."""
    target = _assert_no_symlink_under(output_root, rel_path)
    if not target.exists():
        return
    if target.is_symlink():
        raise BilingualError(
            f"refusing to remove symlink inside output directory: {target}"
        )
    if target.is_dir():
        shutil.rmtree(target)
    else:
        target.unlink()


def _safe_extract_katex_archive(archive_path: Path, output_dir: Path) -> bool:
    """Safely extract bundled KaTeX tar.gz archive into <output_dir>/assets/katex."""
    if not archive_path.is_file():
        return False
    out_root = output_dir.resolve()
    assets_dir = _assert_no_symlink_under(out_root, Path("assets"))
    _assert_no_symlink_under(out_root, Path("assets") / "katex")
    assets_dir.mkdir(parents=True, exist_ok=True)
    assets_dir = _assert_no_symlink_under(out_root, Path("assets"))
    _assert_no_symlink_under(out_root, Path("assets") / "katex")
    staging = Path(tempfile.mkdtemp(prefix=".katex-staging-", dir=assets_dir)).resolve()

    try:
        with tarfile.open(archive_path, "r:gz") as tf:
            for member in tf.getmembers():
                if member.issym() or member.islnk() or member.isdev() or member.isfifo():
                    raise BilingualError(
                        f"unsafe non-regular entry in KaTeX archive: {member.name!r}"
                    )
                posix = PurePosixPath(member.name)
                if posix.is_absolute() or ".." in posix.parts:
                    raise BilingualError(
                        f"unsafe path traversal in KaTeX archive: {member.name!r}"
                    )
                parts = [p for p in posix.parts if p not in ("", ".")]
                if parts and parts[0] == "katex":
                    parts = parts[1:]
                if not parts:
                    continue
                dest = (staging / Path(*parts)).resolve()
                if not dest.is_relative_to(staging):
                    raise BilingualError(
                        f"KaTeX archive member escapes target directory: {member.name!r}"
                    )
                if member.isdir():
                    dest.mkdir(parents=True, exist_ok=True)
                    continue
                if not member.isfile():
                    continue
                dest.parent.mkdir(parents=True, exist_ok=True)
                extracted = tf.extractfile(member)
                if extracted is None:
                    continue
                with extracted, dest.open("wb") as out_fh:
                    shutil.copyfileobj(extracted, out_fh)
                os.chmod(dest, 0o644)

        if not (staging / "katex.min.css").is_file() or not (staging / "katex.min.js").is_file():
            raise BilingualError(
                f"KaTeX archive missing katex.min.css or katex.min.js: {archive_path}"
            )
        _remove_verified_output_dir(out_root, Path("assets") / "katex")
        target = _assert_no_symlink_under(out_root, Path("assets") / "katex")
        os.replace(staging, target)
        return True
    except Exception:
        if staging.exists():
            shutil.rmtree(staging, ignore_errors=True)
        raise


def _install_katex_assets(
    output_dir: Path,
    katex_archive: Path | None = None,
    katex_dir: Path | None = None,
) -> bool:
    """Install local KaTeX assets from an unpacked directory or bundled archive."""
    if katex_dir is not None:
        src_root = katex_dir.resolve()
        if not (src_root / "katex.min.css").is_file() or not (src_root / "katex.min.js").is_file():
            return False
        for entry in src_root.rglob("*"):
            if entry.is_symlink():
                raise BilingualError(f"refusing symlink inside --katex-dir: {entry}")
        out_root = output_dir.resolve()
        assets_dir = _assert_no_symlink_under(out_root, Path("assets"))
        _assert_no_symlink_under(out_root, Path("assets") / "katex")
        assets_dir.mkdir(parents=True, exist_ok=True)
        staging = Path(tempfile.mkdtemp(prefix=".katex-staging-", dir=assets_dir)).resolve()
        try:
            shutil.copytree(src_root, staging, dirs_exist_ok=True, symlinks=False)
            _remove_verified_output_dir(out_root, Path("assets") / "katex")
            target = _assert_no_symlink_under(out_root, Path("assets") / "katex")
            os.replace(staging, target)
            return True
        except Exception:
            if staging.exists():
                shutil.rmtree(staging, ignore_errors=True)
            raise
    if katex_archive is not None:
        return _safe_extract_katex_archive(katex_archive, output_dir)
    return False


def _read_katex_files_from_archive(archive_path: Path) -> dict[str, bytes] | None:
    """Safely read bundled KaTeX tar.gz archive entries into memory without writing to disk."""
    if not archive_path.is_file():
        return None
    files: dict[str, bytes] = {}
    with tarfile.open(archive_path, "r:gz") as tf:
        for member in tf.getmembers():
            if member.issym() or member.islnk() or member.isdev() or member.isfifo():
                raise BilingualError(
                    f"unsafe non-regular entry in KaTeX archive: {member.name!r}"
                )
            posix = PurePosixPath(member.name)
            if posix.is_absolute() or ".." in posix.parts:
                raise BilingualError(
                    f"unsafe path traversal in KaTeX archive: {member.name!r}"
                )
            parts = [p for p in posix.parts if p not in ("", ".")]
            if parts and parts[0] == "katex":
                parts = parts[1:]
            if not parts or not member.isfile():
                continue
            extracted = tf.extractfile(member)
            if extracted is None:
                continue
            with extracted:
                files["/".join(parts)] = extracted.read()
    if "katex.min.css" not in files or "katex.min.js" not in files:
        raise BilingualError(
            f"KaTeX archive missing katex.min.css or katex.min.js: {archive_path}"
        )
    return files


def _read_katex_files_from_dir(katex_dir: Path) -> dict[str, bytes] | None:
    """Safely read an unpacked local KaTeX directory into memory (rejecting symlinks)."""
    src_root = katex_dir.resolve()
    if not (src_root / "katex.min.css").is_file() or not (src_root / "katex.min.js").is_file():
        return None
    files: dict[str, bytes] = {}
    for entry in src_root.rglob("*"):
        if entry.is_symlink():
            raise BilingualError(f"refusing symlink inside --katex-dir: {entry}")
        if entry.is_file():
            files[entry.relative_to(src_root).as_posix()] = entry.read_bytes()
    return files


def _escape_inline_tag(content: str, tag: str) -> str:
    """Prevent premature closing of an inline <style> or <script> element."""
    return re.sub(rf"</({re.escape(tag)})", r"<\/\1", content, flags=re.IGNORECASE)


def _inline_katex_css_fonts(css_text: str, katex_files: dict[str, bytes]) -> str:
    """Replace @font-face font URLs in KaTeX CSS with base64 data URIs.

    Prefers woff2 when present for a given @font-face to keep single-file HTML compact,
    and drops unavailable relative fallback font entries so zero external URLs remain.
    """

    def repl_font_face(face_match: re.Match[str]) -> str:
        body = face_match.group(1)

        def repl_src(src_match: re.Match[str]) -> str:
            prefix, raw_value = src_match.group(1), src_match.group(2)
            entries = [part.strip() for part in raw_value.split(",") if part.strip()]
            inlined_by_ext: list[tuple[str, str]] = []
            passthrough: list[str] = []

            for entry in entries:
                url_match = _CSS_URL_RE.search(entry)
                if not url_match:
                    passthrough.append(entry)
                    continue
                raw_url = url_match.group(1).strip()
                if raw_url.lower().startswith("data:"):
                    passthrough.append(entry)
                    continue
                clean_path = raw_url.split("#", 1)[0].split("?", 1)[0]
                posix = PurePosixPath(clean_path)
                if posix.is_absolute() or ".." in posix.parts:
                    continue
                norm = "/".join(p for p in posix.parts if p not in ("", "."))
                ext = posix.suffix.lower()
                mime = _INLINE_FONT_MIMES.get(ext)
                font_bytes = katex_files.get(norm)
                if mime and font_bytes is not None:
                    b64 = base64.b64encode(font_bytes).decode("ascii")
                    data_url = f"url(data:{mime};base64,{b64})"
                    updated = (
                        entry[: url_match.start()] + data_url + entry[url_match.end() :]
                    )
                    inlined_by_ext.append((ext, updated))

            woff2_entries = [item for ext, item in inlined_by_ext if ext == ".woff2"]
            chosen_inlined = (
                woff2_entries if woff2_entries else [item for _, item in inlined_by_ext]
            )
            final_entries = passthrough + chosen_inlined
            if not final_entries:
                return src_match.group(0)
            return prefix + ",".join(final_entries)

        updated_body = _CSS_SRC_PROP_RE.sub(repl_src, body)
        return "@font-face{" + updated_body + "}"

    return _FONT_FACE_RE.sub(repl_font_face, css_text)


def _load_katex_inline_bundle(
    katex_archive: Path | None = None,
    katex_dir: Path | None = None,
) -> tuple[str, str, str] | None:
    """Load KaTeX CSS (with inlined fonts), katex.min.js, and auto-render.min.js for --single-file."""
    files: dict[str, bytes] | None = None
    if katex_dir is not None:
        files = _read_katex_files_from_dir(katex_dir)
    elif katex_archive is not None:
        files = _read_katex_files_from_archive(katex_archive)
    if not files:
        return None
    css_raw = files["katex.min.css"].decode("utf-8")
    inlined_css = _escape_inline_tag(_inline_katex_css_fonts(css_raw, files), "style")
    katex_js = _escape_inline_tag(files["katex.min.js"].decode("utf-8"), "script")
    ar_bytes = files.get("auto-render.min.js") or files.get("contrib/auto-render.min.js")
    auto_render_js = (
        _escape_inline_tag(ar_bytes.decode("utf-8"), "script") if ar_bytes else ""
    )
    return inlined_css, katex_js, auto_render_js


def _section_id(index: int) -> str:
    return f"section-{index}"


def render_html(
    document: Document,
    output_dir: Path,
    html_name: str,
    layout: str | None = None,
    source_lang: str | None = None,
    katex_archive: Path | None = DEFAULT_KATEX_ARCHIVE,
    katex_dir: Path | None = None,
    image_map: dict[str, str] | None = None,
    macros: dict[str, str] | None = None,
    single_file: bool = False,
) -> Path:
    meta = document.meta
    layout = layout or meta.get("layout", "split")
    src_lang = source_lang or meta.get("source_lang", "en")
    zh_first = src_lang == "zh"

    title_zh = meta.get("title_zh") or meta.get("title_en") or "Bilingual paper"
    title_en = meta.get("title_en") or title_zh
    css = DEFAULT_CSS.read_text(encoding="utf-8")
    katex_inline_bundle: tuple[str, str, str] | None = None
    katex_available = False
    if single_file:
        katex_inline_bundle = _load_katex_inline_bundle(
            katex_archive=katex_archive, katex_dir=katex_dir
        )
        katex_available = katex_inline_bundle is not None
    else:
        katex_available = _install_katex_assets(
            output_dir, katex_archive=katex_archive, katex_dir=katex_dir
        )

    toc_items: list[str] = []
    body_parts: list[str] = []
    for index, section in enumerate(document.sections, 1):
        sid = _section_id(index)
        if section.heading:
            h_en = _esc(section.heading.en)
            h_zh = _esc(section.heading.zh)
            if zh_first:
                toc_items.append(
                    f'<li><a href="#{sid}"><span class="toc-primary">{h_zh}</span>'
                    f'<span class="toc-secondary">{h_en}</span></a></li>'
                )
                heading_html = (
                    f'<header class="section-head">'
                    f'<span class="section-number">{index:02d}</span>'
                    f'<h2 class="section-zh" lang="zh-CN">{h_zh}</h2>'
                    f'<h2 class="section-en section-secondary" lang="en">{h_en}</h2>'
                    f"</header>"
                )
            else:
                toc_items.append(
                    f'<li><a href="#{sid}"><span class="toc-primary">{h_en}</span>'
                    f'<span class="toc-secondary">{h_zh}</span></a></li>'
                )
                heading_html = (
                    f'<header class="section-head">'
                    f'<span class="section-number">{index:02d}</span>'
                    f'<h2 class="section-en" lang="en">{h_en}</h2>'
                    f'<h2 class="section-zh section-secondary" lang="zh-CN">{h_zh}</h2>'
                    f"</header>"
                )
        else:
            toc_items.append(
                f'<li><a href="#{sid}"><span class="toc-primary">Body</span>'
                f'<span class="toc-secondary">正文</span></a></li>'
            )
            heading_html = ""

        element_parts: list[str] = []
        for element in section.elements:
            if isinstance(element, Heading):
                if zh_first:
                    element_parts.append(
                        f'<h3 class="subhead"><span class="sub-zh" lang="zh-CN">{_esc(element.zh)}</span>'
                        f'<span class="sub-en sub-secondary" lang="en">{_esc(element.en)}</span></h3>'
                    )
                else:
                    element_parts.append(
                        f'<h3 class="subhead"><span class="sub-en" lang="en">{_esc(element.en)}</span>'
                        f'<span class="sub-zh sub-secondary" lang="zh-CN">{_esc(element.zh)}</span></h3>'
                    )
                continue

            figure = _figure_pair_html(
                element.en, element.zh, image_map, source_lang=src_lang, macros=macros
            )
            if figure is not None:
                element_parts.append(figure)
                continue

            en_html = md_to_html(element.en, image_map, macros=macros)
            zh_html = md_to_html(element.zh, image_map, macros=macros)
            en_col = f'<div class="lang en" lang="en"><span class="lang-label">EN</span>{en_html}</div>'
            zh_col = f'<div class="lang zh" lang="zh-CN"><span class="lang-label">中文</span>{zh_html}</div>'
            cols = f"{zh_col}{en_col}" if zh_first else f"{en_col}{zh_col}"
            pair_classes = ["pair"]
            if "<table" in en_html or "<table" in zh_html:
                pair_classes.append("pair-has-table")
            if max(len(element.en), len(element.zh)) >= 1800:
                pair_classes.append("pair-long")
            element_parts.append(f'<div class="{" ".join(pair_classes)}">{cols}</div>')

        body_parts.append(
            f'<section id="{sid}" class="bilingual-section">{heading_html}{"".join(element_parts)}</section>'
        )

    authors = meta.get("authors", "")
    venue = " · ".join(part for part in (meta.get("venue", ""), meta.get("year", "")) if part)
    raw_source_url = meta.get("source_url") or meta.get("paper_url") or ""
    safe_source_url = sanitize_url(raw_source_url, mode="http_only") if raw_source_url else ""
    source_html = (
        f'<a href="{_esc(safe_source_url)}">Original paper / 原文</a>'
        if safe_source_url
        else ""
    )

    if zh_first:
        cover_titles = (
            f'<h1 class="title-primary title-zh" lang="zh-CN">{_esc(title_zh)}</h1>\n'
            f'  <h2 class="title-secondary title-en" lang="en">{_esc(title_en)}</h2>'
        )
        kicker_text = "Bilingual reading edition · 中英双语对照"
        footer_left = "Chinese source + English translation · 中英对照"
    else:
        cover_titles = (
            f'<h1 class="title-primary title-en" lang="en">{_esc(title_en)}</h1>\n'
            f'  <h2 class="title-secondary title-zh" lang="zh-CN">{_esc(title_zh)}</h2>'
        )
        kicker_text = "Bilingual reading edition · 英中双语对照"
        footer_left = "English source + Chinese translation · 英中对照"

    katex_head = ""
    katex_script = ""
    katex_render_init = """<script>
document.addEventListener('DOMContentLoaded', function () {
  if (window.renderMathInElement) {
    renderMathInElement(document.body, {
      delimiters: [
        {left: '$$', right: '$$', display: true},
        {left: '$', right: '$', display: false},
        {left: '\\\\(', right: '\\\\)', display: false},
        {left: '\\\\[', right: '\\\\]', display: true}
      ],
      throwOnError: false
    });
  }
});
</script>"""
    if katex_inline_bundle is not None:
        inlined_css, katex_js, auto_render_js = katex_inline_bundle
        katex_head = f'<style data-katex="inline">{inlined_css}</style>'
        ar_tag = (
            f'\n<script data-katex="auto-render">{auto_render_js}</script>'
            if auto_render_js
            else ""
        )
        katex_script = (
            f'\n<script data-katex="katex">{katex_js}</script>{ar_tag}\n{katex_render_init}'
        )
    elif katex_available:
        katex_head = '<link rel="stylesheet" href="assets/katex/katex.min.css">'
        katex_script = (
            '\n<script src="assets/katex/katex.min.js"></script>'
            '\n<script src="assets/katex/auto-render.min.js"></script>\n'
            + katex_render_init
        )

    html_text = f"""<!doctype html>
<html lang="{'zh-CN' if zh_first else 'en'}">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{_esc(title_zh)} · Bilingual</title>
{katex_head}
<style>{css}</style>
</head>
<body class="layout-{_esc(layout)} source-{_esc(src_lang)}">
<header class="cover">
  <p class="kicker">{kicker_text}</p>
  {cover_titles}
  {f'<p class="authors">{_esc(authors)}</p>' if authors else ''}
  {f'<p class="meta">{_esc(venue)}</p>' if venue else ''}
  {f'<p class="source">{source_html}</p>' if source_html else ''}
</header>
<nav class="toc" aria-label="Contents / 目录">
  <p class="toc-title">Contents / 目录</p>
  <ol>{''.join(toc_items)}</ol>
</nav>
<main>
{''.join(body_parts)}
</main>
<footer class="page-footer">
  <span>{footer_left}</span>
  <span>{_esc(venue)}</span>
</footer>
{katex_script}
</body>
</html>
"""
    output_dir.mkdir(parents=True, exist_ok=True)
    out_root = output_dir.resolve()
    target = _assert_no_symlink_under(out_root, Path(html_name))
    fd, tmp_name = tempfile.mkstemp(prefix=".bilingual-", suffix=".tmp.html", dir=out_root)
    os.close(fd)
    temporary = Path(tmp_name)
    try:
        temporary.write_text(html_text, encoding="utf-8")
        os.chmod(temporary, 0o644)
        os.replace(temporary, target)
    except Exception:
        temporary.unlink(missing_ok=True)
        raise
    return target


def find_chrome(explicit: str | None = None) -> str:
    """Locate a Chrome, Chromium, Edge, or Brave executable across platforms."""
    candidates: list[str] = []
    if explicit:
        candidates.append(explicit)
    if os.environ.get("CHROME"):
        candidates.append(os.environ["CHROME"])
    candidates.extend(
        [
            "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
            "/Applications/Chromium.app/Contents/MacOS/Chromium",
            "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
            "/Applications/Brave Browser.app/Contents/MacOS/Brave Browser",
            "/usr/bin/google-chrome",
            "/usr/bin/google-chrome-stable",
            "/usr/bin/chromium",
            "/usr/bin/chromium-browser",
            r"C:\Program Files\Google\Chrome\Application\chrome.exe",
            r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
            r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        ]
    )
    for candidate in candidates:
        if candidate and Path(candidate).is_file():
            return candidate
    for command in (
        "google-chrome",
        "google-chrome-stable",
        "chromium",
        "chromium-browser",
        "microsoft-edge",
        "msedge",
    ):
        resolved = shutil.which(command)
        if resolved:
            return resolved
    raise BilingualError(
        "Chrome/Chromium not found; PDF was not generated. "
        "Set CHROME, pass --chrome PATH, or build with --formats md,html."
    )


def build_pdf(
    html_path: Path,
    pdf_path: Path,
    chrome: str | None = None,
    chrome_no_sandbox: bool = False,
) -> Path:
    chrome_bin = find_chrome(chrome)
    out_root = pdf_path.parent.resolve()
    out_root.mkdir(parents=True, exist_ok=True)
    verified_pdf = _assert_no_symlink_under(out_root, Path(pdf_path.name))
    with tempfile.TemporaryDirectory(prefix="bilingual-chrome-") as tmp_dir:
        profile = Path(tmp_dir)
        rendered = profile / "output.pdf"
        command = [
            chrome_bin,
            "--headless=new",
            "--disable-gpu",
            f"--user-data-dir={profile}",
            "--no-pdf-header-footer",
            "--virtual-time-budget=8000",
            f"--print-to-pdf={rendered}",
            html_path.resolve().as_uri(),
        ]
        if chrome_no_sandbox:
            command.insert(3, "--no-sandbox")
        result = subprocess.run(command, capture_output=True, text=True)
        if result.returncode != 0 and not rendered.is_file():
            raise BilingualError(
                "Chrome PDF export failed (PDF not generated):\n"
                + (result.stderr or result.stdout or "")[-1500:]
            )
        if not rendered.is_file() or rendered.stat().st_size < 1000:
            raise BilingualError(
                "Chrome did not produce a nonempty PDF:\n"
                + (result.stderr or result.stdout or "")[-1500:]
            )
        # Stage on the destination filesystem before atomic os.replace (avoids EXDEV).
        fd, staged_name = tempfile.mkstemp(
            prefix=".bilingual-", suffix=".tmp.pdf", dir=out_root
        )
        os.close(fd)
        staged = Path(staged_name)
        try:
            shutil.copy2(rendered, staged)
            os.chmod(staged, 0o644)
            os.replace(staged, verified_pdf)
        except Exception:
            staged.unlink(missing_ok=True)
            raise
    return verified_pdf


def resolve_input_source(input_path: Path, md_override: str | None = None) -> Path:
    """Resolve either an explicit Markdown file or a directory containing bilingual.md."""
    if md_override:
        md = Path(md_override).resolve()
        if not md.is_file():
            raise BilingualError(f"bilingual source not found: {md}")
        return md

    target = input_path.resolve()
    if target.is_file():
        return target
    if target.is_dir():
        for candidate in (target / "bilingual.md", target / "bilingual" / "bilingual.md"):
            if candidate.is_file():
                return candidate
        raise BilingualError(
            f"no bilingual.md found under directory: {target}; "
            "pass the Markdown file path directly or use --md"
        )
    raise BilingualError(f"input path not found: {target}")


def resolve_paths(
    input_path: Path,
    md_path: str | None = None,
    out_dir: str | None = None,
) -> tuple[Path, Path]:
    md = resolve_input_source(input_path, md_path)
    output = Path(out_dir).resolve() if out_dir else md.parent
    output.mkdir(parents=True, exist_ok=True)
    return md, output


def classify_and_resolve_image(
    raw: str,
    base_dir: Path,
    shared_assets_dirs: Iterable[Path] = (),
) -> tuple[str, Path | None]:
    """Classify and resolve a Markdown image target with strict root-boundary checks.

    Shared by both ``build_bilingual.py`` and ``check_bilingual.py``.
    """
    normalized = _normalize_url_for_scheme_check(raw)
    if not normalized or _CTRL_CHAR_RE.search(normalized):
        raise UnsafeImageSchemeError(f"invalid or control-character image target: {raw!r}")
    if normalized.startswith("#"):
        return "remote", None

    decoded = unquote(raw)
    if (
        _WINDOWS_DRIVE_RE.match(raw)
        or _WINDOWS_DRIVE_RE.match(decoded)
        or raw.startswith("//")
        or decoded.startswith("//")
        or raw.startswith("\\\\")
        or decoded.startswith("\\\\")
    ):
        raise ImagePathEscapeError(f"absolute or UNC image path is not allowed: {raw}")

    scheme_match = _URL_SCHEME_RE.match(normalized)
    if scheme_match:
        scheme = scheme_match.group(1).lower()
        if scheme in ("http", "https"):
            parsed = urlsplit(normalized)
            if not parsed.netloc:
                raise UnsafeImageSchemeError(f"malformed HTTP(S) image URL: {raw}")
            return "remote", None
        if scheme == "data":
            if _SAFE_DATA_IMAGE_RE.match(normalized):
                return "remote", None
            raise UnsafeImageSchemeError(f"unsafe data: image URI: {raw}")
        raise UnsafeImageSchemeError(f"disallowed image URL scheme '{scheme}:': {raw}")

    if Path(raw).is_absolute() or Path(decoded).is_absolute():
        raise ImagePathEscapeError(f"absolute local image path is not allowed: {raw}")

    base_root = base_dir.resolve()
    shared_roots = [Path(d).resolve() for d in shared_assets_dirs]
    allowed_roots = [base_root, *shared_roots]

    cand_decoded = base_root / decoded
    cand_raw = base_root / raw
    if cand_decoded.exists() or cand_decoded.is_symlink():
        candidate = cand_decoded
    elif decoded != raw and (cand_raw.exists() or cand_raw.is_symlink()):
        candidate = cand_raw
    else:
        candidate = cand_decoded

    try:
        resolved = candidate.resolve(strict=False)
    except OSError as exc:
        raise ImagePathEscapeError(f"unresolvable image path {raw}: {exc}") from exc

    if not any(resolved.is_relative_to(root) for root in allowed_roots):
        raise ImagePathEscapeError(
            f"image path escapes allowed source/shared directory: {raw}"
        )

    if not resolved.is_file():
        return "missing", resolved
    if any(resolved.is_relative_to(root) for root in shared_roots):
        return "shared", resolved
    return "local", resolved


def _copy_referenced_assets(
    md_text: str,
    md_dir: Path,
    output_dir: Path,
    shared_assets_dirs: Iterable[Path] = (),
) -> tuple[list[str], dict[str, str]]:
    """Copy local images into <output_dir>/assets/ unless inside an explicit shared dir."""
    missing: list[str] = []
    image_map: dict[str, str] = {}
    out_root = output_dir.resolve()
    used: dict[str, Path] = {}

    for raw in extract_image_targets(md_text):
        kind, resolved = classify_and_resolve_image(
            raw, md_dir, shared_assets_dirs=shared_assets_dirs
        )
        if kind == "remote":
            continue
        if kind == "missing" or resolved is None:
            missing.append(raw)
            continue
        if kind == "shared":
            image_map[raw] = Path(os.path.relpath(resolved, out_root)).as_posix()
            continue

        decoded = unquote(raw)
        raw_path = Path(decoded)
        parts = [part for part in raw_path.parts if part not in ("", "/", ".", "..")]
        if parts and parts[0] == "assets":
            parts = parts[1:]
        relative = Path(*parts) if parts else Path(resolved.name)
        rel_key = relative.as_posix()
        if rel_key in used and used[rel_key] != resolved:
            digest = hashlib.sha256(str(resolved).encode("utf-8")).hexdigest()[:8]
            relative = Path(f"{resolved.stem}-{digest}{resolved.suffix}")

        dest_rel = Path("assets") / relative
        destination = _assert_no_symlink_under(out_root, dest_rel)
        used[relative.as_posix()] = resolved
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination = _assert_no_symlink_under(out_root, dest_rel)
        if resolved.resolve() != destination.resolve():
            fd, tmp_img = tempfile.mkstemp(
                prefix=".img-", suffix=".tmp", dir=destination.parent
            )
            os.close(fd)
            tmp_path = Path(tmp_img)
            try:
                shutil.copy2(resolved, tmp_path)
                os.chmod(tmp_path, 0o644)
                os.replace(tmp_path, destination)
            except Exception:
                tmp_path.unlink(missing_ok=True)
                raise
        image_map[raw] = "assets/" + relative.as_posix()
    return missing, image_map


def _inline_referenced_images(
    md_text: str,
    md_dir: Path,
    shared_assets_dirs: Iterable[Path] = (),
) -> tuple[list[str], dict[str, str], list[str]]:
    """Resolve and base64-encode local/shared images as data URIs for --single-file HTML."""
    missing: list[str] = []
    image_map: dict[str, str] = {}
    extra_warnings: list[str] = []
    encoded_cache: dict[Path, str] = {}
    warned_remote: set[str] = set()

    for raw in extract_image_targets(md_text):
        if raw in image_map:
            continue
        kind, resolved = classify_and_resolve_image(
            raw, md_dir, shared_assets_dirs=shared_assets_dirs
        )
        if kind == "remote":
            normalized = _normalize_url_for_scheme_check(raw).lower()
            if normalized.startswith(("http://", "https://")) and raw not in warned_remote:
                warned_remote.add(raw)
                extra_warnings.append(
                    f"remote image left external in single-file mode: {raw}"
                )
            continue
        if kind == "missing" or resolved is None:
            missing.append(raw)
            continue

        data_uri = encoded_cache.get(resolved)
        if data_uri is None:
            mime = _INLINE_IMAGE_MIMES.get(resolved.suffix.lower())
            if mime is None:
                supported = ", ".join(sorted(_INLINE_IMAGE_MIMES))
                raise BilingualError(
                    f"unsupported local image format for --single-file inlining: {raw} "
                    f"(supported: {supported})"
                )
            encoded = base64.b64encode(resolved.read_bytes()).decode("ascii")
            data_uri = f"data:{mime};base64,{encoded}"
            encoded_cache[resolved] = data_uri
        image_map[raw] = data_uri
    return missing, image_map, extra_warnings


def _load_macros(macros_path: Path | None) -> dict[str, str] | None:
    if macros_path is None:
        return None
    try:
        data = json.loads(macros_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise BilingualError(f"failed to load macros JSON ({macros_path}): {exc}") from exc
    if not isinstance(data, dict) or not all(
        isinstance(k, str) and isinstance(v, str) for k, v in data.items()
    ):
        raise BilingualError("macros JSON must be an object mapping strings to strings")
    return data


def _write_json_atomic(path: Path, payload: dict[str, object]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".bilingual-log-", suffix=".tmp.json", dir=path.parent)
    os.close(fd)
    temporary = Path(tmp_name)
    try:
        temporary.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        os.chmod(temporary, 0o644)
        os.replace(temporary, path)
    except Exception:
        temporary.unlink(missing_ok=True)
        raise
    return path


def build(
    input_path: Path,
    md_path: str | None = None,
    output_dir: str | None = None,
    formats: Iterable[str] = ("md", "html"),
    layout: str | None = None,
    source_lang: str | None = None,
    shared_assets_dirs: Iterable[Path] = (),
    macros_path: Path | None = None,
    chrome: str | None = None,
    chrome_no_sandbox: bool = False,
    katex_archive: Path | None = DEFAULT_KATEX_ARCHIVE,
    katex_dir: Path | None = None,
    single_file: bool = False,
    log_path: Path | None = None,
    strict: bool = False,
) -> dict[str, object]:
    fmt_list = [item.strip().lower() for item in formats if item.strip()]
    if not fmt_list:
        raise BilingualError("at least one output format (md, html, pdf) must be specified")
    unknown = sorted(set(fmt_list) - {"md", "html", "pdf"})
    if unknown:
        raise BilingualError(f"unsupported format(s): {', '.join(unknown)}")

    macros = _load_macros(macros_path)
    md, out = resolve_paths(input_path, md_path, output_dir)
    out_root = out.resolve()
    try:
        text = md.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise BilingualError(f"failed to read source {md}: {exc}") from exc

    document = parse_document(text, md)
    need_html = "html" in fmt_list or "pdf" in fmt_list
    need_migrated_md = "md" in fmt_list and out_root != md.parent.resolve()

    md_image_map: dict[str, str] = {}
    html_image_map: dict[str, str] = {}
    extra_warnings: list[str] = []

    if single_file:
        if need_migrated_md:
            missing, md_image_map = _copy_referenced_assets(
                text, md.parent, out_root, shared_assets_dirs=shared_assets_dirs
            )
            if need_html:
                _, html_image_map, extra_warnings = _inline_referenced_images(
                    text, md.parent, shared_assets_dirs=shared_assets_dirs
                )
        elif need_html:
            missing, html_image_map, extra_warnings = _inline_referenced_images(
                text, md.parent, shared_assets_dirs=shared_assets_dirs
            )
        else:
            missing, md_image_map = _copy_referenced_assets(
                text, md.parent, out_root, shared_assets_dirs=shared_assets_dirs
            )
    else:
        missing, md_image_map = _copy_referenced_assets(
            text, md.parent, out_root, shared_assets_dirs=shared_assets_dirs
        )
        html_image_map = md_image_map

    warnings = [f"missing image: {path}" for path in missing] + extra_warnings
    if missing and strict:
        raise BilingualError("missing image(s): " + ", ".join(missing))

    outputs: dict[str, str] = {}
    if "md" in fmt_list:
        if need_migrated_md:
            target_md = _assert_no_symlink_under(out_root, Path(md.name))
            rewritten_md = _rewrite_image_paths(text, md_image_map)
            fd, tmp_md = tempfile.mkstemp(prefix=".bilingual-", suffix=".tmp.md", dir=out_root)
            os.close(fd)
            tmp_md_path = Path(tmp_md)
            try:
                tmp_md_path.write_text(rewritten_md, encoding="utf-8")
                os.chmod(tmp_md_path, 0o644)
                os.replace(tmp_md_path, target_md)
            except Exception:
                tmp_md_path.unlink(missing_ok=True)
                raise
            outputs["md"] = str(target_md)
        else:
            outputs["md"] = str(md)

    html_path: Path | None = None
    if need_html:
        html_path = render_html(
            document,
            out_root,
            html_name=f"{md.stem}.html",
            layout=layout,
            source_lang=source_lang,
            katex_archive=katex_archive,
            katex_dir=katex_dir,
            image_map=html_image_map,
            macros=macros,
            single_file=single_file,
        )
        if "html" in fmt_list:
            outputs["html"] = str(html_path)

    if "pdf" in fmt_list:
        if html_path is None:
            raise BilingualError("PDF export requires rendered HTML")
        pdf_path = build_pdf(
            html_path,
            out_root / f"{md.stem}.pdf",
            chrome=chrome,
            chrome_no_sandbox=chrome_no_sandbox,
        )
        outputs["pdf"] = str(pdf_path)

    result: dict[str, object] = {
        "built_at": datetime.now(timezone.utc).isoformat(),
        "source": str(md),
        "output_dir": str(out),
        "single_file": bool(single_file),
        "sections": len(document.sections),
        "pairs": len(document.pairs),
        "english_words": sum(len(pair.en.split()) for pair in document.pairs),
        "chinese_characters": sum(len(CJK_RE.findall(pair.zh)) for pair in document.pairs),
        "outputs": outputs,
        "warnings": warnings,
    }
    if log_path is not None:
        if log_path.is_symlink():
            raise BilingualError(f"refusing to overwrite symlink log path: {log_path}")
        written_log = _write_json_atomic(log_path.resolve(), result)
        result["log"] = str(written_log)
    return result


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Build offline bilingual Markdown/HTML/PDF from a paired source",
        allow_abbrev=False,
    )
    parser.add_argument(
        "input",
        type=Path,
        help="Paired bilingual Markdown file or directory containing bilingual.md",
    )
    parser.add_argument("--md", help="Explicit bilingual Markdown source path")
    parser.add_argument(
        "--output-dir",
        help="Output directory (default: parent directory of source Markdown)",
    )
    parser.add_argument(
        "--formats",
        default="md,html",
        help="Comma-separated output formats from md,html,pdf (default: md,html)",
    )
    parser.add_argument(
        "--layout",
        choices=["split", "stacked"],
        help="Override front-matter layout",
    )
    parser.add_argument(
        "--source-lang",
        choices=["en", "zh"],
        help="Override front-matter source_lang",
    )
    parser.add_argument(
        "--shared-assets-dir",
        action="append",
        type=Path,
        default=[],
        help="Directory of shared figures to keep as relative links (repeatable)",
    )
    parser.add_argument(
        "--macros",
        type=Path,
        help="Optional JSON file mapping custom LaTeX macros to expansions",
    )
    parser.add_argument(
        "--chrome",
        help="Chrome/Chromium/Edge/Brave executable path for PDF export",
    )
    parser.add_argument(
        "--chrome-no-sandbox",
        action="store_true",
        help="Opt-in: pass --no-sandbox to Chrome (only for restricted containers)",
    )
    parser.add_argument(
        "--katex-archive",
        type=Path,
        default=DEFAULT_KATEX_ARCHIVE,
        help="Bundled KaTeX .tar.gz archive path",
    )
    parser.add_argument(
        "--katex-dir",
        type=Path,
        help="Optional unpacked local KaTeX directory (overrides --katex-archive)",
    )
    parser.add_argument(
        "--no-katex",
        action="store_true",
        help="Skip embedding local KaTeX assets",
    )
    parser.add_argument(
        "--single-file",
        action="store_true",
        help="Embed all local/shared raster images and KaTeX CSS/JS/fonts directly into a standalone single-file HTML",
    )
    parser.add_argument(
        "--log-path",
        type=Path,
        help="Optional path to write a JSON build log",
    )
    parser.add_argument(
        "--strict",
        action="store_true",
        help="Fail when any referenced local image is missing",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        return exc.code if isinstance(exc.code, int) else 2

    try:
        result = build(
            input_path=args.input,
            md_path=args.md,
            output_dir=args.output_dir,
            formats=args.formats.split(","),
            layout=args.layout,
            source_lang=args.source_lang,
            shared_assets_dirs=args.shared_assets_dir,
            macros_path=args.macros,
            chrome=args.chrome,
            chrome_no_sandbox=args.chrome_no_sandbox,
            katex_archive=None if args.no_katex else args.katex_archive,
            katex_dir=None if args.no_katex else args.katex_dir,
            single_file=args.single_file,
            log_path=args.log_path,
            strict=args.strict,
        )
    except BilingualError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
