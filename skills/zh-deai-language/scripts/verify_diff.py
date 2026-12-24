#!/usr/bin/env python3
"""Post-check conservation, structure, and cleanliness guard for zh-deai-language v2.

Verifies hard anchors between original and revised drafts:
- Dates & times (atomic tokens preventing month/day swaps)
- Numbers & rich units (Unicode minus, Chinese/SI/engineering units, whitespace-normalized)
- URLs & Markdown link targets (outside code blocks)
- Citation keys & cross-references
- Figure/Table/Equation/Section labels
- GFM Table row-to-value binding & dimensions
- Code & math protected spans
- Standard IDs & technical identifiers
- Aligned sentence numeric order & quantifier/negation/direction inversions
- Heading hierarchy & length shrinkage/bloat guard
- Cleanliness re-scan on revised text (blocker zeroing + net slop delta)

Important: PASS means automated patterns detected no specified drift; editors MUST
still manually verify semantic bindings (who did what under which condition).
"""

from __future__ import annotations

import argparse
import difflib
import json
import re
import sys
from collections import Counter
from pathlib import Path
from typing import Any, Dict, List, Tuple
from urllib.parse import urlsplit, urlunsplit

sys.path.insert(0, str(Path(__file__).resolve().parent))

from common import (
    BARE_URL_RE,
    DISPLAY_MATH_BRACKET_RE,
    DISPLAY_MATH_DOLLAR_RE,
    INLINE_CODE_RE,
    INLINE_MATH_DOLLAR_RE,
    INLINE_MATH_PAREN_RE,
    LATEX_ENV_RE,
    MD_LINK_RE,
    count_micro_tokens,
    find_fenced_code_spans,
    infer_track,
    mask_protected_spans,
    split_paragraphs,
)
from scan import load_rules, scan_text


CITATION_RE = re.compile(
    r"\\(?:cite[pt]?|ref|eqref|autoref)\{[^}]+\}"
    r"|\[(?:\d+(?:\s*[-–,，]\s*\d+)*|[甲乙丙丁戊己庚辛壬癸])\]"
)

LABEL_RE = re.compile(
    r"(?:附?图|附?表|式)\s*\(?\d+(?:\.\d+)*(?:[a-zA-Z])?\)?"
    r"|第\s*\d+(?:\.\d+)*\s*[章节条页段组]"
    r"|(?:Fig\.?|Figure|Table|Eq\.?|Section)\s*\(?\d+(?:\.\d+)*\)?"
)

# Atomic dates extracted BEFORE bare numbers so "2026-03-04" -> "2026-04-03" is caught
ISO_DATE_RE = re.compile(r"(?<![A-Za-z0-9_])(\d{4})[-/](\d{1,2})[-/](\d{1,2})(?![A-Za-z0-9_])")
ZH_DATE_YMD_RE = re.compile(r"(\d{4})\s*年\s*(\d{1,2})\s*月\s*(\d{1,2})\s*[日号]")
ZH_DATE_YM_RE = re.compile(r"(\d{4})\s*年\s*(\d{1,2})\s*月(?![\s\d日号])")
ZH_DATE_MD_RE = re.compile(r"(?<!\d)(?<!年)\s*(\d{1,2})\s*月\s*(\d{1,2})\s*[日号]")

# Units: longest first, ASCII right-guard (?![A-Za-z]) so "5mg处理" and "18 ms的" work cleanly
UNIT_LIST = (
    r"个百分点|百分点|万元|亿元|小时|分钟|个月|"
    r"Mbps|Gbps|Kbps|kWh|MWh|kHz|MHz|GHz|kPa|MPa|GPa|ppm|ppb|"
    r"ms|μs|us|ns|min|kg|mg|km|cm|mm|μm|nm|Hz|dB|mV|mA|kW|Pa|mol|KB|MB|GB|TB|"
    r"℃|℉|‰|%|°|倍|元|天|周|年|月|日|"
    r"s|h|g|m|V|A|W|J|K|B"
)

