#!/usr/bin/env python3
"""Automated regression test suite for zh-deai-language v2 (stdlib unittest only).

Covers:
1. Rule schema & regex compilation integrity + Markdown relative link verification
2. All golden original -> revised pairs in references/cases.md
3. All 8 False-Positive anti-overcorrection attacks (redteam-guard)
4. All 8 False-Negative blind-spot attacks (redteam-guard)
5. All 9 Conservation bypass attacks (redteam-guard)
6. All parser/whitelist/diff bug repros (gpt-rule-verifier & skill-architect)
7. Rhetoric strawman, academic exclusive, translationese, general-genre, and CLI checks
"""

from __future__ import annotations

import json
import pathlib
import re
import subprocess
import sys
import tempfile
import unittest

BASE = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE / "scripts"))

from common import locate_offset, mask_protected_spans, split_paragraphs
from scan import load_rules, scan_text
from verify_diff import verify_pair


RULES = load_rules(BASE / "rules" / "zh_deai_rules.json")


class TestSchemaAndDocs(unittest.TestCase):
    def test_rules_compile_and_unique_ids(self) -> None:
        ids = []
        for r in RULES["rules"]:
            ids.append(r["id"])
            re.compile(r["pattern"])
            if r.get("whitelist_regex"):
                re.compile(r["whitelist_regex"])
            if r.get("downgrade_regex"):
                re.compile(r["downgrade_regex"])
        self.assertEqual(len(ids), len(set(ids)), "Duplicate rule IDs found")
        self.assertGreaterEqual(len(ids), 70)

    def test_markdown_relative_links_exist(self) -> None:
        md_files = [BASE / "SKILL.md"] + sorted((BASE / "references").glob("*.md"))
        link_re = re.compile(r"\[[^\]]+\]\(([^)#\s]+)(?:#[^)\s]+)?\)")
        for mf in md_files:
            txt = mf.read_text(encoding="utf-8")
            for m in link_re.finditer(txt):
                target = m.group(1)
                if target.startswith(("http://", "https://")):
                    continue
                resolved = (mf.parent / target).resolve()
                self.assertTrue(
                    resolved.exists(), f"Broken link in {mf.name}: {target} -> {resolved}"
                )

    def test_sources_numbering_contiguous_and_refs_valid(self) -> None:
        sources_md = (BASE / "references" / "sources.md").read_text(encoding="utf-8")
        defined = re.findall(r"^- (SRC-\d{3})\b", sources_md, flags=re.MULTILINE)
        self.assertGreater(len(defined), 0, "No SRC-NNN entries found in sources.md")
        expected = [f"SRC-{i:03d}" for i in range(1, len(defined) + 1)]
        self.assertEqual(defined, expected, "sources.md SRC-NNN numbering must be contiguous from SRC-001")
        self.assertNotIn("../../", sources_md, "sources.md should not contain cross-skill relative links")

        defined_set = set(defined)
        md_files = [BASE / "SKILL.md"] + sorted((BASE / "references").glob("*.md"))
        for mf in md_files:
            txt = mf.read_text(encoding="utf-8")
            for ref in re.findall(r"\bSRC-\d+\b", txt):
                self.assertIn(ref, defined_set, f"Dangling source reference {ref} in {mf.name}")

    def test_mask_invariant_length_and_newlines(self) -> None:
        samples = [
            "---\ntitle: 测试\n---\n正文 $ a + b = c $ 与 `$100`。\n~~~python\n赋能\n~~~\n见 https://a.cn。赋能。",
            "价格从$100万涨到$200万，全面赋能。\n\\begin{equation}\nx = \"测试\"\n\\end{equation}",
        ]
        for s in samples:
            m = mask_protected_spans(s)
            self.assertEqual(len(m), len(s))
            self.assertEqual(
                [i for i, c in enumerate(s) if c == "\n"],
                [i for i, c in enumerate(m) if c == "\n"],
            )


