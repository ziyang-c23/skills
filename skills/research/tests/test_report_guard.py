"""Offline unit tests for scripts/report_guard.py (zero network, strictly read-only)."""

from __future__ import annotations

import ast
import importlib.util
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest

PACKAGE = Path(__file__).resolve().parents[1]
SCRIPT = PACKAGE / "scripts" / "report_guard.py"

SPEC = importlib.util.spec_from_file_location("report_guard", SCRIPT)
guard = importlib.util.module_from_spec(SPEC)
sys.modules["report_guard"] = guard
SPEC.loader.exec_module(guard)


def _run_cli(args: list[str], cwd: Path | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-I", "-B", str(SCRIPT), *args],
        cwd=str(cwd) if cwd else None,
        capture_output=True,
        text=True,
    )


def _tempdir() -> tempfile.TemporaryDirectory[str]:
    base = os.environ.get("TMPDIR") or tempfile.gettempdir()
    Path(base).mkdir(parents=True, exist_ok=True)
    return tempfile.TemporaryDirectory(dir=base)


def _snapshot_tree(root: Path) -> dict[str, tuple[int, bytes]]:
    snap: dict[str, tuple[int, bytes]] = {}
    for p in sorted(root.rglob("*")):
        if "__pycache__" in p.parts:
            continue
        if p.is_file() and not p.is_symlink():
            st = p.stat()
            snap[p.relative_to(root).as_posix()] = (st.st_mtime_ns, p.read_bytes())
    return snap


