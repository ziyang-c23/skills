#!/usr/bin/env python3
"""Pre-scan rule and stylometric engine for zh-deai-language v2.

Locates blocker artifacts, high-signal AI lexical/rhetoric/translationese/academic/genre
candidates, cross-sentence/cluster anomalies, and length-gated stylometric advisories
with exact P{p}S{s} coordinates and retention boundaries. Candidate retrieval only —
never blind replacement.
"""

from __future__ import annotations

import argparse
import json
import re
import statistics
import sys
from collections import Counter
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

sys.path.insert(0, str(Path(__file__).resolve().parent))

from common import (
    Paragraph,
    count_micro_tokens,
    find_direct_quote_spans,
    infer_track,
    is_in_spans,
    locate_offset,
    mask_protected_spans,
    spans_overlap,
    split_paragraphs,
)


SEVERITY_ORDER = {"blocker": 0, "review": 1, "advisory": 2}
CLAUSE_SPLIT_RE = re.compile(r"[，,；;：:。！？!?]+")
THEOREM_BOLD_RE = re.compile(r"^\*\*(?:定理|引理|推论|定义|命题|公理|例|注)\s*\d+(?:\.\d+)*\*\*$")
INLINE_IGNORE_RE = re.compile(r"<!--\s*deai-(?:ignore|allow)\s*:\s*([A-Za-z0-9_,\-\s*]+?)\s*-->")


@dataclass
class Hit:
    rule_id: str
    category: str
    severity: str
    location: str
    match: str
    snippet: str
    label: str
    ref: str
    action: str
    keep_when: str
    in_quote: bool = False
    start: int = -1
    end: int = -1
    priority: int = 50
    also_matched: List[str] = field(default_factory=list)


def load_rules(rules_path: Path) -> Dict[str, Any]:
    with rules_path.open("r", encoding="utf-8") as f:
        return json.load(f)


def load_custom_whitelist(paths: List[Path]) -> Tuple[List[str], List[re.Pattern[str]], set[str]]:
    """Parse --whitelist files: lines starting with term:, re:, or rule:."""
    terms: List[str] = []
    regexes: List[re.Pattern[str]] = []
    disabled_rules: set[str] = set()
    for path in paths:
        for raw_ln in path.read_text(encoding="utf-8").splitlines():
            ln = raw_ln.strip()
            if not ln or ln.startswith("#"):
                continue
            if ln.startswith("term:"):
                val = ln[5:].strip()
                if val:
                    terms.append(val)
            elif ln.startswith("re:"):
                val = ln[3:].strip()
                if val:
                    regexes.append(re.compile(val))
            elif ln.startswith("rule:"):
                val = ln[5:].strip()
                if val:
                    disabled_rules.add(val)
            else:
                terms.append(ln)
    return terms, regexes, disabled_rules


def _collect_inline_ignores(raw_text: str) -> Tuple[set[str], Dict[int, set[str]]]:
    """Return (global_ignored_rules, line_ignored_rules) from <!-- deai-ignore: ID -->."""
    global_ids: set[str] = set()
    line_ids: Dict[int, set[str]] = {}
    for line_no, ln in enumerate(raw_text.splitlines(), start=1):
        for m in INLINE_IGNORE_RE.finditer(ln):
            ids = {tok.strip() for tok in m.group(1).split(",") if tok.strip()}
            if ln.strip() == m.group(0).strip():
                # Standalone comment applies to next line (or global if *)
                line_ids.setdefault(line_no + 1, set()).update(ids)
            else:
                line_ids.setdefault(line_no, set()).update(ids)
    return global_ids, line_ids


def _make_snippet(text: str, start: int, end: int, radius: int = 18) -> str:
    s = max(0, start - radius)
    e = min(len(text), end + radius)
    frag = text[s:e].replace("\n", " ").strip()
    prefix = "…" if s > 0 else ""
    suffix = "…" if e < len(text) else ""
    return f"{prefix}{frag}{suffix}"


def _offset_to_line(text: str, offset: int) -> int:
    return text.count("\n", 0, offset) + 1


def _is_whitelisted(
    wl_re: re.Pattern[str],
    scope: str,
    raw_text: str,
    masked_text: str,
    m_start: int,
    m_end: int,
    sent_text: str,
    next_sent_text: str,
) -> bool:
    if scope == "sentence+1":
        combined = f"{sent_text} {next_sent_text}".strip()
        return bool(wl_re.search(combined))
    if scope == "sentence":
        return bool(wl_re.search(sent_text))
    # Default: "span" — whitelist match must overlap or touch the hit span (±6 chars window)
    win_s = max(0, m_start - 12)
    win_e = min(len(masked_text), m_end + 12)
    surface = raw_text[win_s:win_e]
    rel_s = m_start - win_s
    rel_e = m_end - win_s
    for wm in wl_re.finditer(surface):
        if spans_overlap(wm.start(), wm.end(), max(0, rel_s - 2), min(len(surface), rel_e + 2)):
            return True
    return False