NUMBER_UNIT_RE = re.compile(
    r"(?<![A-Za-z0-9_.])([-\u2212\u2013]?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?)"
    rf"(?:\s*({UNIT_LIST})(?![A-Za-z]))?"
)

STANDARD_ID_RE = re.compile(
    r"(?<![A-Za-z0-9_])(?:GB/T|GB|ISO|IEC|IEEE|CY/T)\s*\d+(?:\.\d+)*(?:[—\-]\d{4})?(?![A-Za-z0-9_])"
)

TECH_IDENT_RE = re.compile(
    r"(?<![A-Za-z0-9_])(?:[a-z]+_[a-z0-9_]+|[A-Za-z]+[0-9]+[A-Za-z0-9_]*|[a-z]+[A-Z][A-Za-z0-9]*|[A-Z][a-z]+[A-Z][A-Za-z0-9]*|[A-Z]{2,}[A-Z0-9_]*)(?![A-Za-z0-9_])"
)

# False negation compounds excluded before counting negations
NEGATION_EXCLUDE_RE = re.compile(
    r"未来|不同|不断|非常|无论|不仅|不止|不难|不妨|不过|不必|不错|不少|不可忽视|不容忽视|不言而喻|"
    r"非(?:线性|平稳|凸|对称|零|空|负|参数|结构化|正式|官方|商业|侵入|阻塞|法|凡)"
)
MODALITY_EXCLUDE_RE = re.compile(r"约束|约定|约会|条约|合约|契约|简约|节约|大约摸|分别率|区分")
NEGATION_WORDS = ["尚未", "没有", "并非", "不能", "禁止", "不得", "未", "不", "无", "非"]
MODALITY_WORDS = ["可能", "仅", "至少", "至多", "约", "分别", "有待", "推测", "初步", "未重复", "未记录"]
QUANTIFIER_WORDS = ["各有", "共有", "合计", "至少", "至多", "不超过", "不低于", "超过", "低于", "以上", "以下", "仅"]

DIR_UP_RE = re.compile(r"上升|增长|提高|提升|增加|高于|扩大|延长")
DIR_DOWN_RE = re.compile(r"下降|降低|减少|低于|缩短|缩小|压缩|减弱")


def _fmt_code(tok: str) -> str:
    if "`" in tok:
        return f"`` {tok} ``"
    return f"`{tok}`"


def _norm_space(s: str) -> str:
    return re.sub(r"\s+", "", s.strip())


def _normalize_url(url: str) -> str:
    u = url.strip().rstrip(".,;:!?。，；：！？")
    parts = urlsplit(u)
    scheme = parts.scheme.lower()
    netloc = parts.netloc.lower()
    path = parts.path.rstrip("/") if parts.path != "/" else parts.path
    return urlunsplit((scheme, netloc, path, parts.query, parts.fragment))


def _normalize_num_unit(num_str: str, unit_str: str | None) -> str:
    # Normalize Unicode minus to ASCII '-'
    n = num_str.replace("\u2212", "-").replace("\u2013", "-")
    if not unit_str:
        return n
    # Normalize whitespace so "5mg" == "5 mg" and "12 %" == "12%"
    return f"{n}{unit_str}"


def _extract_urls(text: str) -> Counter[str]:
    """Extract URLs outside code blocks and inline code."""
    # Mask ONLY code blocks & inline code so URLs remain visible
    buf = list(text)
    for s, e in find_fenced_code_spans(text):
        for i in range(s, e):
            if buf[i] != "\n":
                buf[i] = " "
    surface = "".join(buf)
    surface = INLINE_CODE_RE.sub(lambda m: " " * len(m.group(0)), surface)

    urls: Counter[str] = Counter()
    # First capture Markdown link targets and blank them so BARE_URL_RE doesn't double-count
    def _cap_md(m: re.Match[str]) -> str:
        target = m.group(2)
        if target.startswith(("http://", "https://", "/", "#", "./", "../")):
            urls[_normalize_url(target)] += 1
        return " " * len(m.group(0))

    surface = MD_LINK_RE.sub(_cap_md, surface)
    for m in BARE_URL_RE.finditer(surface):
        urls[_normalize_url(m.group(0))] += 1
    return urls