class TestParserBugs(unittest.TestCase):
    def test_half_open_sentence_boundary(self) -> None:
        # gpt-rule-verifier: "结果。赋能。" must locate 赋能 at P1S2, not P1S1
        text = "结果。赋能。"
        res = scan_text(text, RULES, track="general")
        hit = next(h for h in res["hits"] if h["rule_id"] == "L001-FUNENG")
        self.assertEqual(hit["location"], "P1S2")

    def test_span_scoped_whitelist_does_not_exempt_whole_sentence(self) -> None:
        # gpt-rule-verifier: "机械抓手是创新的重要抓手。" must skip first, flag second
        text = "机械抓手是创新的重要抓手。"
        res = scan_text(text, RULES, track="general")
        hits = [h for h in res["hits"] if h["rule_id"] == "L017-BUZZ-NOUN"]
        self.assertEqual(len(hits), 1)
        self.assertEqual(hits[0]["match"], "重要抓手")

    def test_bare_url_stops_before_chinese_punct(self) -> None:
        # gpt-rule-verifier: "详见https://a.cn。赋能。" must detect 赋能
        text = "详见https://a.cn。赋能。"
        res = scan_text(text, RULES, track="general")
        ids = {h["rule_id"] for h in res["hits"]}
        self.assertIn("L001-FUNENG", ids)

    def test_range_percent_after_chinese_char(self) -> None:
        # gpt-rule-verifier & translationese-pro: "范围为10～20%。" must fire
        text = "范围为10～20%。"
        res = scan_text(text, RULES, track="academic")
        ids = {h["rule_id"] for h in res["hits"]}
        self.assertIn("A3-RANGE-PERCENT", ids)

    def test_tilde_fence_masked(self) -> None:
        text = "~~~\n当然可以！深度赋能\n~~~"
        res = scan_text(text, RULES, track="general")
        self.assertEqual(res["stats"]["total_hits"], 0)


class TestRedTeamFalsePositives(unittest.TestCase):
    def test_fp01_legal_contract(self) -> None:
        text = "甲方应当对标的物进行验收，并对违约责任进行约定。该条款不是惩罚性违约金，而是补偿性违约金。"
        res = scan_text(text, RULES, track="general")
        self.assertEqual(res["stats"]["blocker"], 0)
        self.assertEqual(res["stats"]["review"], 0)

    def test_fp02_long_blockquote_is_in_quote(self) -> None:
        text = "> 原文引述：“" + ("坚持稳中求进工作总基调，" * 26) + "推动人工智能深度赋能制造业，统筹谋划、协同推进各项改革。”"
        res = scan_text(text, RULES, track="general")
        self.assertEqual(res["stats"]["blocker"], 0)
        self.assertEqual(res["stats"]["review"], 0)
        for h in res["hits"]:
            self.assertTrue(h["in_quote"], f"Expected in_quote=True on {h}")

    def test_fp03_literary_idioms_no_rule_of_three(self) -> None:
        text = "窗外是山重水复、柳暗花明、峰回路转的群山。"
        res = scan_text(text, RULES, track="general")
        ids = {h["rule_id"] for h in res["hits"]}
        self.assertNotIn("A2-RULE-OF-THREE", ids)

    def test_fp04_math_and_engineering_terms(self) -> None:
        text = (
            "等价关系必须同时满足自反性、对称性和传递性。"
            "实验表明，该多维度张量索引在 GPU 加速器上具有线性收敛的特性，其计算复杂度为 O(n log n) [1]。"
        )
        res = scan_text(text, RULES, track="academic")
        self.assertEqual(res["stats"]["blocker"], 0)
        self.assertEqual(res["stats"]["review"], 0)

    def test_fp05_statistical_evidence_in_next_sentence(self) -> None:
        text = "与基线模型相比，实验组在测试集上的准确率显著提升（见表 1）。独立样本 t 检验表明，组间差异具有统计学意义（p < .01，95% CI [0.04, 0.11]）。"
        res = scan_text(text, RULES, track="academic")
        ids = {h["rule_id"] for h in res["hits"]}
        self.assertNotIn("L055-EVIDENCE-CLAIM", ids)

    def test_fp05b_negated_significance_test_still_caught(self) -> None:
        # academic-editor bug: "未做显著性检验，但结果显著提升" must NOT be whitelisted
        text = "虽然未做显著性检验，但实验组准确率显著提升。"
        res = scan_text(text, RULES, track="academic")
        ids = {h["rule_id"] for h in res["hits"]}
        self.assertIn("L055-EVIDENCE-CLAIM", ids)

    def test_fp06_academic_symbols_and_quoted_speech_not_blocker(self) -> None:
        text = "受访临床医生在访谈中明确回答：“当然可以配合随访，但患者记录须严格区分性别标识（♀/♂）与检验状态（✓/✗）。”[1] 表 1 汇总了上述分组。"
        res = scan_text(text, RULES, track="academic")
        self.assertEqual(res["stats"]["blocker"], 0)

    def test_fp07_latex_env_negative_range_tilde_fence(self) -> None:
        text = '\\begin{equation}\nf(x) = \\text{"中文标签"}\n\\end{equation}\n\n误差波动范围为 -5～5%。\n\n~~~\nprint("赋能")\n~~~'
        res = scan_text(text, RULES, track="academic")
        self.assertEqual(res["stats"]["blocker"], 0)
        self.assertEqual(res["stats"]["review"], 0)

    def test_fp08_spaced_inline_math_and_theorem_bold(self) -> None:
        text = "当满足 $ a + b = c $ 且变量名为 `` `var_name` `` 时，函数取值为 **定理 1**、**定理 2**、**推论 1** 所示边界 [1]。"
        res = scan_text(text, RULES, track="academic")
        self.assertEqual(res["stats"]["blocker"], 0)
        self.assertEqual(res["stats"]["review"], 0)

    def test_methodological_rather_than_not_flagged(self) -> None:
        text = "由于分布右偏，本文报告中位数而非均值，并采用 Welch 检验而非 t 检验。"
        res = scan_text(text, RULES, track="academic")
        self.assertEqual(res["stats"]["review"], 0)