def _run_regex_rules(
    raw_text: str,
    masked_text: str,
    paragraphs: List[Paragraph],
    direct_quote_spans: List[Tuple[int, int]],
    rules: List[Dict[str, Any]],
    track: str,
    custom_ignore_spans: List[Tuple[int, int]],
    disabled_rules: set[str],
    line_ignores: Dict[int, set[str]],
) -> Tuple[List[Hit], int]:
    hits: List[Hit] = []
    suppressed = 0

    for rule in rules:
        rule_id = rule["id"]
        if rule_id in disabled_rules:
            continue
        if track not in rule.get("tracks", ["general", "academic"]):
            continue

        base_severity = rule["severity"]
        if track == "academic" and "academic_severity" in rule:
            base_severity = rule["academic_severity"]

        target_text = raw_text if rule.get("scan_raw") else masked_text
        flags = re.IGNORECASE if rule.get("ignore_case") else 0
        regex = re.compile(rule["pattern"], flags)

        wl_pat = rule.get("whitelist_regex")
        wl_re = re.compile(wl_pat, re.IGNORECASE) if wl_pat else None
        wl_scope = rule.get("whitelist_scope", "span")

        dg_pat = rule.get("downgrade_regex")
        dg_re = re.compile(dg_pat, re.IGNORECASE) if dg_pat else None
        dg_to = rule.get("downgrade_to", "advisory")

        quote_policy = rule.get("quote_policy", "downgrade")
        priority = rule.get("priority", 50)

        for m in regex.finditer(target_text):
            m_start, m_end = m.start(), m.end()

            # Check custom --whitelist spans
            if custom_ignore_spans and any(
                spans_overlap(m_start, m_end, is_, ie_) for is_, ie_ in custom_ignore_spans
            ):
                suppressed += 1
                continue

            # Check inline <!-- deai-ignore: RULE_ID -->
            ln = _offset_to_line(raw_text, m_start)
            ln_ign = line_ignores.get(ln)
            if ln_ign and (rule_id in ln_ign or "*" in ln_ign):
                suppressed += 1
                continue

            p_idx, s_idx, sent_text, next_sent_text = locate_offset(m_start, paragraphs)
            if wl_re is not None and _is_whitelisted(
                wl_re, wl_scope, raw_text, masked_text, m_start, m_end, sent_text, next_sent_text
            ):
                continue

            severity = base_severity
            if dg_re is not None and _is_whitelisted(
                dg_re, wl_scope, raw_text, masked_text, m_start, m_end, sent_text, next_sent_text
            ):
                severity = dg_to

            in_q = is_in_spans(m_start, m_end, direct_quote_spans)
            if in_q and quote_policy == "downgrade" and severity in ("blocker", "review"):
                severity = "advisory"

            loc = f"P{p_idx}S{s_idx}" if s_idx > 0 else f"P{p_idx}"
            matched_raw = raw_text[m_start:m_end]
            hits.append(
                Hit(
                    rule_id=rule_id,
                    category=rule["category"],
                    severity=severity,
                    location=loc,
                    match=matched_raw,
                    snippet=_make_snippet(raw_text, m_start, m_end),
                    label=rule["label"],
                    ref=rule["ref"],
                    action=rule["action"],
                    keep_when=rule["keep_when"],
                    in_quote=in_q,
                    start=m_start,
                    end=m_end,
                    priority=priority,
                )
            )

    return _dedupe_overlapping_hits(hits), suppressed


def _dedupe_overlapping_hits(hits: List[Hit]) -> List[Hit]:
    """Deduplicate overlapping span hits by keeping highest (severity, priority, length)."""
    span_hits = [h for h in hits if h.start >= 0 and h.end > h.start]
    other_hits = [h for h in hits if not (h.start >= 0 and h.end > h.start)]

    # Sort best candidate first
    span_hits.sort(
        key=lambda h: (
            SEVERITY_ORDER.get(h.severity, 9),
            -h.priority,
            -(h.end - h.start),
            h.start,
        )
    )
    kept: List[Hit] = []
    for cand in span_hits:
        merged = False
        for prev in kept:
            if spans_overlap(cand.start, cand.end, prev.start, prev.end):
                # Keep both only if distinct blockers
                if cand.severity == "blocker" and prev.severity == "blocker" and cand.rule_id != prev.rule_id:
                    continue
                if cand.rule_id != prev.rule_id and cand.rule_id not in prev.also_matched:
                    prev.also_matched.append(cand.rule_id)
                merged = True
                break
        if not merged:
            kept.append(cand)
    return kept + other_hits