def _extract_protected_spans(text: str) -> Counter[str]:
    spans: List[str] = []
    # Extract fenced code blocks first and blank them so inline patterns inside code don't double-count
    buf = list(text)
    for s, e in find_fenced_code_spans(text):
        spans.append(text[s:e].strip())
        for i in range(s, e):
            if buf[i] != "\n":
                buf[i] = " "
    rem = "".join(buf)

    for pat in (
        LATEX_ENV_RE,
        DISPLAY_MATH_DOLLAR_RE,
        DISPLAY_MATH_BRACKET_RE,
        INLINE_CODE_RE,
        INLINE_MATH_PAREN_RE,
    ):
        for m in pat.finditer(rem):
            spans.append(m.group(0).strip())
        rem = pat.sub(lambda m: " " * len(m.group(0)), rem)

    for m in INLINE_MATH_DOLLAR_RE.finditer(rem):
        if re.search(r"[A-Za-z\\=+\-*/^_{}<>]", m.group(1)):
            spans.append(m.group(0).strip())
    return Counter(spans)


def _extract_dates(surface: str) -> Tuple[Counter[str], str]:
    dates: Counter[str] = Counter()
    s = surface

    def _sub_ymd(m: re.Match[str]) -> str:
        y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
        dates[f"{y:04d}-{mo:02d}-{d:02d}"] += 1
        return " " * len(m.group(0))

    def _sub_ym(m: re.Match[str]) -> str:
        y, mo = int(m.group(1)), int(m.group(2))
        dates[f"{y:04d}-{mo:02d}"] += 1
        return " " * len(m.group(0))

    def _sub_md(m: re.Match[str]) -> str:
        mo, d = int(m.group(1)), int(m.group(2))
        dates[f"--{mo:02d}-{d:02d}"] += 1
        return " " * len(m.group(0))

    s = ISO_DATE_RE.sub(_sub_ymd, s)
    s = ZH_DATE_YMD_RE.sub(_sub_ymd, s)
    s = ZH_DATE_YM_RE.sub(_sub_ym, s)
    s = ZH_DATE_MD_RE.sub(_sub_md, s)
    return dates, s


def _extract_numbers_in_text(surface: str) -> List[str]:
    out: List[str] = []
    for m in NUMBER_UNIT_RE.finditer(surface):
        tok = _normalize_num_unit(m.group(1), m.group(2))
        if tok:
            out.append(tok)
    return out


def _extract_tables(text: str) -> List[Dict[str, Any]]:
    """Parse GFM Markdown tables into row_key -> numbers bindings."""
    masked = mask_protected_spans(text)
    paragraphs = split_paragraphs(text, masked)
    tables: List[Dict[str, Any]] = []

    def _split_row(ln: str) -> List[str]:
        s = ln.strip()
        if s.startswith("|"):
            s = s[1:]
        if s.endswith("|"):
            s = s[:-1]
        return [c.strip() for c in re.split(r"(?<!\\)\|", s)]

    for p in paragraphs:
        if p.kind != "table":
            continue
        lines = [ln for ln in p.text.splitlines() if ln.strip()]
        if len(lines) < 2:
            continue
        header = _split_row(lines[0])
        rows: Dict[str, Counter[str]] = {}
        row_count = 0
        for row_ln in lines[2:]:
            cells = _split_row(row_ln)
            if not cells:
                continue
            row_count += 1
            key = re.sub(r"\s+", " ", cells[0]).strip() or f"row_{row_count}"
            nums: Counter[str] = Counter()
            for cell in cells[1:]:
                for tok in _extract_numbers_in_text(cell):
                    nums[tok] += 1
            if key in rows:
                key = f"{key}#{row_count}"
            rows[key] = nums
        tables.append({"cols": len(header), "rows_count": row_count, "rows": rows})
    return tables