class ReportGuardTests(unittest.TestCase):
    def _write(self, folder: Path, rel: str, content: str | bytes) -> Path:
        fp = folder / rel
        fp.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(content, bytes):
            fp.write_bytes(content)
        else:
            fp.write_text(content, encoding="utf-8")
        return fp

    def test_01_lightweight_quick_a_zero_false_positives(self) -> None:
        with _tempdir() as td:
            fp = self._write(
                Path(td),
                "quick_a.md",
                (
                    "# httpx 0.27 timeout 核查\n\n"
                    "截至 2026-12-27，在 httpx 0.27.x 中传入单一浮点 `timeout=5.0` 时，"
                    "`read` 仅限制单块读取而非整段流式总时长"
                    "（见 [官方 Timeouts 文档](https://www.python-httpx.org/advanced/timeouts/)）。\n"
                    "论文 *Token: Scaling Vision Transformers* 的术语讨论不触发凭据报警。\n\n"
                    "```python\n"
                    "import os\n"
                    "api_key = os.getenv('API_KEY')\n"
                    "demo = 'https://example.com/demo'\n"
                    "```\n"
                ),
            )
            proc = _run_cli(["report", str(fp), "--contract", "auto", "--strict", "--format", "json"])
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            data = json.loads(proc.stdout)
            self.assertTrue(data["ok"])
            self.assertEqual(data["findings"], [])
            self.assertEqual(data["detected_contract"], "fact")

    def test_02_citation_closure_valid_combined_brackets(self) -> None:
        with _tempdir() as td:
            fp = self._write(
                Path(td),
                "cited.md",
                (
                    "# 核查报告\n\n"
                    "结论一成立 [S1, S2]，结论二补充 [S2][S3]。\n\n"
                    "## 来源\n"
                    "- [S1] [RFC 8174](https://www.rfc-editor.org/rfc/rfc8174.txt)\n"
                    "- [S2] [SemVer](https://semver.org/spec/v2.0.0.html)\n"
                    "- [S3] [OSV](https://osv.dev/)\n"
                ),
            )
            proc = _run_cli(["report", str(fp), "--contract", "auto", "--strict", "--format", "json"])
            self.assertEqual(proc.returncode, 0, proc.stdout)
            data = json.loads(proc.stdout)
            self.assertEqual(data["reconciliation"]["citation_closure"]["dangling_ids"], [])
            self.assertEqual(data["reconciliation"]["citation_closure"]["uncited_ids"], [])

    def test_03_citation_dangling_triggers_exit_1(self) -> None:
        with _tempdir() as td:
            fp = self._write(
                Path(td),
                "dangling.md",
                (
                    "# 核查\n\n"
                    "正文引用了 [S1] 与悬空编号 [S4]。\n\n"
                    "- [S1] [OSV](https://osv.dev/)\n"
                ),
            )
            proc = _run_cli(["report", str(fp), "--format", "json"])
            self.assertEqual(proc.returncode, 1)
            data = json.loads(proc.stdout)
            rules = {f["rule_id"] for f in data["findings"]}
            self.assertIn("CITE-DANGLING", rules)
            self.assertEqual(data["reconciliation"]["citation_closure"]["dangling_ids"], ["S4"])

    def test_04_citation_uncited_modes_and_exemptions(self) -> None:
        with _tempdir() as td:
            fp = self._write(
                Path(td),
                "uncited.md",
                (
                    "# 核查\n\n"
                    "正文仅引用 [S1]。\n\n"
                    "- [S1] [OSV](https://osv.dev/)\n"
                    "- [S2] [SemVer](https://semver.org/spec/v2.0.0.html)\n"
                    "- [S3] [RFC](https://www.rfc-editor.org/rfc/rfc8174.txt)（background 排除）\n"
                ),
            )
            # Default non-strict -> warning only -> Exit 0
            p0 = _run_cli(["report", str(fp), "--format", "json"])
            self.assertEqual(p0.returncode, 0)
            d0 = json.loads(p0.stdout)
            uncited_findings = [f for f in d0["findings"] if f["rule_id"] == "CITE-UNCITED"]
            self.assertEqual(len(uncited_findings), 1)  # S3 exempt via background/排除
            self.assertEqual(uncited_findings[0]["evidence"], "S2")

            # Strict -> Exit 1
            p1 = _run_cli(["report", str(fp), "--strict", "--format", "json"])
            self.assertEqual(p1.returncode, 1)

            # Strict + --allow-uncited-sources -> Exit 0
            p2 = _run_cli(["report", str(fp), "--strict", "--allow-uncited-sources", "--format", "json"])
            self.assertEqual(p2.returncode, 0)

    def test_05_citation_duplicate_and_gap(self) -> None:
        with _tempdir() as td:
            fp = self._write(
                Path(td),
                "dup_gap.md",
                (
                    "# 核查\n\n"
                    "引用 [S1] 与 [S3]。\n\n"
                    "- [S1] [OSV](https://osv.dev/)\n"
                    "- [S3] [SemVer](https://semver.org/spec/v2.0.0.html)\n"
                    "- [S3] [RFC](https://www.rfc-editor.org/rfc/rfc8174.txt)\n"
                ),
            )
            proc = _run_cli(["report", str(fp), "--format", "json"])
            self.assertEqual(proc.returncode, 1)
            rules = {f["rule_id"] for f in json.loads(proc.stdout)["findings"]}
            self.assertIn("CITE-ID-DUPLICATE", rules)
            self.assertIn("CITE-ID-GAP", rules)

    def test_06_masking_ignores_code_fences_inline_code_and_html_comments(self) -> None:
        with _tempdir() as td:
            fp = self._write(
                Path(td),
                "masked.md",
                (
                    "---\n"
                    "title: Demo [S88] https://example.com\n"
                    "---\n"
                    "# 示例\n\n"
                    "行内代码 `[S99]`、`https://example.org/x` 与 `[TBD]` 均不误报。\n"
                    "<!-- 注释内 [S77] 与 {{slot}} 与 https://example.net -->\n\n"
                    "~~~markdown\n"
                    "围栏内 [S66] 与 https://doi.org/10.1234/fake\n"
                    "~~~\n"
                ),
            )
            proc = _run_cli(["report", str(fp), "--strict", "--format", "json"])
            self.assertEqual(proc.returncode, 0, proc.stdout)
            self.assertEqual(json.loads(proc.stdout)["findings"], [])

    def test_07_placeholder_url_and_template_residue(self) -> None:
        with _tempdir() as td:
            fp = self._write(
                Path(td),
                "placeholder.md",
                (
                    "# 报告\n\n"
                    "见 [官网](https://example.com/docs) 与 [假论文](https://doi.org/10.1234/abc)。\n"
                    "待补充 [TBD] 与 {{version}}。\n"
                    "| Candidate | Outcome | Measured range |\n"
                ),
            )
            proc = _run_cli(["report", str(fp), "--format", "json"])
            self.assertEqual(proc.returncode, 1)
            rules = [f["rule_id"] for f in json.loads(proc.stdout)["findings"]]
            self.assertGreaterEqual(rules.count("LEDGER-PLACEHOLDER-URL"), 2)
            self.assertGreaterEqual(rules.count("LEDGER-TEMPLATE-RESIDUE"), 3)

    def test_08_url_duplicate_ignores_utm_but_preserves_distinct_anchors(self) -> None:
        with _tempdir() as td:
            fp = self._write(
                Path(td),
                "urls.md",
                (
                    "# 核查\n\n"
                    "引用 [S1]、[S2]、[S3]。\n\n"
                    "- [S1] [Doc A](https://osv.dev/docs/?utm_source=x#sec-1)\n"
                    "- [S2] [Doc B](https://osv.dev/docs#sec-2)\n"
                    "- [S3] [Doc C](https://osv.dev/docs/?utm_medium=y#sec-1)\n"
                ),
            )
            proc = _run_cli(["report", str(fp), "--strict", "--format", "json"])
            self.assertEqual(proc.returncode, 1)
            dups = [f for f in json.loads(proc.stdout)["findings"] if f["rule_id"] == "LEDGER-URL-DUPLICATE"]
            # S1 and S2 have different #anchors -> NOT duplicate; S1 and S3 match -> 1 duplicate
            self.assertEqual(len(dups), 1)
            self.assertIn("S3", dups[0]["message"])

    def test_09_unsafe_scheme_and_empty_link(self) -> None:
        with _tempdir() as td:
            fp = self._write(
                Path(td),
                "unsafe.md",
                "# 报告\n\n见 [本地](file:///etc/passwd)、[脚本](javascript:alert(1)) 与 [空]()。\n",
            )
            proc = _run_cli(["report", str(fp), "--format", "json"])
            self.assertEqual(proc.returncode, 1)
            unsafe = [f for f in json.loads(proc.stdout)["findings"] if f["rule_id"] == "LEDGER-UNSAFE-SCHEME"]
            self.assertEqual(len(unsafe), 3)

    def test_10_meta_schema_invalid_tier_date_and_health_state(self) -> None:
        with _tempdir() as td:
            fp = self._write(
                Path(td),
                "bad_meta.md",
                (
                    "# 报告\n\n"
                    "| ID | Tier | Date |\n"
                    "| --- | --- | --- |\n"
                    "| S1 | T9 | 2026-02-30 |\n\n"
                    "## Source health\n\n"
                    "| Source | State | Count |\n"
                    "| --- | --- | --- |\n"
                    "| Crossref |  | 0 |\n"
                    "| OpenAlex | weird_state | 1 |\n"
                ),
            )
            proc = _run_cli(["report", str(fp), "--allow-uncited-sources", "--format", "json"])
            self.assertEqual(proc.returncode, 1)
            meta = [f for f in json.loads(proc.stdout)["findings"] if f["rule_id"] == "LEDGER-META-SCHEMA"]
            self.assertEqual(len(meta), 4)

    def test_11_explicit_contract_requires_source_health(self) -> None:
        with _tempdir() as td:
            fp = self._write(Path(td), "cmp.md", "# 选型对比\n\n结论：推荐方案 A。\n")
            p_err = _run_cli(["report", str(fp), "--contract", "comparison", "--format", "json"])
            self.assertEqual(p_err.returncode, 1)
            self.assertIn("LEDGER-HEALTH-MISSING", {f["rule_id"] for f in json.loads(p_err.stdout)["findings"]})

            fp_ok = self._write(
                Path(td),
                "cmp_ok.md",
                (
                    "# 选型对比\n\n结论：推荐方案 A。\n\n"
                    "## 来源健康\n\n"
                    "| 来源 | 状态 | 计数 |\n"
                    "| --- | --- | --- |\n"
                    "| OpenAlex | ok | 5 records |\n"
                ),
            )
            p_ok = _run_cli(["report", str(fp_ok), "--contract", "comparison", "--strict", "--format", "json"])
            self.assertEqual(p_ok.returncode, 0, p_ok.stdout)

    def test_12_verdict_conflict_missing_source_t4_only_and_contradiction(self) -> None:
        with _tempdir() as td:
            fp = self._write(
                Path(td),
                "verdict.md",
                (
                    "# 核查\n\n"
                    "| Claim | Verdict | Source | Tier |\n"
                    "| --- | --- | --- | --- |\n"
                    "| C1 | Verified | N/A | T1 |\n"
                    "| C2 | Verified | https://osv.dev/ | T4 |\n"
                    "| C3 | Verified | https://osv.dev/ [Unverified] | T1 |\n"
                    "| C4 | Verified | https://osv.dev/ | T1 |\n"
                ),
            )
            proc = _run_cli(["report", str(fp), "--format", "json"])
            self.assertEqual(proc.returncode, 1)
            vc = [f for f in json.loads(proc.stdout)["findings"] if f["rule_id"] == "RECON-VERDICT-CONFLICT"]
            self.assertEqual(len(vc), 3)

    def test_13_prisma_s_arithmetic_pass_fail_and_many_to_one(self) -> None:
        with _tempdir() as td:
            good = self._write(
                Path(td),
                "prisma_ok.md",
                (
                    "# 文献综述\n\n"
                    "- retrieved: 100\n"
                    "- duplicates: 20\n"
                    "- screened: 80\n"
                    "- early_exclusions: 65\n"
                    "- reports_sought: 15\n"
                    "- inaccessible: 3\n"
                    "- fulltext_exclusions: 7\n"
                    "- included_reports: 5\n\n"
                    "## Source health\n"
                    "| Source | State |\n| --- | --- |\n| OpenAlex | ok |\n"
                ),
            )
            self.assertEqual(_run_cli(["report", str(good), "--contract", "review", "--strict"]).returncode, 0)

            bad = self._write(
                Path(td),
                "prisma_bad.md",
                (
                    "# 文献综述\n\n"
                    "- retrieved: 100\n- duplicates: 20\n- screened: 75\n- early_exclusions: 65\n"
                    "- reports_sought: 10\n- inaccessible: 2\n- fulltext_exclusions: 3\n- included_reports: 6\n\n"
                    "## Source health\n"
                    "| Source | State |\n| --- | --- |\n| OpenAlex | ok |\n"
                ),
            )
            p_bad = _run_cli(["report", str(bad), "--contract", "review", "--format", "json"])
            self.assertEqual(p_bad.returncode, 1)
            errs = [f for f in json.loads(p_bad.stdout)["findings"] if f["rule_id"] == "RECON-PRISMA-ARITHMETIC"]
            self.assertEqual(len(errs), 2)

            m2o = self._write(
                Path(td),
                "prisma_m2o.md",
                (
                    "# 文献综述\n\n"
                    "many_to_one_mapping: true\n"
                    "- retrieved: 50\n- duplicates: 10\n- screened: 40\n"
                    "- early_exclusions: 30\n- reports_sought: 8\n"
                    "- inaccessible: 1\n- fulltext_exclusions: 2\n- included_reports: 5\n\n"
                    "## Source health\n"
                    "| Source | State |\n| --- | --- |\n| OpenAlex | ok |\n"
                ),
            )
            self.assertEqual(_run_cli(["report", str(m2o), "--contract", "review", "--strict"]).returncode, 0)

    def test_14_citation_audit_arithmetic_pass_and_fail(self) -> None:
        with _tempdir() as td:
            ok = self._write(
                Path(td),
                "audit_ok.md",
                (
                    "# 引文审计\n\n"
                    "总审计单元：10（verified: 5, web: 1, mismatch: 1, unresolved: 1, missing: 1, unchecked: 1）\n\n"
                    "## 来源健康\n"
                    "| 来源 | 状态 |\n| --- | --- |\n| Crossref | ok |\n"
                ),
            )
            self.assertEqual(_run_cli(["report", str(ok), "--contract", "audit", "--strict"]).returncode, 0)

            bad = self._write(
                Path(td),
                "audit_bad.md",
                (
                    "# 引文审计\n\n"
                    "Audit units: 12\n"
                    "verified: 5, web: 1, mismatch: 1, unresolved: 1, missing: 1, unchecked: 1\n\n"
                    "## Source health\n"
                    "| Source | State |\n| --- | --- |\n| Crossref | ok |\n"
                ),
            )
            p_bad = _run_cli(["report", str(bad), "--contract", "audit", "--format", "json"])
            self.assertEqual(p_bad.returncode, 1)
            self.assertIn("RECON-AUDIT-ARITHMETIC", {f["rule_id"] for f in json.loads(p_bad.stdout)["findings"]})

    def test_15_preprint_tag_warning_and_pass(self) -> None:
        with _tempdir() as td:
            miss = self._write(
                Path(td),
                "preprint_miss.md",
                (
                    "# 综述\n\n"
                    "| Paper | Status |\n"
                    "| --- | --- |\n"
                    "| https://arxiv.org/abs/2401.14887 | Checked 2026-12-27 |\n"
                ),
            )
            p1 = _run_cli(["report", str(miss), "--strict", "--format", "json"])
            self.assertEqual(p1.returncode, 1)
            self.assertIn("RECON-PREPRINT-TAG", {f["rule_id"] for f in json.loads(p1.stdout)["findings"]})

            ok = self._write(
                Path(td),
                "preprint_ok.md",
                (
                    "# 综述\n\n"
                    "| Paper | Status |\n"
                    "| --- | --- |\n"
                    "| https://arxiv.org/abs/2401.14887 | [Preprint v2], VoR SIGIR 2024 |\n"
                ),
            )
            self.assertEqual(_run_cli(["report", str(ok), "--strict"]).returncode, 0)

    def test_16_security_credentials_redacted_and_exit_4(self) -> None:
        fake_gh = "ghp_" + "AbCdEf1234567890" * 2
        fake_sk = "sk-" + "XyZ9876543210abc" * 2
        fake_pk = "-----BEGIN " + "RSA PRIVATE KEY-----"
        with _tempdir() as td:
            fp = self._write(
                Path(td),
                "leak.md",
                f"# 报告\n\n```\n{fake_gh}\n{fake_sk}\n{fake_pk}\n```\n",
            )
            proc = _run_cli(["report", str(fp), "--format", "json"])
            self.assertEqual(proc.returncode, 4)
            self.assertNotIn(fake_gh, proc.stdout + proc.stderr)
            self.assertNotIn(fake_sk, proc.stdout + proc.stderr)
            self.assertNotIn(fake_pk, proc.stdout + proc.stderr)
            data = json.loads(proc.stdout)
            sec = [f for f in data["findings"] if f["rule_id"] == "SEC-CREDENTIAL"]
            self.assertEqual(len(sec), 3)
            self.assertTrue(all(f["evidence"] == "[redacted]" for f in sec))

    def test_17_security_private_path_vs_placeholder_user(self) -> None:
        with _tempdir() as td:
            bad = self._write(
                Path(td),
                "priv.md",
                "# 报告\n\n缓存位于 " + "/Users/" + "jdoe_real99/tmp/cache.json\n",
            )
            p_bad = _run_cli(["report", str(bad), "--format", "json"])
            self.assertEqual(p_bad.returncode, 4)
            self.assertNotIn("jdoe_real99", p_bad.stdout + p_bad.stderr)
            self.assertIn("SEC-PRIVATE-PATH", {f["rule_id"] for f in json.loads(p_bad.stdout)["findings"]})

            good = self._write(
                Path(td),
                "placeholder_user.md",
                "# 报告\n\n示例路径：/Users/alice/demo 与 /home/runner/work。\n",
            )
            self.assertEqual(_run_cli(["report", str(good), "--strict"]).returncode, 0)

    def test_18_symlink_escape_and_symlink_loop_exit_4(self) -> None:
        with _tempdir() as td:
            base = Path(td)
            outside = self._write(base, "outside.md", "# secret\n")
            sub = base / "sub"
            sub.mkdir()
            esc = sub / "escape.md"
            os.symlink(outside, esc)
            p_esc = _run_cli(["report", str(esc), "--format", "json"])
            self.assertEqual(p_esc.returncode, 4)
            self.assertIn("SEC-SYMLINK-ESCAPE", {f["rule_id"] for f in json.loads(p_esc.stdout)["findings"]})

            loop_a = sub / "loop_a.md"
            loop_b = sub / "loop_b.md"
            os.symlink(loop_b, loop_a)
            os.symlink(loop_a, loop_b)
            p_loop = _run_cli(["report", str(loop_a), "--format", "json"])
            self.assertEqual(p_loop.returncode, 4)
            self.assertIn("SEC-SYMLINK-LOOP", {f["rule_id"] for f in json.loads(p_loop.stdout)["findings"]})

    def test_19_exit_code_priority_4_over_1(self) -> None:
        tok = "ghp_" + "9876543210AbCdEf" * 2
        with _tempdir() as td:
            fp = self._write(
                Path(td),
                "prio.md",
                f"# 报告\n\n悬空 [S9]，占位 https://example.com ，令牌 {tok}\n",
            )
            proc = _run_cli(["report", str(fp), "--format", "json"])
            self.assertEqual(proc.returncode, 4)
            rules = {f["rule_id"] for f in json.loads(proc.stdout)["findings"]}
            self.assertTrue({"SEC-CREDENTIAL", "CITE-DANGLING", "LEDGER-PLACEHOLDER-URL"} <= rules)

    def test_20_ignore_rule_allowed_for_non_sec_and_forbidden_for_sec(self) -> None:
        with _tempdir() as td:
            fp = self._write(Path(td), "ign.md", "# 报告\n\n见 https://example.com\n")
            p_ok = _run_cli(
                ["report", str(fp), "--ignore-rule", "LEDGER-PLACEHOLDER-URL", "--format", "json"]
            )
            self.assertEqual(p_ok.returncode, 0, p_ok.stdout)
            d_ok = json.loads(p_ok.stdout)
            self.assertEqual(d_ok["summary"]["ignored_rules"], ["LEDGER-PLACEHOLDER-URL"])

            p_forb = _run_cli(
                ["report", str(fp), "--ignore-rule", "SEC-CREDENTIAL", "--format", "json"]
            )
            self.assertEqual(p_forb.returncode, 2)
            d_forb = json.loads(p_forb.stdout)
            self.assertEqual(d_forb["exit_code"], 2)
            self.assertEqual(d_forb["error"]["code"], "CLI_FORBIDDEN_IGNORE")

    def test_21_allow_abbrev_disabled_returns_exit_2(self) -> None:
        with _tempdir() as td:
            fp = self._write(Path(td), "ok.md", "# 报告\n\n内容。\n")
            for bad_args in (
                ["report", str(fp), "--for", "json"],
                ["report", str(fp), "--str"],
                ["report", str(fp), "--con", "fact"],
                ["report", str(fp), "--ign", "CITE-DANGLING"],
                ["catalog", td, "--for", "json"],
            ):
                proc = _run_cli(bad_args)
                self.assertEqual(proc.returncode, 2, bad_args)

    def test_22_exit_2_json_envelope_and_cli_error_redaction(self) -> None:
        secret = "ghp_" + "SecretValue123456" * 2
        proc = _run_cli(["report", "/nonexistent/path.md", "--format", "json"])
        self.assertEqual(proc.returncode, 2)
        d1 = json.loads(proc.stdout)
        self.assertFalse(d1["ok"])
        self.assertEqual(d1["exit_code"], 2)
        self.assertEqual(d1["error"]["code"], "TARGET_NOT_FOUND")

        proc2 = _run_cli(["report", "x.md", "--contract", secret, "--format", "json"])
        self.assertEqual(proc2.returncode, 2)
        self.assertNotIn(secret, proc2.stdout + proc2.stderr)
        d2 = json.loads(proc2.stdout)
        self.assertEqual(d2["error"]["code"], "CLI_ARGUMENT_ERROR")

    def test_23_invalid_utf8_and_utf8_bom(self) -> None:
        with _tempdir() as td:
            bad = self._write(Path(td), "bad.md", b"\xff\xfe\x00\x01")
            p_bad = _run_cli(["report", str(bad), "--format", "json"])
            self.assertEqual(p_bad.returncode, 2)
            self.assertIn("ENC-INVALID-UTF8", {f["rule_id"] for f in json.loads(p_bad.stdout)["findings"]})

            bom = self._write(Path(td), "bom.md", "\ufeff# 标题\n\n正文。\n".encode("utf-8"))
            p_warn = _run_cli(["report", str(bom), "--format", "json"])
            self.assertEqual(p_warn.returncode, 0)
            self.assertIn("ENC-UTF8-BOM", {f["rule_id"] for f in json.loads(p_warn.stdout)["findings"]})
            self.assertEqual(_run_cli(["report", str(bom), "--strict"]).returncode, 1)

    def test_24_catalog_pass_and_failure_rules(self) -> None:
        with _tempdir() as td:
            pkg = Path(td) / "demo"
            self._write(
                pkg,
                "SKILL.md",
                "---\nname: demo\ndescription: demo skill\n---\n# Demo\n[ref](./references/r.md) [src](./references/sources.md)\n",
            )
            self._write(
                pkg,
                "agents/openai.yaml",
                'interface:\n  display_name: "Demo"\n  short_description: "Compact desc"\n  default_prompt: "Use $demo"\npolicy:\n  allow_implicit_invocation: true\n',
            )
            self._write(pkg, "references/r.md", "# Ref\nSee SRC-001.\n")
            self._write(pkg, "references/sources.md", "# Sources\n- SRC-001 [A](https://osv.dev/)\n")
            p_ok = _run_cli(["catalog", str(pkg), "--strict", "--format", "json"])
            self.assertEqual(p_ok.returncode, 0, p_ok.stdout)

            # Inject parent link, gap, duplicate URL, dangling SRC-999, long short_description
            self._write(
                pkg,
                "references/sources.md",
                (
                    "# Sources\n"
                    "See [NOTICE](../NOTICE).\n"
                    "- SRC-001 [A](https://osv.dev/)\n"
                    "- SRC-003 [B](https://osv.dev/)\n"
                ),
            )
            self._write(pkg, "references/r.md", "# Ref\nSee SRC-999.\n")
            self._write(
                pkg,
                "agents/openai.yaml",
                'interface:\n  display_name: "Demo"\n  short_description: "' + ("a" * 70) + '"\n  default_prompt: "No dollar"\npolicy:\n  allow_implicit_invocation: true\n',
            )
            p_fail = _run_cli(["catalog", str(pkg), "--strict", "--format", "json"])
            self.assertEqual(p_fail.returncode, 1)
            rules = {f["rule_id"] for f in json.loads(p_fail.stdout)["findings"]}
            self.assertTrue(
                {
                    "CAT-NO-PARENT-LINK",
                    "CAT-SRC-CONTIGUOUS",
                    "CAT-SRC-URL-DUP",
                    "CAT-SRC-DANGLING",
                    "CAT-OAI-CONTRACT",
                }
                <= rules
            )

    def test_25_catalog_symlink_escape_exit_4(self) -> None:
        with _tempdir() as td:
            base = Path(td)
            outside = self._write(base, "secret.md", "# out\n")
            pkg = base / "pkg"
            self._write(pkg, "SKILL.md", "---\nname: pkg\ndescription: d\n---\n# Pkg\n")
            self._write(pkg, "references/sources.md", "- SRC-001 [A](https://osv.dev/)\n")
            os.symlink(outside, pkg / "references" / "bad.md")
            proc = _run_cli(["catalog", str(pkg), "--format", "json"])
            self.assertEqual(proc.returncode, 4)
            self.assertIn("SEC-SYMLINK-ESCAPE", {f["rule_id"] for f in json.loads(proc.stdout)["findings"]})

    def test_26_strict_readonly_invariance(self) -> None:
        with _tempdir() as td:
            root = Path(td)
            fp = self._write(
                root,
                "draft.md",
                "# Report\n\nClaim [S1].\n\n- [S1] [OSV](https://osv.dev/)\n",
            )
            before = _snapshot_tree(root)
            self.assertEqual(_run_cli(["report", str(fp), "--format", "json"]).returncode, 0)
            self.assertEqual(_run_cli(["report", str(fp), "--format", "md", "--strict"]).returncode, 0)
            after = _snapshot_tree(root)
            self.assertEqual(before, after)

    def test_27_ast_zero_network_and_zero_subprocess(self) -> None:
        tree = ast.parse(SCRIPT.read_text(encoding="utf-8"))
        forbidden = {"urllib.request", "http", "http.client", "socket", "subprocess", "ssl", "ftplib"}
        imported: set[str] = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    imported.add(alias.name)
            elif isinstance(node, ast.ImportFrom) and node.module:
                imported.add(node.module)
                for alias in node.names:
                    imported.add(f"{node.module}.{alias.name}")
        self.assertFalse(imported & forbidden, f"Forbidden modules imported: {imported & forbidden}")

    def test_28_markdown_output_format_smoke(self) -> None:
        with _tempdir() as td:
            fp = self._write(Path(td), "ok.md", "# 报告\n\n结论成立。\n")
            proc = _run_cli(["report", str(fp), "--format", "md"])
            self.assertEqual(proc.returncode, 0)
            self.assertIn("PASS · Exit 0", proc.stdout)
            self.assertIn("未检出违规项", proc.stdout)

    def test_29_p0_cross_rule_output_redaction_zero_leak(self) -> None:
        tok_prefix = "ghp_"
        tok_body = "Ab12Cd34Ef56Gh78Ij90Kl12"
        tok = tok_prefix + tok_body
        priv_user = "zzprivate"
        priv_path_1 = "/Users/" + priv_user + "/q"
        priv_path_2 = "/Users/" + priv_user + "/a"
        with _tempdir() as td:
            fp = self._write(
                Path(td),
                "cross_leak.md",
                (
                    "# 报告\n\n"
                    "| Tier | Date |\n"
                    "| --- | --- |\n"
                    f"| {tok} | {priv_path_1} |\n\n"
                    f"{{{{{priv_path_2}}}}}\n"
                ),
            )
            for fmt in ("json", "md"):
                proc = _run_cli(["report", str(fp), "--format", fmt])
                self.assertEqual(proc.returncode, 4, f"fmt={fmt} out={proc.stdout}")
                combined = proc.stdout + proc.stderr
                self.assertNotIn(tok, combined, fmt)
                self.assertNotIn(tok_prefix, combined, fmt)
                self.assertNotIn(tok_body[:8], combined, fmt)
                self.assertNotIn(priv_user, combined, fmt)
                if fmt == "json":
                    data = json.loads(proc.stdout)
                    self.assertEqual(data["exit_code"], 4)
                    self.assertTrue(
                        any(f["rule_id"] == "SEC-CREDENTIAL" for f in data["findings"])
                    )
                    self.assertTrue(
                        any(f["rule_id"] == "SEC-PRIVATE-PATH" for f in data["findings"])
                    )

    def test_30_p1_quoted_json_secret_rhs_only_env_and_unicode_paths(self) -> None:
        pwd_val = "Mark" + "9283a"
        with _tempdir() as td:
            # 1) JSON quoted key
            f_json = self._write(Path(td), "j.md", '{"password":"' + pwd_val + '"}\n')
            p1 = _run_cli(["report", str(f_json), "--format", "json"])
            self.assertEqual(p1.returncode, 4)
            self.assertNotIn(pwd_val, p1.stdout + p1.stderr)

            # 2) Plain assignment with trailing `# os.getenv` comment must NOT be exempted
            f_cmt = self._write(Path(td), "c.md", f"password={pwd_val} # os.getenv\n")
            p2 = _run_cli(["report", str(f_cmt), "--format", "json"])
            self.assertEqual(p2.returncode, 4)
            self.assertNotIn(pwd_val, p2.stdout + p2.stderr)

            # 3) Unicode user home path (plain & inside file:// URL)
            uni_user = "张三"
            f_uni = self._write(
                Path(td),
                "u.md",
                f"路径 /Users/{uni_user}/a 与 file:///Users/{uni_user}/b\n",
            )
            p3 = _run_cli(["report", str(f_uni), "--format", "json"])
            self.assertEqual(p3.returncode, 4)
            self.assertNotIn(uni_user, p3.stdout + p3.stderr)
            self.assertIn(
                "SEC-PRIVATE-PATH",
                {f["rule_id"] for f in json.loads(p3.stdout)["findings"]},
            )

            # 4) Legitimate RHS os.getenv remains exempt
            f_ok = self._write(
                Path(td), "ok.md", "# 报告\n\n```python\npassword = os.getenv('DB_PASS')\n```\n"
            )
            self.assertEqual(_run_cli(["report", str(f_ok), "--strict"]).returncode, 0)

    def test_31_p1_audit_backticked_keys_and_missing_states(self) -> None:
        with _tempdir() as td:
            # Backticked keys in summary must still be parsed and checked!
            f_bt = self._write(
                Path(td),
                "bt.md",
                (
                    "# 引文审计\n\n"
                    "- 总审计单元：9（`verified`: 1 · `web`: 1 · `mismatch`: 1 · "
                    "`unresolved`: 1 · `missing`: 1 · `unchecked`: 1）\n\n"
                    "## 来源健康\n| 来源 | 状态 |\n| --- | --- |\n| Crossref | ok |\n"
                ),
            )
            p_bt = _run_cli(["report", str(f_bt), "--contract", "audit", "--format", "json"])
            self.assertEqual(p_bt.returncode, 1)
            d_bt = json.loads(p_bt.stdout)
            self.assertIn("RECON-AUDIT-ARITHMETIC", {f["rule_id"] for f in d_bt["findings"]})
            self.assertFalse(d_bt["reconciliation"]["citation_audit"]["ok"])

            # Partial states missing `unchecked` -> error instead of silent skip
            f_miss = self._write(
                Path(td),
                "miss.md",
                (
                    "# 引文审计\n\n"
                    "- 总审计单元：5（verified: 2 · web: 1 · mismatch: 1 · unresolved: 1 · missing: 0）\n\n"
                    "## 来源健康\n| 来源 | 状态 |\n| --- | --- |\n| Crossref | ok |\n"
                ),
            )
            p_miss = _run_cli(["report", str(f_miss), "--contract", "audit", "--format", "json"])
            self.assertEqual(p_miss.returncode, 1)
            d_miss = json.loads(p_miss.stdout)
            self.assertEqual(
                d_miss["reconciliation"]["citation_audit"]["missing_fields"],
                ["unchecked"],
            )

    def test_32_p1_prisma_negation_no_bypass_incomplete_and_clite_exempt(self) -> None:
        with _tempdir() as td:
            # Negation "无多对一" must NOT skip equation 2
            f_neg = self._write(
                Path(td),
                "neg.md",
                (
                    "# 文献综述\n\n无多对一映射。\n"
                    "- retrieved: 10 · duplicates: 3 · screened: 7\n"
                    "- early_exclusions: 1 · reports_sought: 9\n"
                    "- inaccessible: 0 · fulltext_exclusions: 0 · included_reports: 9\n\n"
                    "## 来源健康\n| 来源 | 状态 |\n| --- | --- |\n| OpenAlex | ok |\n"
                ),
            )
            p_neg = _run_cli(["report", str(f_neg), "--contract", "review", "--format", "json"])
            self.assertEqual(p_neg.returncode, 1)
            d_neg = json.loads(p_neg.stdout)
            self.assertEqual(
                d_neg["reconciliation"]["prisma_s"]["equations"]["eq2_reports_sought"],
                "fail",
            )

            # Incomplete counts with zero verifiable equations must FAIL
            f_inc = self._write(
                Path(td),
                "inc.md",
                (
                    "# 文献综述\n\n"
                    "- retrieved: 1 · screened: 5 · included_reports: 9\n\n"
                    "## 来源健康\n| 来源 | 状态 |\n| --- | --- |\n| OpenAlex | ok |\n"
                ),
            )
            p_inc = _run_cli(["report", str(f_inc), "--contract", "review", "--format", "json"])
            self.assertEqual(p_inc.returncode, 1)
            self.assertFalse(json.loads(p_inc.stdout)["reconciliation"]["prisma_s"]["ok"])

            # C-Lite declared explicitly stays exempt from 8-field PRISMA-S table
            f_lite = self._write(
                Path(td),
                "clite.md",
                (
                    "# 文献综述（C-Lite 快速范围调研）\n\n核心发现概述。\n\n"
                    "## 来源健康\n| 来源 | 状态 |\n| --- | --- |\n| OpenAlex | ok |\n"
                ),
            )
            self.assertEqual(
                _run_cli(["report", str(f_lite), "--contract", "review", "--strict"]).returncode,
                0,
            )

    def test_33_p1_range_citations_autolinks_emphasis_and_cjk_tier(self) -> None:
        with _tempdir() as td:
            fp = self._write(
                Path(td),
                "p14.md",
                (
                    "# 核查\n\n"
                    "范围引用 [S1-S3]，自动链接 <https://example.com> 与 <file:///etc/passwd>。\n\n"
                    "| Claim | Verdict | Tier | Source |\n"
                    "| --- | --- | --- | --- |\n"
                    "| A | **Verified** | T4 | https://osv.dev/ |\n"
                    "| B | Verified | T4社区 | https://osv.dev/ |\n\n"
                    "- [S1] [OSV](https://osv.dev/)\n"
                    "- [S3] [SemVer](https://semver.org/spec/v2.0.0.html)\n"
                ),
            )
            proc = _run_cli(["report", str(fp), "--format", "json"])
            self.assertEqual(proc.returncode, 1)
            data = json.loads(proc.stdout)
            rules = [f["rule_id"] for f in data["findings"]]
            self.assertEqual(data["reconciliation"]["citation_closure"]["dangling_ids"], ["S2"])
            self.assertIn("LEDGER-PLACEHOLDER-URL", rules)
            self.assertIn("LEDGER-UNSAFE-SCHEME", rules)
            self.assertEqual(rules.count("RECON-VERDICT-CONFLICT"), 2)

    def test_34_p1_malformed_ipv6_url_no_crash_and_preserves_exit_4(self) -> None:
        tok = "ghp_" + "99887766554433221100AaBb"
        with _tempdir() as td:
            f1 = self._write(Path(td), "ipv6.md", "# 报告\n\n见 [坏链](https://[bad)。\n")
            p1 = _run_cli(["report", str(f1), "--format", "json"])
            self.assertEqual(p1.returncode, 1, p1.stdout + p1.stderr)
            d1 = json.loads(p1.stdout)
            self.assertIn("LEDGER-UNSAFE-SCHEME", {f["rule_id"] for f in d1["findings"]})

            f2 = self._write(Path(td), "ipv6_sec.md", f"# 报告\n\n[坏链](https://[bad) {tok}\n")
            p2 = _run_cli(["report", str(f2), "--format", "json"])
            self.assertEqual(p2.returncode, 4, p2.stdout + p2.stderr)
            self.assertNotIn(tok, p2.stdout + p2.stderr)
            self.assertNotIn("ghp_", p2.stdout + p2.stderr)
            d2 = json.loads(p2.stdout)
            self.assertEqual(d2["exit_code"], 4)

    def test_35_p1_catalog_nested_brackets_missing_skill_and_cjk_src(self) -> None:
        with _tempdir() as td:
            # 1) Nested brackets in sources.md title + Chinese-adjacent SRC-999
            pkg = Path(td) / "demo"
            self._write(
                pkg,
                "SKILL.md",
                "---\nname: demo\ndescription: demo\n---\n# Demo\n[r](./references/r.md) [s](./references/sources.md)\n",
            )
            self._write(
                pkg,
                "agents/openai.yaml",
                'interface:\n  display_name: "Demo"\n  short_description: "OK"\n  default_prompt: "Use $demo"\npolicy:\n  allow_implicit_invocation: true\n',
            )
            self._write(pkg, "references/r.md", "# Ref\n参见SRC-999条。\n")
            self._write(
                pkg,
                "references/sources.md",
                (
                    "# Sources\n"
                    "- SRC-001 [Paper A](https://osv.dev/)\n"
                    "- SRC-002 [CRAG (Yan et al., [Preprint v3], 2024)](https://osv.dev/)\n"
                ),
            )
            p1 = _run_cli(["catalog", str(pkg), "--strict", "--format", "json"])
            self.assertEqual(p1.returncode, 1)
            r1 = {f["rule_id"] for f in json.loads(p1.stdout)["findings"]}
            self.assertIn("CAT-SRC-URL-DUP", r1)
            self.assertIn("CAT-SRC-DANGLING", r1)

            # 2) Missing SKILL.md must fail catalog
            pkg2 = Path(td) / "no_skill"
            self._write(
                pkg2,
                "agents/openai.yaml",
                'interface:\n  display_name: "NoSkill"\n  short_description: "OK"\n  default_prompt: "Use $no_skill"\npolicy:\n  allow_implicit_invocation: true\n',
            )
            self._write(pkg2, "references/sources.md", "- SRC-001 [A](https://osv.dev/)\n")
            p2 = _run_cli(["catalog", str(pkg2), "--strict", "--format", "json"])
            self.assertEqual(p2.returncode, 1)
            self.assertIn("CAT-OAI-CONTRACT", {f["rule_id"] for f in json.loads(p2.stdout)["findings"]})

    def test_36_p1_real_four_assets_templates_integration(self) -> None:
        templates = [
            ("fact-check-report.md", "fact"),
            ("comparison-report.md", "comparison"),
            ("literature-review.md", "review"),
            ("citation-audit-report.md", "audit"),
        ]
        with _tempdir() as td:
            base = Path(td)
            # 1) Raw & half-filled templates MUST FAIL with LEDGER-TEMPLATE-RESIDUE
            for fname, contract in templates:
                raw_path = PACKAGE / "assets" / fname
                p_raw = _run_cli(["report", str(raw_path), "--contract", contract, "--strict", "--format", "json"])
                self.assertEqual(p_raw.returncode, 1, fname)
                self.assertIn("LEDGER-TEMPLATE-RESIDUE", {f["rule_id"] for f in json.loads(p_raw.stdout)["findings"]}, fname)

                half_text = raw_path.read_text(encoding="utf-8")
                half_text = re.sub(r"〈ok /[^〉]+〉", "ok", half_text)
                half_fp = self._write(base, f"half_{fname}", half_text)
                p_half = _run_cli(["report", str(half_fp), "--contract", contract, "--strict", "--format", "json"])
                self.assertEqual(p_half.returncode, 1, f"half {fname}")
                self.assertIn("LEDGER-TEMPLATE-RESIDUE", {f["rule_id"] for f in json.loads(p_half.stdout)["findings"]})

            # 2) Validly filled reports for all 4 contracts MUST PASS --strict (Exit 0)
            filled_docs = {
                "fact": (
                    "# API 限额核查\n\n截至 2026-12-27，公开层限额按 IP 计。\n\n"
                    "## 原子断言与反查\n\n"
                    "| 断言陈述 | 判定状态 | 证据分级 | 一手出处与精确段落 | 适用版本 | 核查日期 | 反查例外说明 |\n"
                    "| --- | --- | --- | --- | --- | --- | --- |\n"
                    "| 每分钟上限 10 次 | Verified | T1 | https://osv.dev/ §2 | v1 | 2026-12-27 | 认证层另计 |\n\n"
                    "## 来源健康\n\n| 来源 | 状态 | 计数 |\n| --- | --- | --- |\n| Host | ok | 2 records |\n"
                ),
                "comparison": (
                    "# 向量库对比\n\n结论：推荐方案乙。\n\n"
                    "## 决策对比矩阵\n\n"
                    "| 候选与版本 | 评估维度 | 数值与分母 | 测试负载与条件 | 原文定位 | 证据分级 | 核查日期 | 确定性与局限 |\n"
                    "| --- | --- | --- | --- | --- | --- | --- | --- |\n"
                    "| 方案乙 2.3 | P99 | 18 ms | 16 vCPU 10M | https://osv.dev/ 表2 | T2 | 2026-12-27 | Moderate |\n\n"
                    "## 来源健康\n\n| 来源 | 状态 |\n| --- | --- |\n| GitHub | ok |\n"
                ),
                "review": (
                    "# RAG 事实核查系统综述（C-Full）\n\n综合结论。\n\n"
                    "## 主题证据综合\n\n"
                    "| 主题 | 文献与版次 | 阅读深度 | 研究设计与样本 | 核心结果与不确定度 | 原文定位 | 出版状态 |\n"
                    "| --- | --- | --- | --- | --- | --- | --- |\n"
                    "| 去噪 | Cuconasu 2024 | Full-Text | SIGIR 2024 | 噪声降精度 | https://arxiv.org/abs/2401.14887 §4 | VoR SIGIR 2024 |\n\n"
                    "## PRISMA-S 计数\n\n"
                    "- retrieved: 40 · duplicates: 10 · screened: 30 · early_exclusions: 20\n"
                    "- reports_sought: 10 · inaccessible: 2 · fulltext_exclusions: 3 · included_reports: 5\n\n"
                    "## 来源健康\n\n| 来源 | 状态 |\n| --- | --- |\n| OpenAlex | ok |\n"
                ),
                "audit": (
                    "# 引文审计报告\n\n原文件未改动。\n\n"
                    "## 审计计数对账\n\n"
                    "- 总审计单元：6（verified: 3 · web: 1 · mismatch: 1 · unresolved: 0 · missing: 0 · unchecked: 1）\n\n"
                    "## 书目身份与正文支持明细\n\n"
                    "| 输入键 | 书目身份状态 | 正文支持判定 | 原句定位 | 证据分级 | 争议字段与原值/实测值 | 建议动作 |\n"
                    "| --- | --- | --- | --- | --- | --- | --- |\n"
                    "| ref1 | verified | Verified | §2.1 / https://osv.dev/ | T1 | 无 | 保留 |\n\n"
                    "## 来源健康\n\n| 来源 | 状态 |\n| --- | --- |\n| Crossref | ok |\n"
                ),
            }
            for contract, content in filled_docs.items():
                fp = self._write(base, f"valid_{contract}.md", content)
                proc = _run_cli(["report", str(fp), "--contract", contract, "--strict", "--format", "json"])
                self.assertEqual(proc.returncode, 0, f"valid {contract}: {proc.stdout}")

            # 3) Invalidly filled date/tier fails schema check
            bad_fact = filled_docs["fact"].replace("2026-12-27", "2026-02-30").replace("| T1 |", "| T9 |")
            bad_fp = self._write(base, "bad_fact.md", bad_fact)
            p_bad = _run_cli(["report", str(bad_fp), "--contract", "fact", "--format", "json"])
            self.assertEqual(p_bad.returncode, 1)
            self.assertIn("LEDGER-META-SCHEMA", {f["rule_id"] for f in json.loads(p_bad.stdout)["findings"]})


if __name__ == "__main__":
    unittest.main()