def _apply_escalations(
    hits: List[Hit],
    paragraphs: List[Paragraph],
    thresholds: Dict[str, Any],
) -> List[Hit]:
    """Apply density, position, and paragraph-cooccurrence escalations for RH rules."""
    prose_paras = [p for p in paragraphs if p.kind == "prose"]
    last_prose_idx = prose_paras[-1].index if prose_paras else -1
    para_last_sent: Dict[int, int] = {
        p.index: (p.sentences[-1].index if p.sentences else 0) for p in prose_paras
    }

    # 1. RH4-ESSENCE density escalation
    ess_hits = [h for h in hits if h.rule_id == "RH4-ESSENCE" and not h.in_quote]
    ess_by_p = Counter(h.location.split("S")[0] for h in ess_hits)
    ess_doc_lim = thresholds.get("essence_per_document", 3)
    ess_para_lim = thresholds.get("essence_per_paragraph", 2)
    for h in ess_hits:
        p_key = h.location.split("S")[0]
        if len(ess_hits) >= ess_doc_lim or ess_by_p[p_key] >= ess_para_lim:
            if h.severity == "advisory":
                h.severity = "review"

    # 2. Position escalation: paragraph-end aphorism or document-end uplift/balance
    for h in hits:
        if h.in_quote:
            continue
        m = re.match(r"^P(\d+)(?:S(\d+))?$", h.location)
        if not m:
            continue
        p_num = int(m.group(1))
        s_num = int(m.group(2) or 0)
        if h.rule_id == "RH5-APHORISM" and s_num > 0 and s_num == para_last_sent.get(p_num, -1):
            h.severity = "review"
        if h.rule_id in ("RH7-UPLIFT", "RH5-APHORISM", "RH4-ONLY-KEY") and p_num == last_prose_idx:
            h.severity = "review"

    # 3. Paragraph-level RH cluster detection (≥3 distinct rhetoric hits in one paragraph)
    rh_limit = thresholds.get("rh_cluster_per_paragraph", 3)
    rh_by_p: Dict[int, List[Hit]] = {}
    for h in hits:
        if h.category == "rhetoric" and not h.in_quote:
            m = re.match(r"^P(\d+)", h.location)
            if m:
                rh_by_p.setdefault(int(m.group(1)), []).append(h)

    extra_hits: List[Hit] = []
    para_map = {p.index: p for p in paragraphs}
    for p_num, group in rh_by_p.items():
        distinct_ids = sorted({h.rule_id for h in group})
        if len(distinct_ids) >= rh_limit:
            p = para_map.get(p_num)
            snip = p.text.strip().replace("\n", " ")[:60] if p else ""
            extra_hits.append(
                Hit(
                    rule_id="RH-CLUSTER-PARA",
                    category="rhetoric",
                    severity="review",
                    location=f"P{p_num}",
                    match=", ".join(distinct_ids[:4]),
                    snippet=snip + ("…" if p and len(p.text.strip()) > 60 else ""),
                    label=f"单段高阶修辞套路堆叠（{len(distinct_ids)} 类）",
                    ref="RH1-RH9 / A0-2",
                    action="整段过五项测试（删除/对手/换词/可证伪/条件），剥离多层修辞壳，保留核心事实。",
                    keep_when="刻意营造演讲或评论风格且作者确认。",
                )
            )

    return hits + extra_hits