def _extract_headings(text: str) -> List[Tuple[int, str]]:
    masked = mask_protected_spans(text)
    headings: List[Tuple[int, str]] = []
    for p in split_paragraphs(text, masked):
        if p.kind == "heading":
            m = re.match(r"^[ \t]{0,3}(#{1,6})\s+(.+)$", p.text.strip())
            if m:
                headings.append((len(m.group(1)), m.group(2).strip()))
    return headings


def _extract_anchors(text: str) -> Dict[str, Counter[str]]:
    masked = mask_protected_spans(text)
    urls = _extract_urls(text)
    citations = Counter(_norm_space(m.group(0)) for m in CITATION_RE.finditer(masked))
    labels = Counter(_norm_space(m.group(0)) for m in LABEL_RE.finditer(masked))

    # Blank citations, labels, standards, and dates before extracting bare numbers
    num_surface = CITATION_RE.sub(lambda m: " " * len(m.group(0)), masked)
    num_surface = LABEL_RE.sub(lambda m: " " * len(m.group(0)), num_surface)

    standards = Counter(_norm_space(m.group(0)) for m in STANDARD_ID_RE.finditer(masked))
    num_surface = STANDARD_ID_RE.sub(lambda m: " " * len(m.group(0)), num_surface)

    dates, num_surface = _extract_dates(num_surface)
    numbers = Counter(_extract_numbers_in_text(num_surface))

    identifiers = Counter(standards)
    for m in TECH_IDENT_RE.finditer(masked):
        tok = m.group(0)
        # Exclude pure units or 2-char unit-like uppercase tokens unless clearly identifiers
        if tok in {"ms", "us", "ns", "kg", "mg", "km", "cm", "mm", "Hz", "dB", "mV", "mA", "kW", "Pa", "KB", "MB", "GB", "TB"}:
            continue
        identifiers[tok] += 1

    protected = _extract_protected_spans(text)

    return {
        "dates": dates,
        "numbers": numbers,
        "urls": urls,
        "citations": citations,
        "labels": labels,
        "protected_spans": protected,
        "identifiers": identifiers,
    }


def _diff_counters(orig: Counter[str], rev: Counter[str]) -> Tuple[Dict[str, int], Dict[str, int]]:
    missing: Dict[str, int] = {}
    added: Dict[str, int] = {}
    for k in sorted(set(orig) | set(rev)):
        diff = rev.get(k, 0) - orig.get(k, 0)
        if diff < 0:
            missing[k] = -diff
        elif diff > 0:
            added[k] = diff
    return missing, added


def _count_markers(text: str, words: List[str], exclude_re: re.Pattern[str] | None = None) -> Dict[str, int]:
    masked = mask_protected_spans(text)
    if exclude_re is not None:
        masked = exclude_re.sub(lambda m: " " * len(m.group(0)), masked)
    pat = re.compile("|".join(re.escape(w) for w in sorted(words, key=len, reverse=True)))
    c = Counter(m.group(0) for m in pat.finditer(masked))
    return {w: c.get(w, 0) for w in words if c.get(w, 0) > 0}