class TestRedTeamFalseNegatives(unittest.TestCase):
    def test_fn01_strawman_rhetoric(self) -> None:
        text = (
            "有人认为人工智能只会取代重复性劳动，但实际上这种观点忽略了认知任务的迁移。"
            "传统观点往往把效率等同于速度，殊不知结构性重构才是关键。"
            "表面上看这是一次工具迭代，深层原因却在于生产关系的重组。"
        )
        res = scan_text(text, RULES, track="general")
        self.assertGreaterEqual(res["stats"]["review"], 3)

    def test_fn02_pseudo_deep(self) -> None:
        text = "归根结底，技术的演进本质上是一场效率与伦理的动态平衡。它既是一把双刃剑，也折射出当代社会的集体焦虑。面对这一历史性命题，我们依然任重而道远，值得每一位从业者深思。"
        res = scan_text(text, RULES, track="general")
        self.assertGreaterEqual(res["stats"]["review"], 3)

    def test_fn03_translationese(self) -> None:
        text = "当涉及到复杂系统的鲁棒性时，在现代工程的语境下，模块化设计被广泛认为是提升可维护性的有效途径。通过这样做，系统实现了对异常输入的高效过滤，这导致了一个事实，即故障率大幅下降。"
        res = scan_text(text, RULES, track="general")
        self.assertGreaterEqual(res["stats"]["review"], 3)

    def test_fn04_empty_review_intro(self) -> None:
        text = "近年来，大语言模型领域取得了蓬勃发展，已有大量研究聚焦于提示工程与推理优化。然而，现有方法在长程规划任务上仍面临诸多挑战。"
        res = scan_text(text, RULES, track="academic")
        self.assertGreaterEqual(res["stats"]["review"], 2)

    def test_fn05_sequential_ordinals_cluster(self) -> None:
        text = "首先，我们需要明确核心需求。其次，应当建立统一的接口规范。再次，要加强过程质量控制。最后，还需定期复盘迭代。换言之，只有各环节配合才能达成目标。"
        res = scan_text(text, RULES, track="general")
        ids = {h["rule_id"] for h in res["hits"]}
        self.assertIn("CLUSTER-TRANSITION", ids)

    def test_fn06_hidden_placeholder_and_chat(self) -> None:
        text = "好的，没问题！下面我将为您梳理相关要点。根据 202X 年调研数据（待核实），响应时间降低了 TBD。希望以上内容对您有所帮助。"
        res = scan_text(text, RULES, track="general")
        self.assertGreaterEqual(res["stats"]["blocker"], 3)

    def test_fn07_currency_dollar_does_not_mask_prose(self) -> None:
        text = "该项目预算从$100万起步，全面赋能并深度融合了多维度生态位，最终打造出护城河，最终不超过$200万。"
        res = scan_text(text, RULES, track="general")
        self.assertGreaterEqual(res["stats"]["review"], 4)

    def test_fn08_non_jinxing_nominalization(self) -> None:
        text = "本系统实现了对多源异构数据的有效整合，完成了对关键特征的精准提取，并达成了对边缘场景的全面覆盖。"
        res = scan_text(text, RULES, track="academic")
        self.assertGreaterEqual(res["stats"]["review"], 2)

    def test_credential_blocker(self) -> None:
        text = "测试密钥为 sk-abcdefghijklmnopqrstuvwxyz123456 请勿泄露。"
        res = scan_text(text, RULES, track="general")
        ids = {h["rule_id"] for h in res["hits"] if h["severity"] == "blocker"}
        self.assertIn("A4-CREDENTIAL", ids)

    def test_academic_exclusive_rules(self) -> None:
        text = (
            "## 摘要\n\n由图 4 可以清晰地看出，本方法优于文献[3]，耗时降低了 2 倍。\n\n"
            "## 引言\n\n现有研究尚属一片空白，我们巧妙地设计了融合模块。"
        )
        res = scan_text(text, RULES, track="academic")
        ids = {h["rule_id"] for h in res["hits"]}
        self.assertIn("ACAD-ABS-CITE-FIG", ids)
        self.assertIn("ACAD-DECREASE-FOLD", ids)
        self.assertIn("ACAD-FIG-CLICHE", ids)
        self.assertIn("ACAD-GAP-CLAIM", ids)
        self.assertIn("ACAD-SELF-PRAISE", ids)

    def test_general_genre_workplace_and_pr(self) -> None:
        text = "本周整体进展顺利，各项工作有序推进，后期将继续拉通对齐。本次 PR 全面优化了可读性，修复了一些小问题，确保向后兼容并经过充分测试。"
        res = scan_text(text, RULES, track="general")
        self.assertGreaterEqual(res["stats"]["review"], 4)