def _run_structural_checks(
    raw_text: str,
    masked_text: str,
    paragraphs: List[Paragraph],
    direct_quote_spans: List[Tuple[int, int]],
    thresholds: Dict[str, Any],
    track: str,
    medium: str,
) -> List[Hit]:
    hits: List[Hit] = []

    emdash_limit = thresholds.get("emdash_per_paragraph", 2)
    trans_para_limit = thresholds.get("transition_per_paragraph", 3)
    trans_consec_limit = thresholds.get("transition_consecutive_sentences", 2)
    trans_words = thresholds.get("transition_words", [])
    bold_limit = thresholds.get("bold_spans_per_paragraph", 3)
    inline_list_limit = thresholds.get("inline_header_list_consecutive_lines", 3)
    num_frag_limit = thresholds.get("numbered_pseudo_section_consecutive_lines", 2)

    trans_re = re.compile("|".join(re.escape(w) for w in trans_words)) if trans_words else None
    trans_start_re = (
        re.compile(r"^\s*(?:" + "|".join(re.escape(w) for w in trans_words) + r")")
        if trans_words
        else None
    )
    bold_re = re.compile(r"\*\*[^*\n]{1,40}\*\*")
    straight_quote_zh_re = re.compile(r'"[^"\n]*[\u4e00-\u9fff][^"\n]*"')
    inline_header_re = re.compile(r"^\s*(?:[-*+•]|\d+[.)、])\s*\*\*[^*\n]{1,24}\*\*[：:]")
    num_pseudo_re = re.compile(r"^\s*\*\*\d+[.、]\s*[^*\n]{1,28}\*\*\s*$")

    lines = masked_text.splitlines()
    raw_lines = raw_text.splitlines()

    def _scan_consecutive(
        pat: re.Pattern[str],
        limit: int,
        rule_id: str,
        label: str,
        ref: str,
        action: str,
        keep_when: str,
    ) -> None:
        run_start: Optional[int] = None
        run_count = 0
        for idx, ln in enumerate(lines):
            if pat.match(ln):
                if run_start is None:
                    run_start = idx
                run_count += 1
            else:
                if run_count >= limit and run_start is not None:
                    hits.append(
                        Hit(
                            rule_id=rule_id,
                            category="style",
                            severity="review",
                            location=f"Line{run_start + 1}-{idx}",
                            match=f"{run_count} 行连续",
                            snippet=raw_lines[run_start].strip()[:60],
                            label=label,
                            ref=ref,
                            action=action,
                            keep_when=keep_when,
                        )
                    )
                run_start = None
                run_count = 0
        if run_count >= limit and run_start is not None:
            hits.append(
                Hit(
                    rule_id=rule_id,
                    category="style",
                    severity="review",
                    location=f"Line{run_start + 1}-{len(lines)}",
                    match=f"{run_count} 行连续",
                    snippet=raw_lines[run_start].strip()[:60],
                    label=label,
                    ref=ref,
                    action=action,
                    keep_when=keep_when,
                )
            )

    _scan_consecutive(
        inline_header_re,
        inline_list_limit,
        "STYLE-INLINE-LIST",
        "行内标题清单体（连续 ≥3 行）",
        "A3 / 4-B3 / ZH 4.3",
        "将本应连贯论证的清单体改回自然散文段落。",
        "确需枚举并列参数、配置项或操作步骤。",
    )
    _scan_consecutive(
        num_pseudo_re,
        num_frag_limit,
        "STYLE-NUM-FRAGMENT",
        "不成节的编号加粗碎段",
        "A3 / ZH 4.9",
        "合并过碎伪小节，或升格为有递进论证的正式小节。",
        "文档原版式规范要求此编号样式。",
    )

    for p in paragraphs:
        if p.kind in ("code", "frontmatter"):
            continue
        p_masked = masked_text[p.start : p.end]

        # 0. Academic section rule: abstract must not contain [n] citations or 图X/表X
        if track == "academic" and p.section == "abstract" and p.kind == "prose":
            abs_m = re.search(r"\[\d+(?:[,，\-–]\s*\d+)*\]|(?:附?图|附?表)\s*\d+", p_masked)
            if abs_m:
                hits.append(
                    Hit(
                        rule_id="ACAD-ABS-CITE-FIG",
                        category="academic",
                        severity="blocker",
                        location=f"P{p.index}",
                        match=abs_m.group(0),
                        snippet=_make_snippet(raw_text, p.start + abs_m.start(), p.start + abs_m.end()),
                        label="摘要夹带正文引文或图表编号",
                        ref="GB/T 6447 / zh-academic-style D7.1",
                        action="摘要应独立自明，删除正文引文键与图表编号，改为直接陈述方法与量化结果。",
                        keep_when="目标期刊模板显式允许在摘要中引用文献。",
                    )
                )

        # 1. Em-dash density per paragraph (skip blockquotes)
        if p.kind != "blockquote":
            emdashes = list(re.finditer(r"——", p_masked))
            if len(emdashes) >= emdash_limit:
                hits.append(
                    Hit(
                        rule_id="STYLE-EMDASH",
                        category="style",
                        severity="review",
                        location=f"P{p.index}",
                        match=f"—— ×{len(emdashes)}",
                        snippet=p.text.strip().replace("\n", " ")[:60]
                        + ("…" if len(p.text.strip()) > 60 else ""),
                        label=f"单段破折号超软阈值（{len(emdashes)} 处）",
                        ref="A3 / ZH 4.5 / A8 / EN 13.5 / L108",
                        action="每段尽量不超过 1 处，改用逗号、括号或分句；删插说前先核限制条件。",
                        keep_when="文学散文、对话中断或确有语气功能的插说。",
                    )
                )

        # 2. Transition word clustering (A0-4: never flags isolated single '此外')
        if trans_re is not None and p.kind == "prose":
            trans_matches = list(trans_re.finditer(p_masked))
            consec = 0
            max_consec = 0
            for s in p.sentences:
                s_masked = masked_text[s.start : s.end]
                if trans_start_re and trans_start_re.match(s_masked):
                    consec += 1
                    max_consec = max(max_consec, consec)
                else:
                    consec = 0
            if len(trans_matches) >= trans_para_limit or max_consec >= trans_consec_limit:
                found_words = "、".join(m.group(0) for m in trans_matches)
                hits.append(
                    Hit(
                        rule_id="CLUSTER-TRANSITION",
                        category="discourse",
                        severity="review",
                        location=f"P{p.index}",
                        match=found_words,
                        snippet=p.text.strip().replace("\n", " ")[:60]
                        + ("…" if len(p.text.strip()) > 60 else ""),
                        label="过渡词/机械序数单段堆叠或连句起首",
                        ref="A0-4 / A1 / ZH 2.6 / L063-L066",
                        action="检查论证是否同质堆砌；删去多余过渡词，直接续写或重建推进链。",
                        keep_when="确实存在严格操作步骤、时间重叠或依赖上一步推导。",
                    )
                )

        # 3. Bold spam inside prose paragraphs (exempt math theorem/lemma labels)
        if p.kind == "prose":
            bolds = [
                m for m in bold_re.finditer(p_masked) if not THEOREM_BOLD_RE.match(m.group(0))
            ]
            if len(bolds) >= bold_limit:
                hits.append(
                    Hit(
                        rule_id="STYLE-BOLD-DENSITY",
                        category="style",
                        severity="review",
                        location=f"P{p.index}",
                        match=f"**粗体** ×{len(bolds)}",
                        snippet=p.text.strip().replace("\n", " ")[:60]
                        + ("…" if len(p.text.strip()) > 60 else ""),
                        label=f"散文段内频繁局部加粗（{len(bolds)} 处）",
                        ref="A3 / 4-B2 / ZH 4.2",
                        action="学术正文与正式散文依靠主题句与逻辑顺序传达重心，清除高频划重点加粗。",
                        keep_when="术语定义表或明确要求加粗关键字段的操作手册。",
                    )
                )

        # 4. Straight ASCII quotes around Chinese prose
        for m in straight_quote_zh_re.finditer(p_masked):
            abs_s = p.start + m.start()
            abs_e = p.start + m.end()
            p_idx, s_idx, _, _ = locate_offset(abs_s, paragraphs)
            loc = f"P{p_idx}S{s_idx}" if s_idx > 0 else f"P{p_idx}"
            hits.append(
                Hit(
                    rule_id="STYLE-STRAIGHT-QUOTE",
                    category="style",
                    severity="review",
                    location=loc,
                    match=raw_text[abs_s:abs_e],
                    snippet=_make_snippet(raw_text, abs_s, abs_e),
                    label="中文正文混用半角直引号",
                    ref="A3 / 4-B6 / ZH 4.7 / GB/T 15834",
                    action="简体中文正文统一改用全角弯引号“”（或按原体例用「」）。",
                    keep_when="代码字符串、命令行参数或公式文本。",
                    in_quote=is_in_spans(abs_s, abs_e, direct_quote_spans),
                )
            )

        # 5. Cross-medium Markdown leakage
        if medium in ("plain", "latex", "word"):
            for m in re.finditer(r"\*\*[^*\n]{1,40}\*\*|^#{1,6}\s+\S+", p_masked, re.MULTILINE):
                abs_s = p.start + m.start()
                abs_e = p.start + m.end()
                p_idx, s_idx, _, _ = locate_offset(abs_s, paragraphs)
                loc = f"P{p_idx}S{s_idx}" if s_idx > 0 else f"P{p_idx}"
                hits.append(
                    Hit(
                        rule_id="A5-MD-LEAK",
                        category="artifact",
                        severity="blocker",
                        location=loc,
                        match=raw_text[abs_s:abs_e],
                        snippet=_make_snippet(raw_text, abs_s, abs_e),
                        label=f"非 Markdown 介质（{medium}）残留 Markdown 标记",
                        ref="A5 / 6-B1 / ZH 6.1",
                        action="按目标介质转换为对应格式或纯文本。",
                        keep_when="故意展示 Markdown 源码示例。",
                    )
                )

    # 6. Possible truncation check on last prose paragraph
    prose_paras = [p for p in paragraphs if p.kind == "prose"]
    if prose_paras:
        last_p = prose_paras[-1]
        tail = last_p.text.rstrip()
        if len(tail) >= 20 and not re.search(r"[。！？!?…」”》.;:)\]]$", tail):
            hits.append(
                Hit(
                    rule_id="STYLE-TRUNCATION",
                    category="style",
                    severity="advisory",
                    location=f"P{last_p.index}",
                    match=tail[-16:],
                    snippet="…" + tail[-36:],
                    label="末段缺少句末标点（疑似截断）",
                    ref="A8 / EN 13.6",
                    action="核查是否输出被截断或遗漏句末点号。",
                    keep_when="故意摘录的不完整片段或标题。",
                )
            )

    # 7. Bidirectional numeric citation check if References section exists
    ref_heading_re = re.compile(r"^(?:#{1,6}\s*)?(?:参考文献|References)\s*$", re.MULTILINE)
    ref_m = ref_heading_re.search(masked_text)
    if ref_m:
        body_part = masked_text[: ref_m.start()]
        ref_part = masked_text[ref_m.end() :]
        body_cites: set[int] = set()
        for cm in re.finditer(r"\[(\d+(?:\s*[-–,，]\s*\d+)*)\]", body_part):
            for tok in re.split(r"[,，]", cm.group(1)):
                tok = tok.strip()
                if re.match(r"^\d+\s*[-–]\s*\d+$", tok):
                    a, b = [int(x.strip()) for x in re.split(r"[-–]", tok)]
                    if 0 < a <= b <= a + 30:
                        body_cites.update(range(a, b + 1))
                elif tok.isdigit():
                    body_cites.add(int(tok))
        ref_entries: set[int] = set()
        for rm in re.finditer(r"^\s*\[(\d+)\]", ref_part, re.MULTILINE):
            ref_entries.add(int(rm.group(1)))

        if body_cites or ref_entries:
            uncited = sorted(ref_entries - body_cites)
            missing_ref = sorted(body_cites - ref_entries)
            if uncited:
                hits.append(
                    Hit(
                        rule_id="A6-UNCITED-REF",
                        category="citation",
                        severity="review",
                        location="参考文献",
                        match=", ".join(f"[{n}]" for n in uncited),
                        snippet="文末列出但正文未见实引编号",
                        label="文末参考文献正文未实引",
                        ref="A6 / EN 7.8",
                        action="核查是否为未实引条目，交由作者确认删补。",
                        keep_when="仅截取了全文部分章节进行校订。",
                    )
                )
            if missing_ref:
                hits.append(
                    Hit(
                        rule_id="A6-MISSING-REF",
                        category="citation",
                        severity="review",
                        location="正文引用",
                        match=", ".join(f"[{n}]" for n in missing_ref),
                        snippet="正文出现引用编号但文末参考文献表缺失",
                        label="正文引用编号在文末缺失",
                        ref="A6 / EN 7.8",
                        action="核查参考文献表是否漏录或编号错位。",
                        keep_when="仅附带了部分参考文献条目。",
                    )
                )

    return hits