def _check_clause_level_inversions(original: str, revised: str) -> Tuple[List[str], List[str]]:
    """Detect negation swaps, quantifier shifts, numeric swaps, and direction inversions."""
    hard_issues: List[str] = []
    advisories: List[str] = []

    orig_m = mask_protected_spans(original)
    rev_m = mask_protected_spans(revised)

    # 1. Direction polarity drift (e.g. 下降 -> 增长)
    o_up, r_up = len(DIR_UP_RE.findall(orig_m)), len(DIR_UP_RE.findall(rev_m))
    o_dn, r_dn = len(DIR_DOWN_RE.findall(orig_m)), len(DIR_DOWN_RE.findall(rev_m))
    if (o_up != r_up or o_dn != r_dn) and (o_up + o_dn == r_up + r_dn) and (o_up + o_dn > 0):
        hard_issues.append(
            f"变化方向词极性反转（上升类 {o_up}→{r_up}，下降类 {o_dn}→{r_dn}），请核查增减方向是否被篡改。"
        )

    # 2. Quantifier drift (e.g. 各有 -> 共有, 至少 -> 至多)
    o_q = _count_markers(original, QUANTIFIER_WORDS)
    r_q = _count_markers(revised, QUANTIFIER_WORDS)
    if o_q != r_q:
        q_miss, q_add = _diff_counters(Counter(o_q), Counter(r_q))
        if q_miss or q_add:
            advisories.append(
                f"量词/边界词变化（原稿减少 {q_miss or '无'}，改稿新增 {q_add or '无'}），请核查“各有/共有”“至少/至多”等范围。"
            )
            # High-risk quantifier swaps escalate to hard_issues
            if (
                ("各有" in q_miss and "共有" in q_add)
                or ("至少" in q_miss and "至多" in q_add)
                or ("至多" in q_miss and "至少" in q_add)
            ):
                hard_issues.append(f"高危量词边界反转（{q_miss} → {q_add}）。")

    # 3. Clause-level negation swap & numeric order swap
    clause_re = re.compile(r"[^，。；！？!?\n]+")
    o_clauses = [c.strip() for c in clause_re.findall(orig_m) if c.strip()]
    r_clauses = [c.strip() for c in clause_re.findall(rev_m) if c.strip()]

    neg_pat = re.compile("|".join(re.escape(w) for w in sorted(NEGATION_WORDS, key=len, reverse=True)))

    def _neg_count(s: str) -> int:
        cleaned = NEGATION_EXCLUDE_RE.sub("", s)
        return len(neg_pat.findall(cleaned))

    if len(o_clauses) == len(r_clauses) and len(o_clauses) >= 2:
        flipped = 0
        for oc, rc in zip(o_clauses, r_clauses):
            if _neg_count(oc) != _neg_count(rc):
                # Check clauses share substantial content (subject/object)
                sim = difflib.SequenceMatcher(None, oc, rc).ratio()
                if sim >= 0.45:
                    flipped += 1
        if flipped >= 2:
            hard_issues.append(f"检测到 {flipped} 处对齐分句否定极性互换/反转，请立即核查否定对象。")

    # 4. Ordered numeric sequence check on same-paragraph count drafts (catches 18ms <-> 23ms swap)
    o_paras = [p for p in split_paragraphs(original, orig_m) if p.kind == "prose"]
    r_paras = [p for p in split_paragraphs(revised, rev_m) if p.kind == "prose"]
    if len(o_paras) == len(r_paras):
        for idx, (op, rp) in enumerate(zip(o_paras, r_paras), start=1):
            o_surf = CITATION_RE.sub(" ", orig_m[op.start : op.end])
            o_surf = LABEL_RE.sub(" ", o_surf)
            r_surf = CITATION_RE.sub(" ", rev_m[rp.start : rp.end])
            r_surf = LABEL_RE.sub(" ", r_surf)
            o_nums = _extract_numbers_in_text(o_surf)
            r_nums = _extract_numbers_in_text(r_surf)
            if len(o_nums) >= 2 and Counter(o_nums) == Counter(r_nums) and o_nums != r_nums:
                hard_issues.append(
                    f"第 {idx} 散文段数值集合相同但顺序改变（{o_nums} → {r_nums}），请核查是否发生数值对调。"
                )

    return hard_issues, advisories


def _check_tables(original: str, revised: str) -> List[str]:
    issues: List[str] = []
    o_tabs = _extract_tables(original)
    r_tabs = _extract_tables(revised)
    if len(o_tabs) != len(r_tabs):
        issues.append(f"Markdown 表格数量变化（{len(o_tabs)} → {len(r_tabs)}）。")
        return issues
    for idx, (ot, rt) in enumerate(zip(o_tabs, r_tabs), start=1):
        if ot["cols"] != rt["cols"] or ot["rows_count"] != rt["rows_count"]:
            issues.append(
                f"表格 #{idx} 维度变化（{ot['rows_count']}×{ot['cols']} → {rt['rows_count']}×{rt['cols']}）。"
            )
            continue
        for rkey, o_nums in ot["rows"].items():
            if rkey not in rt["rows"]:
                issues.append(f"表格 #{idx} 行键 `{rkey}` 在改稿中缺失或改名。")
                continue
            r_nums = rt["rows"][rkey]
            if o_nums != r_nums:
                issues.append(
                    f"表格 #{idx} 行 `{rkey}` 数值变动（原 {dict(o_nums)} → 改 {dict(r_nums)}）。"
                )
    return issues