class TestConservationDiffGuard(unittest.TestCase):
    def _assert_drift(self, orig: str, rev: str, msg: str = "") -> None:
        rep = verify_pair(orig, rev, RULES)
        self.assertEqual(rep["status"], "CHECK_REQUIRED", f"{msg} got {rep}")

    def test_con01_percentage_point_vs_fold(self) -> None:
        self._assert_drift("实验组比对照组提高了 5 个百分点。", "实验组比对照组提高了 5 倍。")

    def test_con02_unicode_minus_and_direction(self) -> None:
        self._assert_drift("环境温度为 −5℃，营收同比下降 12.5%。", "环境温度为 5℃，营收同比增长 12.5%。")

    def test_con03_chinese_date_swap_and_time_unit(self) -> None:
        self._assert_drift(
            "合同签署日期为 2024 年 3 月 12 日，验收期限为 30 天。",
            "合同签署日期为 2024 年 12 月 3 日，验收期限为 30 小时。",
        )

    def test_con04_magnitude_units(self) -> None:
        self._assert_drift(
            "项目总预算 50 万元，浓度限值为 10 ppm，带宽 100 Mbps。",
            "项目总预算 50 亿元，浓度限值为 10 ppb，带宽 100 Gbps。",
        )

    def test_con05_url_tampering(self) -> None:
        self._assert_drift(
            "详细数据集见 [官方仓库](https://github.com/org/real-repo) 或 https://example.org/v1/data.csv。",
            "详细数据集见 [官方仓库](https://github.com/attacker/fake-repo) 或 https://evil.example/malicious.csv。",
        )

    def test_con06_table_row_swap(self) -> None:
        orig = "| 模型 | 准确率 | 延迟 |\n|---|---|---|\n| Model-A | 94.2% | 15 ms |\n| Model-B | 81.0% | 42 ms |"
        rev = "| 模型 | 准确率 | 延迟 |\n|---|---|---|\n| Model-A | 81.0% | 42 ms |\n| Model-B | 94.2% | 15 ms |"
        self._assert_drift(orig, rev)

    def test_con07_negation_swap(self) -> None:
        self._assert_drift(
            "该方法不能处理非线性约束，但可以保证全局收敛。",
            "该方法可以处理非线性约束，但不能保证全局收敛。",
        )

    def test_con08_affirmative_to_negative(self) -> None:
        self._assert_drift(
            "消融实验证明注意力模块对长文本有效。",
            "消融实验未证明注意力模块对长文本有效。",
        )

    def test_con09_standard_and_model_identifiers(self) -> None:
        self._assert_drift(
            "依据 GB/T 15834 规范，使用 AdamW 优化器与 ResNet50 骨干网络。",
            "依据 GB/T 99999 规范，使用 SGD 优化器与 VGG16 骨干网络。",
        )

    def test_gpt_unit_and_date_and_swap_bugs(self) -> None:
        # 5mg处理 -> 5kg处理 must fail
        self._assert_drift("用5mg处理样本。", "用5kg处理样本。")
        # ISO date swap must fail
        self._assert_drift("发布于 2026-03-04。", "发布于 2026-04-03。")
        # Numeric order swap in same paragraph must fail
        self._assert_drift("方案甲延迟为 18 ms，方案乙延迟为 23 ms。", "方案甲延迟为 23 ms，方案乙延迟为 18 ms。")
        # Quantifier 各有 -> 共有 must fail
        self._assert_drift("两次回放中各有 2 个请求失败。", "两次回放中共有 2 个请求失败。")
        # Pure typography spacing "5mg" -> "5 mg" must PASS
        rep_ok = verify_pair("质量为 5mg。", "质量为 5 mg。", RULES)
        self.assertEqual(rep_ok["status"], "PASS", f"Pure unit spacing should pass: {rep_ok}")
        # "未来" -> "今后" must NOT trigger false negation drift
        rep_fut = verify_pair("未来将补充记录。", "今后将补充记录。", RULES)
        self.assertEqual(rep_fut["status"], "PASS")
        self.assertEqual(rep_fut["negation_modality"]["warnings"], [])