def _safe_cv(vals: List[int]) -> float:
    if len(vals) < 2:
        return 0.0
    m = statistics.fmean(vals)
    if m <= 0:
        return 0.0
    return statistics.stdev(vals) / m


def _run_stylometrics(
    raw_text: str,
    masked_text: str,
    paragraphs: List[Paragraph],
    scare_quote_spans: List[Tuple[int, int]],
    cfg: Dict[str, Any],
    track: str,
) -> Tuple[Dict[str, Any], List[Hit]]:
    """Compute length-gated stylometric metrics; all emitted alerts are strictly advisory."""
    hits: List[Hit] = []
    prose_paras = [p for p in paragraphs if p.kind == "prose"]

    sent_lens: List[int] = []
    clause_lens: List[int] = []
    para_lens: List[int] = []
    para_sent_counts: List[int] = []
    prose_text_parts: List[str] = []

    connective_head_re = re.compile(
        r"^\s*(?:此外|同时|另外|不仅如此|除此之外|与此同时|进一步地|值得一提的是|值得注意的是|"
        r"因此|因而|由此可见|综上所述|总而言之|归根结底|总体而言|然而|不过|尽管如此|相反|"
        r"首先|其次|再次|最后|换言之)"
    )
    conn_hits: List[str] = []

    for p in prose_paras:
        p_m = masked_text[p.start : p.end]
        p_toks = count_micro_tokens(p_m)
        prose_text_parts.append(p_m)
        if p_toks >= 40:
            para_lens.append(p_toks)
            para_sent_counts.append(len(p.sentences))
        for s in p.sentences:
            s_m = masked_text[s.start : s.end]
            toks = count_micro_tokens(s_m)
            if toks >= 2:
                sent_lens.append(toks)
            cm = connective_head_re.match(s_m)
            if cm:
                conn_hits.append(cm.group(0).strip())
            for cl in CLAUSE_SPLIT_RE.split(s_m):
                ct = count_micro_tokens(cl)
                if ct >= 2:
                    clause_lens.append(ct)

    prose_all = "\n".join(prose_text_parts)
    total_prose_tokens = count_micro_tokens(prose_all)

    sent_cv = round(_safe_cv(sent_lens), 3) if len(sent_lens) >= 2 else None
    clause_cv = round(_safe_cv(clause_lens), 3) if len(clause_lens) >= 2 else None
    burstiness = (
        round((sent_cv - 1.0) / (sent_cv + 1.0), 3)
        if sent_cv is not None and (sent_cv + 1.0) > 0
        else None
    )
    para_cv = round(_safe_cv(para_lens), 3) if len(para_lens) >= 2 else None
    sicr = round(len(conn_hits) / len(sent_lens), 3) if sent_lens else 0.0
    scare_density = (
        round(len(scare_quote_spans) * 1000.0 / total_prose_tokens, 2)
        if total_prose_tokens > 0
        else 0.0
    )

    # 1. Burstiness / sentence length uniformity
    if (
        len(sent_lens) >= cfg.get("min_sentences_burstiness", 12)
        and total_prose_tokens >= cfg.get("min_tokens_burstiness", 350)
        and sent_cv is not None
        and clause_cv is not None
    ):
        s_th = cfg.get("sent_cv_threshold", {}).get(track, 0.30)
        c_th = cfg.get("clause_cv_threshold", {}).get(track, 0.32)
        if sent_cv < s_th and clause_cv < c_th:
            hits.append(
                Hit(
                    rule_id="STAT-SENT-BURST",
                    category="stats",
                    severity="advisory",
                    location="全文",
                    match=f"句长CV={sent_cv}, 小句CV={clause_cv}, B={burstiness}",
                    snippet=f"基于 {len(sent_lens)} 个散文句 / {total_prose_tokens} 微元",
                    label="句长与小句节拍高度均质（低突发性）",
                    ref="A0-2 / Stylometrics",
                    action="核查是否存在流水线造句，适当调整长短句疏密；切忌机械插短句。",
                    keep_when="法条契约、实验参数逐条报数段或标准化规范说明。",
                )
            )

    # 2. Paragraph length symmetry
    if (
        len(para_lens) >= cfg.get("min_prose_paras_symmetry", 4)
        and total_prose_tokens >= cfg.get("min_tokens_symmetry", 500)
        and para_cv is not None
        and para_cv < cfg.get("para_cv_threshold", 0.20)
    ):
        sent_range = max(para_sent_counts) - min(para_sent_counts)
        if sent_range <= 1:
            hits.append(
                Hit(
                    rule_id="STAT-PARA-SYMMETRY",
                    category="stats",
                    severity="advisory",
                    location="全文",
                    match=f"段长CV={para_cv}, 句数极差={sent_range}",
                    snippet=f"基于 {len(para_lens)} 个散文段",
                    label="散文段落长度过度对称（豆腐块节奏）",
                    ref="A1 / ZH 2.6 / Stylometrics",
                    action="核查各段是否存在凑字数扩写或同质重复，按信息详略自然分配篇幅。",
                    keep_when="结构化摘要、并列案例卡或规格分栏。",
                )
            )

    # 3. Document-wide sentence-initial connective ratio (SICR)
    if len(sent_lens) >= cfg.get("min_sentences_connective", 12):
        sicr_th = cfg.get("sicr_threshold", {}).get(track, 0.30)
        unique_conn = len(set(conn_hits))
        if sicr >= sicr_th or (len(conn_hits) >= 6 and unique_conn <= 3):
            hits.append(
                Hit(
                    rule_id="STAT-CONNECTIVE-DENSE",
                    category="stats",
                    severity="advisory",
                    location="全文",
                    match=f"句首连接词率={sicr:.0%} ({len(conn_hits)}/{len(sent_lens)}, 词形={unique_conn})",
                    snippet="高频句首路标：" + "、".join(sorted(set(conn_hits))[:6]),
                    label="全篇句首显性连接词密度偏高或词形单一",
                    ref="A0-4 / Stylometrics",
                    action="删去可凭语序自然意合的显性连接词，避免逐句挂路标。",
                    keep_when="严密顺序步骤或强因果推导链。",
                )
            )

    # 4. Short metaphor/scare quotes density
    if (
        total_prose_tokens >= cfg.get("min_tokens_scare_quotes", 400)
        and scare_density >= cfg.get("scare_quotes_per_kchars", 5.0)
    ):
        examples = [raw_text[s:e] for s, e in scare_quote_spans[:5]]
        hits.append(
            Hit(
                rule_id="STAT-SCARE-QUOTES",
                category="stats",
                severity="advisory",
                location="全文",
                match=f"短概念引号 {len(scare_quote_spans)} 处（{scare_density}/千字）",
                snippet="示例：" + " ".join(examples),
                label="日常词/隐喻词“伪概念双引号”偏密",
                ref="A3 / L110 / Stylometrics",
                action="删去非必要的免责式引号，直接用准确概念词（反讽或专有原话保留）。",
                keep_when="术语首次定义、反讽修辞或直接引语。",
            )
        )

    # 5. Elegant variation probe (150-char sliding window hitting >=3 synonyms in same abstract cluster)
    if total_prose_tokens >= cfg.get("min_tokens_elegant_var", 300):
        win_len = cfg.get("elegant_var_window_chars", 150)
        min_dist = cfg.get("elegant_var_min_distinct", 3)
        for cluster in cfg.get("elegant_var_clusters", []):
            pat = re.compile("|".join(re.escape(w) for w in cluster))
            occ = [(m.start(), m.group(0)) for m in pat.finditer(prose_all)]
            left = 0
            found_set: Optional[List[str]] = None
            for right in range(len(occ)):
                while occ[right][0] - occ[left][0] > win_len:
                    left += 1
                distinct = sorted({w for _, w in occ[left : right + 1]})
                if len(distinct) >= min_dist:
                    found_set = distinct
                    break
            if found_set:
                hits.append(
                    Hit(
                        rule_id="STAT-ELEGANT-VAR",
                        category="stats",
                        severity="advisory",
                        location="全文",
                        match=" / ".join(found_set),
                        snippet=f"{win_len} 字窗口内出现 {len(found_set)} 个同义变体",
                        label="疑似优雅变体（近义抽象词频繁轮换）",
                        ref="A8 / EN 13.8 / zh-academic-style D5",
                        action="核查是否指代同一概念；学术与技术文档中同一核心对象应锁定单一术语。",
                        keep_when="文中明确区分为不同层级的独立概念。",
                    )
                )

    # 6. CJK-Latin Pangu spacing consistency (only flags wild inconsistency, never forces one style)
    # Exclude consecutive spaces created by span masking by scanning raw segments outside masked holes
    spaced = len(
        re.findall(
            r"[\u4e00-\u9fff] [A-Za-z0-9]|[A-Za-z0-9] [\u4e00-\u9fff]",
            masked_text,
        )
    )
    unspaced = len(
        re.findall(
            r"[\u4e00-\u9fff][A-Za-z0-9]|[A-Za-z0-9][\u4e00-\u9fff]",
            masked_text,
        )
    )
    total_b = spaced + unspaced
    lo, hi = cfg.get("cjk_latin_mixed_range", [0.20, 0.80])
    spacing_ratio = round(spaced / total_b, 3) if total_b > 0 else None
    if total_b >= cfg.get("cjk_latin_min_boundaries", 10) and spacing_ratio is not None:
        if lo <= spacing_ratio <= hi:
            hits.append(
                Hit(
                    rule_id="STAT-SPACING-MIX",
                    category="stats",
                    severity="advisory",
                    location="全文",
                    match=f"留白率={spacing_ratio:.0%} ({spaced}/{total_b})",
                    snippet="同篇中英混排空格体例摇摆（部分加空、部分紧贴）",
                    label="中英混排盘古之白体例不一致",
                    ref="Translationese / GB/T 15834",
                    action="按目标体例统一全篇中英交界是否留空（尊重全加或全不加，只消摇摆）。",
                    keep_when="引文原貌或专有产品名内部格式。",
                )
            )

    metrics = {
        "prose_tokens": total_prose_tokens,
        "prose_paragraphs": len(prose_paras),
        "prose_sentences": len(sent_lens),
        "sent_cv": sent_cv,
        "clause_cv": clause_cv,
        "burstiness": burstiness,
        "para_cv": para_cv,
        "sicr": sicr,
        "scare_quotes": len(scare_quote_spans),
        "cjk_latin_spacing_ratio": spacing_ratio,
    }
    return metrics, hits