def verify_pair(
    original: str,
    revised: str,
    rules_data: Dict[str, Any],
    track: str = "auto",
    medium: str = "markdown",
) -> Dict[str, Any]:
    orig_masked = mask_protected_spans(original)
    resolved_track = infer_track(original, orig_masked) if track == "auto" else track

    orig_anchors = _extract_anchors(original)
    rev_anchors = _extract_anchors(revised)

    anchor_diffs: Dict[str, Dict[str, Any]] = {}
    hard_drift_count = 0
    for key in ("dates", "numbers", "urls", "citations", "labels", "protected_spans", "identifiers"):
        missing, added = _diff_counters(orig_anchors[key], rev_anchors[key])
        if key in ("citations", "labels"):
            lost = {k: v for k, v in missing.items() if rev_anchors[key].get(k, 0) == 0}
            invented = {k: v for k, v in added.items() if orig_anchors[key].get(k, 0) == 0}
            count_changed = {
                k: f"{orig_anchors[key].get(k, 0)}→{rev_anchors[key].get(k, 0)}"
                for k in sorted(set(missing) | set(added))
                if k not in lost and k not in invented
            }
            anchor_diffs[key] = {
                "missing": lost,
                "added": invented,
                "count_changed": count_changed,
            }
            hard_drift_count += len(lost) + len(invented)
        else:
            anchor_diffs[key] = {"missing": missing, "added": added, "count_changed": {}}
            hard_drift_count += len(missing) + len(added)

    table_issues = _check_tables(original, revised)
    hard_drift_count += len(table_issues)

    # Heading hierarchy check
    o_heads = _extract_headings(original)
    r_heads = _extract_headings(revised)
    heading_warnings: List[str] = []
    if [lv for lv, _ in o_heads] != [lv for lv, _ in r_heads]:
        heading_warnings.append(
            f"标题层级序列变化（原 {[lv for lv, _ in o_heads]} → 改 {[lv for lv, _ in r_heads]}）。"
        )

    # Bidirectional negation & modality check (excluding false compounds like 未来/不同/非线性/约束)
    orig_neg = _count_markers(original, NEGATION_WORDS, NEGATION_EXCLUDE_RE)
    rev_neg = _count_markers(revised, NEGATION_WORDS, NEGATION_EXCLUDE_RE)
    orig_mod = _count_markers(original, MODALITY_WORDS, MODALITY_EXCLUDE_RE)
    rev_mod = _count_markers(revised, MODALITY_WORDS, MODALITY_EXCLUDE_RE)

    neg_orig_total = sum(orig_neg.values())
    neg_rev_total = sum(rev_neg.values())
    mod_orig_total = sum(orig_mod.values())
    mod_rev_total = sum(rev_mod.values())

    semantic_hard_issues, semantic_advisories = _check_clause_level_inversions(original, revised)
    modality_warnings: List[str] = list(semantic_advisories)

    if neg_orig_total != neg_rev_total:
        direction = "减少" if neg_rev_total < neg_orig_total else "增加"
        msg = f"否定词总数{direction}（{neg_orig_total} → {neg_rev_total}），请核查是否误删否定或将肯定句改为否定句。"
        modality_warnings.append(msg)
        # Affirmative-to-negative flip from 0 -> >=1 escalates to hard semantic issue
        if neg_orig_total == 0 and neg_rev_total > 0:
            semantic_hard_issues.append(msg)

    if mod_orig_total > 0 and mod_rev_total < mod_orig_total:
        modality_warnings.append(
            f"限定/确定度标记减少（{mod_orig_total} → {mod_rev_total}），请核查原有限定条件（如可能/仅/分别/未重复）是否守恒。"
        )

    hard_drift_count += len(semantic_hard_issues)

    # Length & voice conservation check
    o_toks = count_micro_tokens(orig_masked)
    r_toks = count_micro_tokens(mask_protected_spans(revised))
    len_ratio = round(r_toks / o_toks, 3) if o_toks > 0 else 1.0
    voice_warnings: List[str] = []
    if o_toks >= 120:
        if len_ratio < 0.72:
            voice_warnings.append(
                f"篇幅收缩幅度较大（微元比 {len_ratio:.0%}，{o_toks}→{r_toks}），请检查是否过度删减细节导致文本干瘪（FLATTENED）。"
            )
        elif len_ratio > 1.25:
            voice_warnings.append(
                f"篇幅明显膨胀（微元比 {len_ratio:.0%}，{o_toks}→{r_toks}），请检查是否无依据扩写（OVER_BUDGET）。"
            )

    orig_scan = scan_text(original, rules_data, track=resolved_track, medium=medium)
    rev_scan = scan_text(revised, rules_data, track=resolved_track, medium=medium)

    # Net-slop check: warn if revised introduced brand new review-level rule types
    o_rev_ids = Counter(h["rule_id"] for h in orig_scan["hits"] if h["severity"] == "review")
    r_rev_ids = Counter(h["rule_id"] for h in rev_scan["hits"] if h["severity"] == "review")
    new_slop = {k: r_rev_ids[k] - o_rev_ids[k] for k in r_rev_ids if r_rev_ids[k] > o_rev_ids[k]}
    if new_slop:
        voice_warnings.append(
            f"改稿疑似引入原稿没有的高危套语（{dict(new_slop)}），请复核是否“以新 AI 腔替旧 AI 腔”。"
        )

    status = "PASS"
    if rev_scan["stats"]["blocker"] > 0 or hard_drift_count > 0:
        status = "CHECK_REQUIRED"

    return {
        "status": status,
        "track": resolved_track,
        "medium": medium,
        "hard_drift_count": hard_drift_count,
        "length_ratio": len_ratio,
        "anchor_diffs": anchor_diffs,
        "table_issues": table_issues,
        "heading_warnings": heading_warnings,
        "semantic_hard_issues": semantic_hard_issues,
        "negation_modality": {
            "negation_orig": orig_neg,
            "negation_rev": rev_neg,
            "modality_orig": orig_mod,
            "modality_rev": rev_mod,
            "warnings": modality_warnings,
        },
        "voice_warnings": voice_warnings,
        "scan_delta": {
            "original": orig_scan["stats"],
            "revised": rev_scan["stats"],
        },
        "revised_blockers": [h for h in rev_scan["hits"] if h["severity"] == "blocker"],
        "revised_reviews": [h for h in rev_scan["hits"] if h["severity"] == "review"],
    }


