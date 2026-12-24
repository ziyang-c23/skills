#!/usr/bin/env python3
"""Shared text parsing, span masking, quote/section detection, and utilities for zh-deai-language v2."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import List, Tuple


# Matches Markdown fenced code blocks (``` or ~~~) with line-start anchor and matching closing fence
FENCE_OPEN_RE = re.compile(r"^[ \t]{0,3}(`{3,}|~{3,})([^\n]*)$")
# Multi-backtick inline code (CommonMark-like: `` `a` `` or `a`)
INLINE_CODE_RE = re.compile(r"(?<!`)(`+)(?!`)(.+?)(?<!`)\1(?!`)")
# LaTeX math / code environments
LATEX_ENV_RE = re.compile(
    r"\\begin\{(equation|align|gather|multline|eqnarray|verbatim|lstlisting|minted|tikzpicture)\*?\}"
    r"[\s\S]*?"
    r"\\end\{\1\*?\}"
)
DISPLAY_MATH_DOLLAR_RE = re.compile(r"(?<!\\)\$\$[\s\S]*?(?<!\\)\$\$")
DISPLAY_MATH_BRACKET_RE = re.compile(r"\\\[[\s\S]*?\\\]")
INLINE_MATH_PAREN_RE = re.compile(r"\\\([^\n]+?\\\)")
# Inline $...$ guarded against currency like "$100万...$200万":
# - Must not contain Chinese characters or CJK punctuation inside
# - Must not immediately precede another digit right after closing $
# - Allows spaces around ASCII math like "$ a + b = c $" when math operators/letters exist
INLINE_MATH_DOLLAR_RE = re.compile(
    r"(?<!\\)(?<!\$)\$(?!\$)"
    r"(?![0-9]+(?:\.[0-9]+)?(?:\s*[万亿元美元块kKmMbB]|[^\$\n]*[\u4e00-\u9fff]))"
    r"([^\$\n\u4e00-\u9fff。，；：！？、]{1,120}?)"
    r"(?<!\\)\$(?!\$)(?![0-9])"
)

# Markdown links [label](url) supporting one level of balanced parentheses in URL
MD_LINK_RE = re.compile(
    r"\[([^\]\n]+)\]\(((?:[^()\s]+|\([^()\s]*\))+)(?:\s+[\"'][^\"'\n]*[\"'])?\)"
)
# Bare URLs stopping cleanly before Chinese punctuation and closing brackets
BARE_URL_RE = re.compile(
    r"https?://[^\s<>\"'）)】\]}。，；：！？、”’」』《》]+"
)

# Direct quotes (up to 2000 chars, allowing single newlines inside)
DIRECT_QUOTE_RE = re.compile(r"“[^”]{1,2000}”|「[^」]{1,2000}」")
QUOTE_INTRO_RE = re.compile(
    r"(?:说|称|道|答|问|写|指出|回答|表示|强调|坦言|引用|写道|原话|引述|记录)[：:，,]?\s*$"
)
SHORT_SCARE_QUOTE_RE = re.compile(r"^[“「]([\u4e00-\u9fff]{2,6})[”」]$")

MICRO_TOKEN_RE = re.compile(r"[\u4e00-\u9fff]|[A-Za-z0-9]+")

# Abbreviations that must not end an English sentence on "."
EN_ABBREV_SET = {
    "fig", "figs", "eq", "eqs", "tab", "sec", "ch", "no", "vol", "pp", "p",
    "vs", "etc", "e.g", "i.e", "al", "cf", "dr", "mr", "ms", "prof", "st",
    "inc", "ltd", "co", "approx", "ca", "ref", "refs", "table",
}


@dataclass
class Sentence:
    index: int  # 1-based within paragraph
    text: str
    start: int  # offset in full document (inclusive)
    end: int    # offset in full document (exclusive)


@dataclass
class Paragraph:
    index: int  # 1-based
    text: str
    start: int
    end: int
    kind: str  # "frontmatter" | "heading" | "code" | "table" | "list" | "blockquote" | "prose"
    section: str  # inferred section tag
    sentences: List[Sentence]


def _blank_preserve_newlines(s: str) -> str:
    return "".join("\n" if ch == "\n" else " " for ch in s)


def _blank_match(m: re.Match[str]) -> str:
    return _blank_preserve_newlines(m.group(0))


def find_frontmatter_span(text: str) -> Tuple[int, int] | None:
    """Return (start, end) of leading YAML frontmatter if present."""
    if not text.startswith("---\n") and not text.startswith("---\r\n"):
        return None
    lines = text.splitlines(keepends=True)
    pos = len(lines[0])
    for idx in range(1, min(len(lines), 201)):
        ln = lines[idx].strip()
        pos += len(lines[idx])
        if ln in ("---", "..."):
            return (0, pos)
    return None


def find_fenced_code_spans(text: str) -> List[Tuple[int, int]]:
    """Line-state machine finding all ``` and ~~~ fenced code spans (unclosed masks to EOF)."""
    spans: List[Tuple[int, int]] = []
    lines = text.splitlines(keepends=True)
    offset = 0
    in_fence = False
    fence_char = ""
    fence_len = 0
    fence_start = 0

    for ln in lines:
        stripped_nl = ln.rstrip("\r\n")
        if not in_fence:
            m = FENCE_OPEN_RE.match(stripped_nl)
            if m:
                marker = m.group(1)
                info = m.group(2)
                # Backtick fence info string cannot contain backticks
                if marker[0] == "`" and "`" in info:
                    offset += len(ln)
                    continue
                in_fence = True
                fence_char = marker[0]
                fence_len = len(marker)
                fence_start = offset
        else:
            close_m = re.match(
                rf"^[ \t]{{0,3}}{re.escape(fence_char)}{{{fence_len},}}[ \t]*$",
                stripped_nl,
            )
            if close_m:
                spans.append((fence_start, offset + len(ln)))
                in_fence = False
        offset += len(ln)

    if in_fence:
        spans.append((fence_start, len(text)))
    return spans


def find_blockquote_spans(text: str) -> List[Tuple[int, int]]:
    """Return spans for Markdown blockquote lines (> ...)."""
    spans: List[Tuple[int, int]] = []
    offset = 0
    for ln in text.splitlines(keepends=True):
        if re.match(r"^[ \t]{0,3}>", ln):
            spans.append((offset, offset + len(ln)))
        offset += len(ln)
    return spans


def mask_protected_spans(text: str) -> str:
    """Replace frontmatter, fenced/inline code, LaTeX envs, math, and URLs with spaces.

    Invariant: len(masked) == len(text) and every '\\n' stays at the exact same offset.
    """
    buf = list(text)

    def _mask_range(s: int, e: int) -> None:
        for i in range(s, e):
            if buf[i] != "\n":
                buf[i] = " "

    fm = find_frontmatter_span(text)
    if fm:
        _mask_range(fm[0], fm[1])

    for s, e in find_fenced_code_spans(text):
        _mask_range(s, e)

    masked = "".join(buf)

    for pattern in (
        LATEX_ENV_RE,
        DISPLAY_MATH_DOLLAR_RE,
        DISPLAY_MATH_BRACKET_RE,
        INLINE_CODE_RE,
        INLINE_MATH_PAREN_RE,
    ):
        masked = pattern.sub(_blank_match, masked)

    # Guarded inline $...$ math: require at least one math signal (letter/operator/backslash)
    # and reject bare numbers like "$100$" or currency intervals
    def _mask_inline_math(m: re.Match[str]) -> str:
        inner = m.group(1)
        if not re.search(r"[A-Za-z\\=+\-*/^_{}<>]", inner):
            return m.group(0)
        return _blank_preserve_newlines(m.group(0))

    masked = INLINE_MATH_DOLLAR_RE.sub(_mask_inline_math, masked)

    # Mask URL target inside Markdown links [label](url) while keeping visible label scannable
    def _mask_md_link(m: re.Match[str]) -> str:
        full = m.group(0)
        label_end = len(m.group(1)) + 2  # "[" + label + "]"
        return full[:label_end] + _blank_preserve_newlines(full[label_end:])

    masked = MD_LINK_RE.sub(_mask_md_link, masked)
    masked = BARE_URL_RE.sub(_blank_match, masked)
    return masked


def find_direct_quote_spans(
    raw_text: str, masked_text: str
) -> Tuple[List[Tuple[int, int]], List[Tuple[int, int]]]:
    """Return (direct_quote_spans, short_scare_quote_spans).

    Distinguishes genuine direct quotes (long quotes, quotes preceded by speech/citation
    verbs, or Markdown blockquotes) from 2-6 char metaphor/scare quotes like “赋能”.
    """
    direct_spans: List[Tuple[int, int]] = []
    scare_spans: List[Tuple[int, int]] = []

    for m in DIRECT_QUOTE_RE.finditer(masked_text):
        s, e = m.start(), m.end()
        seg = raw_text[s:e]
        prefix = raw_text[max(0, s - 12) : s]
        is_short_cjk = SHORT_SCARE_QUOTE_RE.match(seg) is not None
        if is_short_cjk and not QUOTE_INTRO_RE.search(prefix):
            scare_spans.append((s, e))
        else:
            direct_spans.append((s, e))

    # Include Markdown blockquotes as quoted context
    bq_spans = find_blockquote_spans(masked_text)
    direct_spans.extend(bq_spans)
    return direct_spans, scare_spans


def is_in_spans(start: int, end: int, spans: List[Tuple[int, int]]) -> bool:
    for s, e in spans:
        if start >= s and end <= e:
            return True
    return False


def spans_overlap(s1: int, e1: int, s2: int, e2: int) -> bool:
    return max(s1, s2) < min(e1, e2)


def _infer_section_from_heading(heading_line: str) -> str:
    h = re.sub(r"^#{1,6}\s*", "", heading_line).strip().lower()
    if re.search(r"^(?:摘\s*要|abstract)\b", h):
        return "abstract"
    if re.search(r"(?:引言|绪论|introduction)", h):
        return "intro"
    if re.search(r"(?:相关工作|研究现状|文献综述|related work|literature)", h):
        return "related"
    if re.search(r"(?:方法|模型|算法|原理|架构|method|approach)", h):
        return "method"
    if re.search(r"(?:实验|消融|评测|结果|experiment|evaluation|result)", h):
        return "exp"
    if re.search(r"(?:讨论|局限|限制|discussion|limitation)", h):
        return "discussion"
    if re.search(r"(?:结论|结语|总结|展望|conclusion|future)", h):
        return "conclusion"
    if re.search(r"(?:审稿|回复|修改说明|rebuttal|response)", h):
        return "rebuttal"
    if re.search(r"(?:开题|拟开展|研究计划|proposal)", h):
        return "proposal"
    if re.search(r"^(?:参考文献|references)\b", h):
        return "references"
    return "body"


def _classify_paragraph(raw: str, is_fm: bool, is_code: bool) -> str:
    if is_fm:
        return "frontmatter"
    if is_code:
        return "code"
    stripped = raw.strip()
    if not stripped:
        return "prose"
    lines = [ln for ln in stripped.splitlines() if ln.strip()]
    if len(lines) == 1 and re.match(r"^[ \t]{0,3}#{1,6}\s+", lines[0]):
        return "heading"
    if all(re.match(r"^[ \t]{0,3}>", ln) for ln in lines):
        return "blockquote"
    if (
        len(lines) >= 2
        and "|" in lines[0]
        and re.match(r"^\s*\|?\s*:?-{3,}:?\s*(?:\|\s*:?-{3,}:?\s*)*\|?\s*$", lines[1])
    ):
        return "table"
    if all(re.match(r"^\s*(?:[-*+•]|\d+[.)、])\s+", ln) for ln in lines):
        return "list"
    return "prose"


def _split_sentences_in_chunk(raw: str, masked: str, base_offset: int) -> List[Sentence]:
    """Split a paragraph into sentences using masked text for punctuation boundaries."""
    sentences: List[Sentence] = []
    n = len(raw)
    start = 0
    s_idx = 0
    i = 0

    def _flush(seg_start: int, seg_end: int) -> None:
        nonlocal s_idx
        sub = raw[seg_start:seg_end]
        if not sub.strip():
            return
        lead = len(sub) - len(sub.lstrip())
        trail = len(sub) - len(sub.rstrip())
        s_idx += 1
        sentences.append(
            Sentence(
                index=s_idx,
                text=sub.strip(),
                start=base_offset + seg_start + lead,
                end=base_offset + seg_end - trail,
            )
        )

    while i < n:
        ch = masked[i]
        is_end = False

        if ch in "。！？!?":
            is_end = True
            # Consume consecutive terminal punctuation like "？！"
            while i + 1 < n and masked[i + 1] in "。！？!?":
                i += 1
        elif ch == "\n":
            # Line break splits sentences in lists/headings or when previous non-space ended sentence
            # Keep soft-wrapped prose joined unless next line starts a list/heading/blockquote
            next_line = raw[i + 1 :]
            if re.match(r"^\s*(?:[-*+•#>|]|\d+[.)、]\s)", next_line):
                is_end = True
        elif ch == ".":
            # English sentence terminator only if followed by whitespace/EOF + CJK/uppercase
            prev_word_m = re.search(r"([A-Za-z]+)$", masked[max(0, i - 12) : i])
            prev_word = prev_word_m.group(1).lower() if prev_word_m else ""
            prev_ch = masked[i - 1] if i > 0 else ""
            next_ch = masked[i + 1] if i + 1 < n else ""
            after_ws = raw[i + 1 :].lstrip(" \t")
            next_sig = after_ws[0] if after_ws else ""
            if (
                not (prev_ch.isdigit() and next_ch.isdigit())
                and prev_word not in EN_ABBREV_SET
                and len(prev_word) != 1
                and (next_ch in ("", " ", "\t", "\n"))
                and (not next_sig or next_sig.isupper() or ("\u4e00" <= next_sig <= "\u9fff"))
            ):
                is_end = True

        if is_end:
            end_pos = i + 1
            # Absorb trailing closing quotes/brackets and citation markers like "[3]"
            if ch != "\n":
                while end_pos < n and raw[end_pos] in "”’」』）】）》\"'":
                    end_pos += 1
                cite_m = re.match(r"^(?:\[\^?\w+(?:[,，\-–]\s*\w+)*\])+", raw[end_pos:])
                if cite_m:
                    end_pos += cite_m.end()
            _flush(start, end_pos)
            start = end_pos
            i = end_pos
        else:
            i += 1

    if start < n:
        _flush(start, n)

    return sentences


def split_paragraphs(text: str, masked_text: str | None = None) -> List[Paragraph]:
    """Split text into typed paragraphs and sentences with half-open [start, end) offsets."""
    if masked_text is None:
        masked_text = mask_protected_spans(text)

    fm_span = find_frontmatter_span(text)
    code_spans = find_fenced_code_spans(text)
    protected_blocks: List[Tuple[int, int, str]] = []
    if fm_span:
        protected_blocks.append((fm_span[0], fm_span[1], "frontmatter"))
    for cs, ce in code_spans:
        protected_blocks.append((cs, ce, "code"))
    protected_blocks.sort()

    # Build non-overlapping raw segments splitting around frontmatter, fences, headings, and blank lines
    segments: List[Tuple[int, int, str]] = []
    cursor = 0

    def _split_plain_region(r_start: int, r_end: int) -> None:
        region = text[r_start:r_end]
        if not region.strip():
            return
        # Split on blank lines OR ATX heading boundaries without requiring blank lines after heading
        lines = region.splitlines(keepends=True)
        chunk_start = r_start
        chunk_kind = "normal"
        pos = r_start
        has_content = False

        for ln in lines:
            ln_end = pos + len(ln)
            is_blank = not ln.strip()
            is_heading = bool(re.match(r"^[ \t]{0,3}#{1,6}\s+\S", ln))
            if is_blank:
                if has_content:
                    segments.append((chunk_start, pos, chunk_kind))
                    has_content = False
                chunk_start = ln_end
            elif is_heading:
                if has_content:
                    segments.append((chunk_start, pos, chunk_kind))
                segments.append((pos, ln_end, "heading"))
                has_content = False
                chunk_start = ln_end
            else:
                if not has_content:
                    chunk_start = pos
                    chunk_kind = "normal"
                    has_content = True
            pos = ln_end

        if has_content:
            segments.append((chunk_start, r_end, chunk_kind))

    for bs, be, bkind in protected_blocks:
        if cursor < bs:
            _split_plain_region(cursor, bs)
        segments.append((bs, be, bkind))
        cursor = max(cursor, be)
    if cursor < len(text):
        _split_plain_region(cursor, len(text))

    paragraphs: List[Paragraph] = []
    p_idx = 0
    current_section = "body"
    for start, end, seg_tag in segments:
        raw = text[start:end]
        if not raw.strip():
            continue
        p_idx += 1
        kind = _classify_paragraph(raw, seg_tag == "frontmatter", seg_tag == "code")
        if kind == "heading":
            current_section = _infer_section_from_heading(raw.strip())
        sentences: List[Sentence] = []
        if kind not in ("code", "frontmatter"):
            sentences = _split_sentences_in_chunk(raw, masked_text[start:end], start)
        paragraphs.append(
            Paragraph(
                index=p_idx,
                text=raw,
                start=start,
                end=end,
                kind=kind,
                section=current_section,
                sentences=sentences,
            )
        )
    return paragraphs


def locate_offset(offset: int, paragraphs: List[Paragraph]) -> Tuple[int, int, str, str]:
    """Return (paragraph_index, sentence_index, sentence_text, next_sentence_text).

    Uses strict half-open intervals [start, end) so sentence boundaries never collide.
    """
    for p in paragraphs:
        if p.start <= offset < p.end:
            for idx, s in enumerate(p.sentences):
                if s.start <= offset < s.end:
                    nxt = p.sentences[idx + 1].text if idx + 1 < len(p.sentences) else ""
                    return p.index, s.index, s.text, nxt
            # Fallback if offset sits in trailing whitespace of paragraph
            first_line = p.text.strip().splitlines()[0] if p.text.strip() else ""
            return p.index, 0, first_line, ""
    return 0, 0, "", ""


def count_micro_tokens(text: str) -> int:
    return len(MICRO_TOKEN_RE.findall(text))


def infer_track(text: str, masked_text: str | None = None) -> str:
    """Heuristically infer 'academic' vs 'general' track from visible (masked) prose only."""
    surface = masked_text if masked_text is not None else mask_protected_spans(text)
    academic_signals = [
        r"\\cite[pt]?\{",
        r"\\ref\{",
        r"\[\d+(?:\s*[-–,，]\s*\d+)*\]",
        r"(?:表|图)\s*\d+",
        r"(?:摘要|引言|参考文献|消融实验|审稿|修订稿|显著性|置信区间|基线|对照组|样本量|开题报告)",
        r"p\s*[<≤=]\s*0?\.\d+",
    ]
    hits = sum(1 for pat in academic_signals if re.search(pat, surface))
    return "academic" if hits >= 2 else "general"