def _build_load_hints(hits: List[Hit], track: str) -> List[str]:
    hints: List[str] = ["references/rewrite-protocol-and-guardrails.md"]
    cats = {h.category for h in hits}
    if cats & {"lexicon", "verb_weak", "genre"}:
        hints.append("references/lexicon.md")
    if cats & {"rhetoric", "syntax", "discourse", "translationese"}:
        hints.append("references/zh-deai-catalog.md")
    if cats & {"artifact", "citation", "style"}:
        hints.append("references/wikipedia-signs-en-zh.md")
    if track == "academic":
        hints.append("../zh-academic-style/SKILL.md")
    return hints


def scan_text(
    text: str,
    rules_data: Dict[str, Any],
    track: str = "auto",
    medium: str = "markdown",
    include_advisory: bool = True,
    whitelist_terms: Optional[List[str]] = None,
    whitelist_regexes: Optional[List[re.Pattern[str]]] = None,
    disabled_rules: Optional[set[str]] = None,
) -> Dict[str, Any]:
    masked = mask_protected_spans(text)
    resolved_track = infer_track(text, masked) if track == "auto" else track
    paragraphs = split_paragraphs(text, masked)
    direct_quote_spans, scare_quote_spans = find_direct_quote_spans(text, masked)

    # Build custom ignore spans from --whitelist
    custom_ignore_spans: List[Tuple[int, int]] = []
    if whitelist_terms:
        pat = re.compile("|".join(re.escape(t) for t in sorted(whitelist_terms, key=len, reverse=True)))
        custom_ignore_spans.extend((m.start(), m.end()) for m in pat.finditer(text))
    if whitelist_regexes:
        for rx in whitelist_regexes:
            custom_ignore_spans.extend((m.start(), m.end()) for m in rx.finditer(text))

    _, line_ignores = _collect_inline_ignores(text)
    disabled = set(disabled_rules or ())

    hits, suppressed = _run_regex_rules(
        text,
        masked,
        paragraphs,
        direct_quote_spans,
        rules_data.get("rules", []),
        resolved_track,
        custom_ignore_spans,
        disabled,
        line_ignores,
    )
    hits = _apply_escalations(hits, paragraphs, rules_data.get("cluster_thresholds", {}))
    hits.extend(
        _run_structural_checks(
            text,
            masked,
            paragraphs,
            direct_quote_spans,
            rules_data.get("cluster_thresholds", {}),
            resolved_track,
            medium,
        )
    )
    metrics, stat_hits = _run_stylometrics(
        text,
        masked,
        paragraphs,
        scare_quote_spans,
        rules_data.get("stylometrics", {}),
        resolved_track,
    )
    hits.extend(stat_hits)

    if not include_advisory:
        hits = [h for h in hits if h.severity != "advisory"]

    def _loc_key(loc: str) -> Tuple[int, int, str]:
        m = re.match(r"P(\d+)(?:S(\d+))?", loc)
        if m:
            return (int(m.group(1)), int(m.group(2) or 0), loc)
        return (999999, 0, loc)

    hits.sort(key=lambda h: (SEVERITY_ORDER.get(h.severity, 9), _loc_key(h.location), h.rule_id))

    counts = Counter(h.severity for h in hits)
    total_sentences = sum(len(p.sentences) for p in paragraphs)
    emdash_total = len(re.findall(r"——", masked))

    return {
        "track": resolved_track,
        "medium": medium,
        "stats": {
            "chars": len(text),
            "paragraphs": len(paragraphs),
            "sentences": total_sentences,
            "emdash_total": emdash_total,
            "blocker": counts.get("blocker", 0),
            "review": counts.get("review", 0),
            "advisory": counts.get("advisory", 0),
            "suppressed": suppressed,
            "total_hits": len(hits),
        },
        "metrics": metrics,
        "load_hints": _build_load_hints(hits, resolved_track),
        "hits": [asdict(h) for h in hits],
    }