def format_markdown(report: Dict[str, Any]) -> str:
    o_st = report["scan_delta"]["original"]
    r_st = report["scan_delta"]["revised"]
    lines = [
        "# zh-deai-language 改后守恒复检报告（v2）",
        "",
        f"- 复检状态：**{report['status']}** ｜ 轨道：`{report['track']}` ｜ 介质：`{report['medium']}` ｜ 篇幅比：`{report['length_ratio']:.0%}`",
        f"- 规则命中变化：blocker `{o_st['blocker']} → {r_st['blocker']}` ｜ review `{o_st['review']} → {r_st['review']}` ｜ advisory `{o_st['advisory']} → {r_st['advisory']}` ｜ 破折号 `{o_st['emdash_total']} → {r_st['emdash_total']}`",
        f"- 硬锚点/结构/极性变动项：**{report['hard_drift_count']}**",
        "",
        "> 边界声明：`PASS` 仅表示已识别的日期、数值/单位、URL、引文、图表节号、表格行值、代码公式、标准号/标识符及显性极性未触发异常；仍须人工复核主客体关系、因果范围与直接引语忠实度。",
        "",
    ]

    anchor_names = {
        "dates": "日期与时间",
        "numbers": "数字与单位",
        "urls": "URL 与链接目标",
        "citations": "引用键与交叉引用",
        "labels": "图表/公式/章节编号",
        "protected_spans": "代码与公式保护块",
        "identifiers": "标准号与技术标识符",
    }

    any_anchor_diff = False
    lines.append("## 1. 硬锚点与结构守恒核查")
    lines.append("")
    for key, label in anchor_names.items():
        diff = report["anchor_diffs"][key]
        cc = diff.get("count_changed", {})
        if not diff["missing"] and not diff["added"] and not cc:
            continue
        any_anchor_diff = True
        miss_str = "、".join(f"{_fmt_code(k)}(×{v})" for k, v in diff["missing"].items()) or "无"
        add_str = "、".join(f"{_fmt_code(k)}(×{v})" for k, v in diff["added"].items()) or "无"
        extra = ""
        if cc:
            cc_str = "、".join(f"{_fmt_code(k)}({v})" for k, v in cc.items())
            extra = f" ｜ 已有项复现次数变化（供参考）：{cc_str}"
        lines.append(f"- **{label}**：原稿缺失 {miss_str} ｜ 改稿新增 {add_str}{extra}")
    for ti in report["table_issues"]:
        any_anchor_diff = True
        lines.append(f"- **表格绑定异常**：{ti}")
    for si in report["semantic_hard_issues"]:
        any_anchor_diff = True
        lines.append(f"- **高危极性/顺序异常**：{si}")
    if not any_anchor_diff:
        lines.append("- 所有已识别硬锚点与表格/顺序绑定均守恒。")
    lines.append("")

    all_warns = (
        report["negation_modality"]["warnings"]
        + report["heading_warnings"]
        + report["voice_warnings"]
    )
    if all_warns:
        lines.append("## 2. 语义/结构/声音保留提示")
        lines.append("")
        for w in all_warns:
            lines.append(f"- {w}")
        lines.append("")

    if report["revised_blockers"]:
        lines.append("## 3. 改稿残留 Blocker（必须清除或登记人工豁免）")
        lines.append("")
        for h in report["revised_blockers"]:
            lines.append(f"- `{h['location']}` `{h['rule_id']}` 命中 `{h['match']}`：{h['action']}")
        lines.append("")

    if report["revised_reviews"]:
        lines.append("## 4. 改稿剩余 Review 候选（确认是否为合理保留）")
        lines.append("")
        for h in report["revised_reviews"]:
            q = " `[引语内]`" if h["in_quote"] else ""
            lines.append(
                f"- `{h['location']}` `{h['rule_id']}` 命中 `{h['match']}`{q}（保留边界：{h['keep_when']}）"
            )
        lines.append("")

    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Verify conservation of dates, numbers/units, URLs, citations, labels, tables, protected spans, identifiers, and polarity between original and revised drafts."
    )
    parser.add_argument("original", type=Path, help="Path to original draft.")
    parser.add_argument("revised", help="Path to revised draft, or '-' for stdin.")
    parser.add_argument(
        "--track",
        choices=("auto", "general", "academic"),
        default="auto",
        help="Target writing track (default: auto).",
    )
    parser.add_argument(
        "--medium",
        choices=("markdown", "plain", "latex", "word"),
        default="markdown",
        help="Target output medium (default: markdown).",
    )
    parser.add_argument(
        "--format",
        choices=("md", "json"),
        default="md",
        help="Output format (default: md).",
    )
    parser.add_argument(
        "--rules",
        type=Path,
        default=Path(__file__).resolve().parent.parent / "rules" / "zh_deai_rules.json",
        help="Path to structured rules JSON.",
    )
    parser.add_argument(
        "--strict",
        action="store_true",
        help="Exit with code 2 when status is CHECK_REQUIRED.",
    )
    args = parser.parse_args()

    original = args.original.read_text(encoding="utf-8")
    revised = sys.stdin.read() if args.revised == "-" else Path(args.revised).read_text(encoding="utf-8")
    rules_data = load_rules(args.rules)

    report = verify_pair(
        original, revised, rules_data, track=args.track, medium=args.medium
    )

    if args.format == "json":
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(format_markdown(report))

    if args.strict and report["status"] != "PASS":
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