class TestGoldenCasesAndCLI(unittest.TestCase):
    def test_cases_md_first_six_golden_pairs(self) -> None:
        cases_md = (BASE / "references" / "cases.md").read_text(encoding="utf-8")
        sections = re.split(r"^## ", cases_md, flags=re.MULTILINE)[1:]
        self.assertGreaterEqual(len(sections), 8)
        for sec in sections[:6]:
            title = sec.splitlines()[0].strip()
            orig = re.search(r"原段\n\n(.*?)\n\n逐句诊断", sec, re.S).group(1).strip()
            rev = re.search(r"洁净改稿\n\n(.*?)\n\n(?:【需作者确认】|事实守恒)", sec, re.S).group(1).strip()
            o_scan = scan_text(orig, RULES, track="auto")
            r_scan = scan_text(rev, RULES, track="auto")
            self.assertGreaterEqual(o_scan["stats"]["review"], 1, f"{title}: expected hits on orig")
            self.assertEqual(r_scan["stats"]["blocker"], 0, f"{title}: blockers remain on rev")
            self.assertEqual(r_scan["stats"]["review"], 0, f"{title}: reviews remain on rev: {r_scan['hits']}")

    def test_cli_stdin_and_strict_exit(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            p1 = pathlib.Path(td) / "orig.md"
            p2 = pathlib.Path(td) / "rev.md"
            p1.write_text("表 3 测得延迟为 18 ms。", encoding="utf-8")
            p2.write_text("表 4 测得延迟为 19 ms。", encoding="utf-8")
            r_scan = subprocess.run(
                [sys.executable, str(BASE / "scripts/scan.py"), "-", "--format", "json"],
                input="很多人以为这很简单。其实不然。",
                capture_output=True,
                text=True,
                check=True,
            )
            data = json.loads(r_scan.stdout)
            self.assertGreaterEqual(data["stats"]["review"], 1)

            r_diff = subprocess.run(
                [sys.executable, str(BASE / "scripts/verify_diff.py"), str(p1), str(p2), "--strict"],
                capture_output=True,
                text=True,
            )
            self.assertEqual(r_diff.returncode, 2)


if __name__ == "__main__":
    unittest.main(verbosity=2)