def format_markdown(result: Dict[str, Any]) -> str:
    st = result["stats"]
    mt = result["metrics"]
    lines = [
        "# zh-deai-language 规则预检报告（v2）",
        "",
        f"- 轨道：`{result['track']}` ｜ 介质：`{result['medium']}`",
        f"- 规模：{st['paragraphs']} 段 / {st['sentences']} 句 / {st['chars']} 字符 ｜ 散文微元：{mt['prose_tokens']} ｜ 全文破折号：{st['emdash_total']} 处",
        f"- 命中统计：**blocker {st['blocker']}** ｜ **review {st['review']}** ｜ **advisory {st['advisory']}**（合计 {st['total_hits']}，白名单/忽略豁免 {st['suppressed']}）",
        f"- 风格指标（参考）：句长CV=`{mt['sent_cv']}` ｜ 小句CV=`{mt['clause_cv']}` ｜ 段长CV=`{mt['para_cv']}` ｜ 句首连接词率=`{mt['sicr']:.0%}` ｜ 短概念引号=`{mt['scare_quotes']}`",
        "",
        "> 提示：命中仅定位候选与边界，严禁机械替换；标 `[引语内]` 的内容须先核是否为直接引语（默认已降级不阻断）。",
        "",
    ]

    if not result["hits"]:
        lines.append("未命中任何规则项（仍须结合语境检查论证推进、因果越界与事实准确度）。")
        return "\n".join(lines)

    for sev, title in (
        ("blocker", "## Blocker（零容忍残留/硬格式/安全问题）"),
        ("review", "## Review（高信号候选，须结合语境与保留边界裁决）"),
        ("advisory", "## Advisory（弱提示/引语内降级/统计信号，按需复核）"),
    ):
        group = [h for h in result["hits"] if h["severity"] == sev]
        if not group:
            continue
        lines.append(title)
        lines.append("")
        lines.append("| 位置 | 规则 | 命中 | 片段 | 依据 | 处置方向 | 保留边界 |")
        lines.append("|---|---|---|---|---|---|---|")
        for h in group:
            q_tag = " `[引语内]`" if h["in_quote"] else ""
            also = f" (+{','.join(h['also_matched'])})" if h.get("also_matched") else ""
            esc = lambda s: str(s).replace("|", "\\|").replace("\n", " ")
            lines.append(
                f"| {esc(h['location'])} | `{esc(h['rule_id'])}{esc(also)}` | {esc(h['match'])}{q_tag} "
                f"| {esc(h['snippet'])} | {esc(h['ref'])} | {esc(h['action'])} | {esc(h['keep_when'])} |"
            )
        lines.append("")

    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Pre-scan Chinese text with zh-deai-language v2 structured rules and stylometrics."
    )
    parser.add_argument("input", help="Path to text/markdown file, or '-' for stdin.")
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
        "--whitelist",
        type=Path,
        action="append",
        default=[],
        help="Optional custom whitelist file (term:/re:/rule: lines). Repeatable.",
    )
    parser.add_argument(
        "--quiet-advisory",
        action="store_true",
        help="Omit advisory-level hits.",
    )
    parser.add_argument(
        "--fail-on-blocker",
        action="store_true",
        help="Exit with code 2 if any blocker hit is found.",
    )
    args = parser.parse_args()

    if args.input == "-":
        text = sys.stdin.read()
    else:
        text = Path(args.input).read_text(encoding="utf-8")

    rules_data = load_rules(args.rules)
    wl_terms, wl_regexes, disabled = load_custom_whitelist(args.whitelist)
    result = scan_text(
        text,
        rules_data,
        track=args.track,
        medium=args.medium,
        include_advisory=not args.quiet_advisory,
        whitelist_terms=wl_terms,
        whitelist_regexes=wl_regexes,
        disabled_rules=disabled,
    )

    if args.format == "json":
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print(format_markdown(result))

    if args.fail_on_blocker and result["stats"]["blocker"] > 0:
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
