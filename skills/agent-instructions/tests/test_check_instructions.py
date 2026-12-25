"""Offline unit, adversarial regression, and self-dogfooding tests for check_instructions.py.

Uses only Python 3.11+ standard library (unittest). Locates the script relative
to this test file so the entire skill package works from any working directory
or standalone copy.
"""

from __future__ import annotations

import importlib.util
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

SKILL_DIR = Path(__file__).resolve().parent.parent
SCRIPT_PATH = SKILL_DIR / "scripts" / "check_instructions.py"


def _load_checker():
    spec = importlib.util.spec_from_file_location("check_instructions", SCRIPT_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["check_instructions"] = module
    spec.loader.exec_module(module)
    return module


checker = _load_checker()


def _write(path: Path, content: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    return path


def _make_valid_skill(
    root: Path,
    name: str = "sample-skill",
    *,
    extra_fm: str = "",
    body: str | None = None,
    oai_yaml: str | None = None,
) -> Path:
    sdir = root / name
    sdir.mkdir(parents=True, exist_ok=True)
    body_text = body if body is not None else (
        "# Sample Skill\n\n"
        "See [guide](./references/guide.md#usage) for details.\n"
    )
    fm_extra = f"{extra_fm.rstrip()}\n" if extra_fm.strip() else ""
    _write(
        sdir / "SKILL.md",
        f"---\n"
        f"name: {name}\n"
        f"description: 创建与审计示例技能包，核对路径与触发条件。Create and audit sample skills.\n"
        f"{fm_extra}"
        f"---\n\n"
        f"{body_text}",
    )
    _write(
        sdir / "references" / "guide.md",
        "# Guide\n\n## Usage\n\nFollow the verified local steps.\n",
    )
    if oai_yaml is None:
        oai_yaml = (
            f'interface:\n'
            f'  display_name: "Sample Skill"\n'
            f'  short_description: "Audit and package sample skill instructions cleanly"\n'
            f'  default_prompt: "Use ${name} to audit the sample skill."\n'
            f'policy:\n'
            f'  allow_implicit_invocation: true\n'
        )
    if oai_yaml != "":
        _write(sdir / "agents" / "openai.yaml", oai_yaml)
    return sdir


def _run_cli(args: list[str], *, cwd: Path | None = None) -> subprocess.CompletedProcess[str]:
    cmd = [sys.executable, "-I", "-B", str(SCRIPT_PATH), *args]
    return subprocess.run(
        cmd,
        cwd=str(cwd) if cwd is not None else None,
        capture_output=True,
        text=True,
        check=False,
    )


def _snapshot_tree(root: Path) -> dict[str, tuple[int, int]]:
    snap: dict[str, tuple[int, int]] = {}
    for dirpath, _, filenames in os.walk(root, followlinks=False):
        for fname in filenames:
            p = Path(dirpath) / fname
            st = os.lstat(p) if os.path.islink(p) else p.stat()
            snap[p.relative_to(root).as_posix()] = (st.st_size, st.st_mtime_ns)
    return snap


class TestYamlSubsetParser(unittest.TestCase):
    def test_valid_nested_quoted_and_folded(self) -> None:
        raw = (
            'name: agent-instructions\n'
            'description: >-\n'
            '  Audit AGENTS.md and SKILL.md\n'
            '  across hosts cleanly.\n'
            'metadata:\n'
            '  author: "team: core"\n'
            '  credits:\n'
            '    url: https://example.com/spec#top\n'
            'allowed-tools: [Read, Grep]\n'
        )
        data, locs, findings = checker.parse_yaml_subset(raw, file="SKILL.md")
        self.assertEqual(findings, [])
        self.assertEqual(data["name"], "agent-instructions")
        self.assertEqual(data["description"], "Audit AGENTS.md and SKILL.md across hosts cleanly.")
        self.assertEqual(data["metadata"]["author"], "team: core")
        self.assertEqual(data["metadata"]["credits"]["url"], "https://example.com/spec#top")
        self.assertEqual(data["allowed-tools"], ["Read", "Grep"])
        self.assertIn("metadata.credits.url", locs)

    def test_duplicate_key_tab_anchor_and_illegal_escape_rejected(self) -> None:
        _, _, f_dup = checker.parse_yaml_subset(
            "name: demo\nmetadata:\n  author: a\n  author: b\n", file="SKILL.md"
        )
        self.assertTrue(any(f.rule_id == "FM-DUP-KEY" and f.severity == "syntax" for f in f_dup))

        _, _, f_tab = checker.parse_yaml_subset("name: demo\n\tdescription: bad\n", file="SKILL.md")
        self.assertTrue(any(f.rule_id == "FM-SYNTAX-TAB" for f in f_tab))

        _, _, f_anc = checker.parse_yaml_subset("name: &a demo\n", file="SKILL.md")
        self.assertTrue(any(f.rule_id == "FM-SYNTAX-UNSUPPORTED" for f in f_anc))

        # Regression: illegal escape \q in double-quoted string must fail with Exit 2
        with tempfile.TemporaryDirectory() as td:
            sdir = _make_valid_skill(Path(td), extra_fm=r'license: "MIT\qbad"')
            rep = checker.run_check(checker.CheckConfig(target=sdir))
            self.assertEqual(rep.exit_code, checker.EXIT_USAGE_OR_SYNTAX)
            self.assertTrue(any(f["rule_id"] == "FM-SYNTAX" for f in rep.findings))

    def test_name_mismatch_format_desc_len_and_bool_string(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            sdir = _make_valid_skill(root, name="my-skill", extra_fm='disable-model-invocation: "true"')
            skill_md = sdir / "SKILL.md"
            skill_md.write_text(
                skill_md.read_text(encoding="utf-8").replace("name: my-skill", "name: other-skill"),
                encoding="utf-8",
            )
            rep = checker.run_check(checker.CheckConfig(target=sdir))
            rule_ids = {f["rule_id"] for f in rep.findings}
            self.assertIn("FM-NAME-MISMATCH", rule_ids)
            self.assertIn("FM-FIELD-TYPE", rule_ids)
            self.assertEqual(rep.exit_code, checker.EXIT_VIOLATION)

    def test_desc_over_1024_unicode_chars_and_bad_name_format(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            sdir = root / "Bad_Name"
            sdir.mkdir()
            long_zh = "规" * 1025
            _write(
                sdir / "SKILL.md",
                f"---\nname: Bad_Name\ndescription: {long_zh}\n---\n\n# Body\n\nContent.\n",
            )
            rep = checker.run_check(checker.CheckConfig(target=sdir))
            rids = {f["rule_id"] for f in rep.findings}
            self.assertIn("FM-NAME-FORMAT", rids)
            self.assertIn("FM-DESC-TOO-LONG", rids)
            self.assertEqual(rep.exit_code, checker.EXIT_VIOLATION)

    def test_unclosed_frontmatter_fake_delimiter_and_standalone_agents_md(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            bad = _write(root / "SKILL.md", "---\nname: demo\n# no closing fence\n")
            rep_bad = checker.run_check(checker.CheckConfig(target=bad))
            self.assertEqual(rep_bad.exit_code, checker.EXIT_USAGE_OR_SYNTAX)
            self.assertTrue(any(f["rule_id"] == "FM-UNCLOSED" for f in rep_bad.findings))
            self.assertFalse(any(f["rule_id"] == "FM-MISSING" for f in rep_bad.findings))

            # Regression: fake delimiter '---oops' must emit FM-MISSING (Exit 1), not pass silently
            fake_dir = _make_valid_skill(root, name="fake-delim")
            _write(fake_dir / "SKILL.md", "---oops\nname: fake-delim\ndescription: x\n---\n\n# Body\n")
            for target in (fake_dir, fake_dir / "SKILL.md"):
                rep_fake = checker.run_check(checker.CheckConfig(target=target, strict=True))
                rids = {f["rule_id"] for f in rep_fake.findings}
                self.assertEqual(rep_fake.exit_code, checker.EXIT_VIOLATION)
                self.assertIn("FM-MISSING", rids)
                self.assertNotIn("FM-UNCLOSED", rids)

            good = _write(root / "AGENTS.md", "# Rules\n\nRun pytest before committing.\n")
            rep_good = checker.run_check(checker.CheckConfig(target=good))
            self.assertEqual(rep_good.exit_code, checker.EXIT_PASS)


class TestOpenAISyncAndEdgeCases(unittest.TestCase):
    def test_manual_invocation_synced_pass(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            sdir = _make_valid_skill(
                Path(td),
                extra_fm="disable-model-invocation: true",
                oai_yaml=(
                    'interface:\n'
                    '  display_name: "Sample"\n'
                    '  short_description: "Manual workflow with synced invocation policy"\n'
                    '  default_prompt: "Use $sample-skill to run."\n'
                    'policy:\n'
                    '  allow_implicit_invocation: false\n'
                ),
            )
            rep = checker.run_check(checker.CheckConfig(target=sdir, strict=True))
            self.assertEqual(rep.exit_code, checker.EXIT_PASS)

    def test_missing_openai_yaml_when_model_disabled_is_error(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            sdir = _make_valid_skill(Path(td), extra_fm="disable-model-invocation: true", oai_yaml="")
            rep = checker.run_check(checker.CheckConfig(target=sdir))
            self.assertEqual(rep.exit_code, checker.EXIT_VIOLATION)
            self.assertTrue(any(f["rule_id"] == "OAI-MISSING-SYNC" for f in rep.findings))

    def test_null_openai_yaml_fails_strict_and_normal(self) -> None:
        # Regression: openai.yaml containing `null` must NOT pass
        with tempfile.TemporaryDirectory() as td:
            sdir = _make_valid_skill(
                Path(td),
                extra_fm="disable-model-invocation: true",
                oai_yaml="null\n",
            )
            rep = checker.run_check(
                checker.CheckConfig(target=sdir, strict=True, require_openai_yaml=True)
            )
            self.assertEqual(rep.exit_code, checker.EXIT_USAGE_OR_SYNTAX)
            self.assertTrue(any(f["rule_id"] == "OAI-SYNTAX" for f in rep.findings))

    def test_skill_md_as_directory_fails(self) -> None:
        # Regression: SKILL.md replaced by a directory must fail FM-MISSING
        with tempfile.TemporaryDirectory() as td:
            sdir = Path(td) / "dir-entry"
            (sdir / "SKILL.md").mkdir(parents=True)
            _write(
                sdir / "agents" / "openai.yaml",
                'interface:\n  display_name: "X"\n  short_description: "Valid short desc here"\n',
            )
            rep = checker.run_check(checker.CheckConfig(target=sdir, strict=True))
            self.assertEqual(rep.exit_code, checker.EXIT_VIOLATION)
            self.assertTrue(any(f["rule_id"] == "FM-MISSING" for f in rep.findings))

    def test_file_mode_skill_md_enforces_require_openai_yaml_and_sync(self) -> None:
        # Regression: passing SKILL.md directly in file mode must check openai.yaml sync
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            s_missing = _make_valid_skill(root, name="file-missing-oai", oai_yaml="")
            rep_m = checker.run_check(
                checker.CheckConfig(target=s_missing / "SKILL.md", require_openai_yaml=True)
            )
            self.assertEqual(rep_m.exit_code, checker.EXIT_VIOLATION)
            self.assertTrue(any(f["rule_id"] == "OAI-MISSING" for f in rep_m.findings))

            s_conflict = _make_valid_skill(
                root,
                name="file-conflict-oai",
                extra_fm="disable-model-invocation: true",
                oai_yaml=(
                    'interface:\n'
                    '  display_name: "Conflict"\n'
                    '  short_description: "Conflicting invocation policy"\n'
                    'policy:\n'
                    '  allow_implicit_invocation: true\n'
                ),
            )
            rep_c = checker.run_check(
                checker.CheckConfig(target=s_conflict / "SKILL.md", require_openai_yaml=True)
            )
            self.assertEqual(rep_c.exit_code, checker.EXIT_VIOLATION)
            self.assertTrue(any(f["rule_id"] == "OAI-INVOCATION-CONFLICT" for f in rep_c.findings))

    def test_invocation_conflicts_both_directions_and_short_desc_calibration(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            # Direction 1: SKILL.md disables model invocation, openai.yaml omits policy (defaults true)
            s1 = _make_valid_skill(
                root,
                name="skill-a",
                extra_fm="disable-model-invocation: true",
                oai_yaml='interface:\n  display_name: "A"\n  short_description: "Short desc for skill A"\n',
            )
            rep1 = checker.run_check(checker.CheckConfig(target=s1))
            self.assertEqual(rep1.exit_code, checker.EXIT_VIOLATION)
            conf1 = [f for f in rep1.findings if f["rule_id"] == "OAI-INVOCATION-CONFLICT"]
            self.assertEqual(len(conf1), 1)
            self.assertIn("未经授权勿放开", conf1[0]["remediation"])

            # Direction 2: SKILL.md omits disable-model-invocation, openai.yaml sets allow_implicit_invocation: false
            s_rev = _make_valid_skill(
                root,
                name="skill-rev",
                oai_yaml=(
                    'interface:\n'
                    '  display_name: "Rev"\n'
                    '  short_description: "Manual only in openai yaml but open in SKILL"\n'
                    '  default_prompt: "Use $skill-rev to run."\n'
                    'policy:\n'
                    '  allow_implicit_invocation: false\n'
                ),
            )
            rep_rev = checker.run_check(checker.CheckConfig(target=s_rev))
            self.assertEqual(rep_rev.exit_code, checker.EXIT_VIOLATION)
            conf_rev = [f for f in rep_rev.findings if f["rule_id"] == "OAI-INVOCATION-CONFLICT"]
            self.assertEqual(len(conf_rev), 1)
            self.assertIn("未经授权勿放开", conf_rev[0]["remediation"])

            # Short desc len + CJK-adjacent wrong $slug detection
            s2 = _make_valid_skill(
                root,
                name="skill-b",
                oai_yaml=(
                    'interface:\n'
                    '  display_name: "B"\n'
                    f'  short_description: "{"a" * 65}"\n'
                    '  default_prompt: "请用 $old-name检查当前仓库。"\n'
                    'policy:\n'
                    '  allow_implicit_invocation: true\n'
                ),
            )
            rep2 = checker.run_check(checker.CheckConfig(target=s2))
            self.assertEqual(rep2.exit_code, checker.EXIT_PASS)
            sevs = {f["rule_id"]: f["severity"] for f in rep2.findings}
            self.assertEqual(sevs.get("OAI-SHORT-DESC-LEN"), "info")
            self.assertEqual(sevs.get("OAI-PROMPT-NAME-MISMATCH"), "warning")


class TestMetricsLinksEncodingAndGraph(unittest.TestCase):
    def test_metrics_budgets_and_discovered_vs_scanned_counts(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            s_empty = _make_valid_skill(root, name="empty-body", body="   \n\n")
            rep_e = checker.run_check(checker.CheckConfig(target=s_empty))
            self.assertTrue(any(f["rule_id"] == "SIZE-EMPTY-BODY" for f in rep_e.findings))
            self.assertEqual(rep_e.exit_code, checker.EXIT_VIOLATION)

            # Separate files_discovered vs files_scanned when tests/ skipped
            s_with_tests = _make_valid_skill(root, name="count-skill")
            _write(s_with_tests / "tests" / "test_dummy.py", "x = 1\n")
            rep_cnt = checker.run_check(checker.CheckConfig(target=s_with_tests))
            self.assertGreater(
                rep_cnt.summary["files_discovered"], rep_cnt.summary["files_scanned"]
            )

            zh_doc = _write(root / "AGENTS.md", "# 规则\n\n" + ("中" * 400) + "\n")
            rep_ok = checker.run_check(checker.CheckConfig(target=zh_doc))
            self.assertEqual(rep_ok.exit_code, checker.EXIT_PASS)
            self.assertEqual(rep_ok.units[0]["metrics"]["entry_total"]["non_ws_chars"], 403)
            rep_over = checker.run_check(checker.CheckConfig(target=zh_doc, max_bytes=100))
            self.assertEqual(rep_over.exit_code, checker.EXIT_VIOLATION)

    def test_non_markdown_invalid_utf8_fails_exit_2(self) -> None:
        # Regression: invalid UTF-8 byte 0xFF in scripts/tool.py must fail Exit 2
        with tempfile.TemporaryDirectory() as td:
            sdir = _make_valid_skill(
                Path(td),
                name="bad-utf8-script",
                body="# Body\n\nSee [guide](./references/guide.md#usage) and [tool](./scripts/tool.py).\n",
            )
            tool = sdir / "scripts" / "tool.py"
            tool.parent.mkdir(parents=True, exist_ok=True)
            tool.write_bytes(b"\xff")
            rep = checker.run_check(checker.CheckConfig(target=sdir, strict=True))
            self.assertEqual(rep.exit_code, checker.EXIT_USAGE_OR_SYNTAX)
            self.assertTrue(
                any(f["rule_id"] == "ENC-INVALID-UTF8" and "tool.py" in f["file"] for f in rep.findings)
            )

    def test_gfm_anchors_cjk_duplicates_nfc_and_masked_code(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            body = (
                "# 主标题\n\n"
                "```md\n"
                "# Fake Heading Inside Fence\n"
                "[ignored](../other-skill/SKILL.md)\n"
                "```\n\n"
                "Inline code `../other-skill/SKILL.md` is ignored.\n\n"
                "Same-page anchor [jump](#主标题) is allowed.\n\n"
                "Link [cjk](./references/guide.md#0--中文规范与-c_v2), "
                "[encoded](./references/guide.md#0--%E4%B8%AD%E6%96%87%E8%A7%84%E8%8C%83%E4%B8%8E-c_v2), "
                "[dup0](./references/guide.md#示例), "
                "[dup1](./references/guide.md#示例-1), "
                "[dup2](./references/guide.md#示例-2), "
                "[nfc](./references/guide.md#café), "
                "[amp](./references/guide.md#foo--bar), "
                "[lt](./references/guide.md#a--b).\n"
            )
            sdir = _make_valid_skill(root, name="gfm-skill", body=body)
            _write(
                sdir / "references" / "guide.md",
                "# 指南\n\n"
                "## 0 · 中文（规范）与 C++_v2\n\n内容。\n\n"
                "## 示例\n\nA。\n\n"
                "## 示例-1\n\nB。\n\n"
                "## 示例\n\nC。\n\n"
                "## Cafe\u0301\n\nD。\n\n"
                "## Foo &amp; Bar\n\nE。\n\n"
                "## A &lt; B\n\nF。\n",
            )
            rep = checker.run_check(checker.CheckConfig(target=sdir, strict=True))
            self.assertEqual(rep.exit_code, checker.EXIT_PASS, rep.findings)

    def test_cross_skill_blocked_and_self_loop_and_deep_script_detected(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _make_valid_skill(root, name="other-skill")
            sdir = _make_valid_skill(
                root,
                name="my-skill",
                body="# Body\n\nSee [guide](./references/guide.md) and [bad](../other-skill/SKILL.md).\n",
            )
            rep = checker.run_check(checker.CheckConfig(target=sdir))
            self.assertEqual(rep.exit_code, checker.EXIT_VIOLATION)
            self.assertTrue(any(f["rule_id"] == "LINK-CROSS-SKILL" for f in rep.findings))

            # Regression: explicit self-loop [x](SKILL.md) must fail --strict with GRAPH-CYCLE
            s_self = _make_valid_skill(
                root,
                name="self-loop-skill",
                body="# Body\n\nSee [guide](./references/guide.md#usage) and [self](SKILL.md).\n",
            )
            rep_self = checker.run_check(checker.CheckConfig(target=s_self, strict=True))
            self.assertEqual(rep_self.exit_code, checker.EXIT_VIOLATION)
            self.assertTrue(any(f["rule_id"] == "GRAPH-CYCLE" for f in rep_self.findings))

            # Regression: 2-hop script only mentioned from references/guide.md flagged in deep_nodes
            s_deep = _make_valid_skill(
                root,
                name="deep-script-skill",
                body="# Body\n\nSee [guide](./references/guide.md#usage).\n",
            )
            _write(s_deep / "scripts" / "sub.py", "print(1)\n")
            _write(
                s_deep / "references" / "guide.md",
                "# Guide\n\n## Usage\n\nRun `scripts/sub.py`.\n",
            )
            rep_deep = checker.run_check(checker.CheckConfig(target=s_deep))
            self.assertIn("scripts/sub.py", rep_deep.units[0]["graph"]["deep_nodes"])
            self.assertTrue(any(f["rule_id"] == "GRAPH-DEPTH" for f in rep_deep.findings))

    def test_self_import_and_three_hop_import_cycle_in_file_mode(self) -> None:
        # Regression: @AGENTS.md self-import and 3-hop cycle in single-file mode
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            self_dir = root / "self-imp"
            agents_self = _write(self_dir / "AGENTS.md", "@AGENTS.md\n\n# Rules\n\nBody.\n")
            rep_s = checker.run_check(checker.CheckConfig(target=agents_self))
            self.assertEqual(rep_s.exit_code, checker.EXIT_VIOLATION)
            self.assertTrue(any(f["rule_id"] == "GRAPH-IMPORT-CYCLE" for f in rep_s.findings))

            tri_dir = root / "tri-imp"
            a = _write(tri_dir / "AGENTS.md", "@CLAUDE.md\n\n# A\n\nBody.\n")
            _write(tri_dir / "CLAUDE.md", "@AGENTS.override.md\n\n# B\n\nBody.\n")
            _write(tri_dir / "AGENTS.override.md", "@AGENTS.md\n\n# C\n\nBody.\n")
            rep_t = checker.run_check(checker.CheckConfig(target=a))
            self.assertEqual(rep_t.exit_code, checker.EXIT_VIOLATION)
            self.assertTrue(any(f["rule_id"] == "GRAPH-IMPORT-CYCLE" for f in rep_t.findings))


class TestSecurityBoundariesAndSanitization(unittest.TestCase):
    def test_directory_symlink_agents_never_reads_external_openai_yaml(self) -> None:
        # P1 Regression: demo/agents -> ../external with duplicate keys must NOT emit OAI-DUP-KEY
        if not hasattr(os, "symlink"):
            self.skipTest("Platform does not support symlinks")
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            ext = root / "external"
            _write(
                ext / "openai.yaml",
                'interface:\n  display_name: "Ext"\n  short_description: "Ext"\n'
                'policy:\n  allow_implicit_invocation: true\n'
                'policy:\n  allow_implicit_invocation: false\n',
            )
            sdir = _make_valid_skill(root, name="demo", oai_yaml="")
            try:
                os.symlink(ext, sdir / "agents")
            except OSError:
                self.skipTest("Symlink creation not permitted")

            rep = checker.run_check(checker.CheckConfig(target=sdir))
            rids = {f["rule_id"] for f in rep.findings}
            self.assertEqual(rep.exit_code, checker.EXIT_SECURITY)
            self.assertIn("SEC-SYMLINK-ESCAPE", rids)
            self.assertNotIn("OAI-DUP-KEY", rids, "External openai.yaml must NEVER be read!")

    def test_file_mode_blocks_parent_traversal_symlink_dir_and_symlink_entry(self) -> None:
        # P1 Regression: file mode must never read outside parent dir
        if not hasattr(os, "symlink"):
            self.skipTest("Platform does not support symlinks")
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            outside = _write(root / "outside.md", "# 外部\n\nSecret external content.\n")
            docs = root / "docs"
            docs.mkdir()

            # Case 1: relative link ../outside.md#不存在 must be blocked (Exit 4), NOT anchor-checked
            f1 = _write(docs / "AGENTS.md", "# Local\n\nSee [ext](../outside.md#不存在).\n")
            rep1 = checker.run_check(checker.CheckConfig(target=f1))
            rids1 = {f["rule_id"] for f in rep1.findings}
            self.assertEqual(rep1.exit_code, checker.EXIT_SECURITY)
            self.assertIn("SEC-PATH-ESCAPE", rids1)
            self.assertNotIn("LINK-ANCHOR-MISSING", rids1)

            # Case 2: docs/out -> .. then [x](out/outside.md#不存在) must be blocked (Exit 4)
            try:
                os.symlink(root, docs / "out")
            except OSError:
                self.skipTest("Symlink creation not permitted")
            f2 = _write(docs / "CLAUDE.md", "# Local\n\nSee [ext](out/outside.md#不存在).\n")
            rep2 = checker.run_check(checker.CheckConfig(target=f2))
            rids2 = {f["rule_id"] for f in rep2.findings}
            self.assertEqual(rep2.exit_code, checker.EXIT_SECURITY)
            self.assertIn("SEC-SYMLINK-ESCAPE", rids2)
            self.assertNotIn("LINK-ANCHOR-MISSING", rids2)

            # Case 3: direct CLI entry docs/entry_link.md -> ../outside.md must return Exit 4
            link_entry = docs / "entry_link.md"
            os.symlink(outside, link_entry)
            rep3 = checker.run_check(checker.CheckConfig(target=link_entry))
            self.assertEqual(rep3.exit_code, checker.EXIT_SECURITY)
            self.assertTrue(any(f["rule_id"] == "SEC-SYMLINK-ESCAPE" for f in rep3.findings))
            self.assertEqual(rep3.units, [], "Symlinked escaping entry must NOT be parsed!")

    def test_symlink_loop_exit_4(self) -> None:
        if not hasattr(os, "symlink"):
            self.skipTest("Platform does not support symlinks")
        with tempfile.TemporaryDirectory() as td:
            sloop = _make_valid_skill(Path(td), name="sym-loop")
            try:
                os.symlink(sloop / "references" / "b.md", sloop / "references" / "a.md")
                os.symlink(sloop / "references" / "a.md", sloop / "references" / "b.md")
            except OSError:
                self.skipTest("Symlink creation not permitted")
            rep_loop = checker.run_check(checker.CheckConfig(target=sloop))
            self.assertEqual(rep_loop.exit_code, checker.EXIT_SECURITY)
            self.assertTrue(any(f["rule_id"] == "SEC-SYMLINK-LOOP" for f in rep_loop.findings))

    def test_global_sanitization_no_secret_or_priv_path_echo_anywhere(self) -> None:
        # P1 Regression: secret/private path in links, headings, YAML name, and stderr NEVER echoed
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            key = "sk-proj-" + ("aB13" * 7)
            priv_user = "private_person_xyz"
            priv_path = f"/Users/{priv_user}/work/secret.md"

            # 1. Link + heading + fenced assignment (also verify no duplicate SEC-SECRET-KEY on assignment)
            doc = _write(
                root / "AGENTS.md",
                f"# Rules\n\n"
                f"## {key}\n\n"
                f"See [k]({key}) and [p]({priv_path}).\n\n"
                f"```\nAPI_KEY={key}\n```\n",
            )
            for fmt in ("md", "json"):
                proc = _run_cli([str(doc), "--format", fmt])
                self.assertEqual(proc.returncode, checker.EXIT_SECURITY)
                self.assertNotIn(key, proc.stdout)
                self.assertNotIn(key, proc.stderr)
                self.assertNotIn(priv_user, proc.stdout)
                self.assertNotIn(priv_user, proc.stderr)
                if fmt == "json":
                    payload = json.loads(proc.stdout)
                    # Fenced line API_KEY=<key> should emit only 1 SEC-SECRET-KEY for that line
                    line_counts = {}
                    for f in payload["findings"]:
                        if f["rule_id"] == "SEC-SECRET-KEY":
                            line_counts[f["line"]] = line_counts.get(f["line"], 0) + 1
                    self.assertTrue(all(c == 1 for c in line_counts.values()), line_counts)

            # 2. Secret inside YAML frontmatter `name` field -> never echoed in unit.name or findings
            sdir = root / "yaml-secret"
            sdir.mkdir()
            _write(
                sdir / "SKILL.md",
                f"---\nname: {key}\ndescription: Valid description for secret redaction check.\n---\n\n# Body\n\nOk.\n",
            )
            proc_y = _run_cli([str(sdir), "--format", "json"])
            self.assertEqual(proc_y.returncode, checker.EXIT_SECURITY)
            self.assertNotIn(key, proc_y.stdout)
            self.assertNotIn(key, proc_y.stderr)

            # 3. Private path in non-existent CLI argument -> never echoed in stderr
            proc_e = _run_cli([priv_path])
            self.assertEqual(proc_e.returncode, checker.EXIT_USAGE_OR_SYNTAX)
            self.assertNotIn(priv_user, proc_e.stderr)

    def test_strict_read_only_ignore_sec_forbidden_and_precedence(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            sdir = _make_valid_skill(root, name="readonly-skill")
            before = _snapshot_tree(sdir)
            proc = _run_cli([str(sdir), "--format", "md", "--strict"])
            after = _snapshot_tree(sdir)
            self.assertEqual(proc.returncode, checker.EXIT_PASS)
            self.assertEqual(before, after)

            proc_bad = _run_cli([str(sdir), "--ignore-rule", "SEC-SECRET-KEY"])
            self.assertEqual(proc_bad.returncode, checker.EXIT_USAGE_OR_SYNTAX)

            # Precedence 4 > 2 > 1
            fake_secret = "sk-proj-" + "ZyXw9876VuTs5432RqPo1098"
            smix = root / "mixed-skill"
            smix.mkdir()
            _write(
                smix / "SKILL.md",
                "---\nname: wrong-name\n\tdescription: tab-error\n---\n\n"
                f"# Body\n\n[missing](./references/nope.md)\n{fake_secret}\n",
            )
            proc_m = _run_cli(["--path", str(smix), "--format", "json"])
            self.assertEqual(proc_m.returncode, checker.EXIT_SECURITY)
            self.assertNotIn(fake_secret, proc_m.stdout)
            payload = json.loads(proc_m.stdout)
            sevs = {f["severity"] for f in payload["findings"]}
            self.assertTrue({"security", "syntax", "error"}.issubset(sevs))


class TestCliHardeningAndCoverageTransparency(unittest.TestCase):
    def test_abbreviated_flags_rejected_exit_2(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            sdir = _make_valid_skill(Path(td), name="abbrev-skill")
            proc = _run_cli([str(sdir), "--str", "--for", "json"])
            self.assertEqual(proc.returncode, checker.EXIT_USAGE_OR_SYNTAX)

    def test_help_exits_zero(self) -> None:
        proc = _run_cli(["--help"])
        self.assertEqual(proc.returncode, checker.EXIT_PASS)
        self.assertIn("check_instructions.py", proc.stdout)

    def test_json_output_valid_on_all_exit_2_errors_and_sanitizes_invalid_args(self) -> None:
        priv_user = "cli_secret_user_xyz"
        priv_path = f"/Users/{priv_user}/private/repo"
        fake_key = "sk-proj-" + ("XyZ9" * 7)

        cases = [
            (["--mode", priv_path, "--format", "json"], "CLI-ARGUMENT-ERROR"),
            (["--max-lines", priv_path, "--format=json"], "CLI-ARGUMENT-ERROR"),
            ([f"--unknown={fake_key}", "--format", "json"], "CLI-ARGUMENT-ERROR"),
            ([priv_path, "--format", "json"], "TARGET-NOT-FOUND"),
            (["--format", "json"], "CLI-ERROR"),
        ]
        for argv, expected_code in cases:
            proc = _run_cli(argv)
            self.assertEqual(proc.returncode, checker.EXIT_USAGE_OR_SYNTAX, argv)
            self.assertNotIn(priv_user, proc.stdout, argv)
            self.assertNotIn(priv_user, proc.stderr, argv)
            self.assertNotIn(fake_key, proc.stdout, argv)
            self.assertNotIn(fake_key, proc.stderr, argv)
            payload = json.loads(proc.stdout)
            self.assertEqual(payload["exit_code"], checker.EXIT_USAGE_OR_SYNTAX)
            self.assertEqual(payload["status"], "FAIL")
            self.assertEqual(payload["error"]["code"], expected_code)

        # TARGET-EMPTY + --ignore-rule SEC-* in JSON mode
        with tempfile.TemporaryDirectory() as td:
            empty_dir = Path(td) / "empty-dir"
            empty_dir.mkdir()
            proc_empty = _run_cli([str(empty_dir), "--format", "json"])
            self.assertEqual(proc_empty.returncode, checker.EXIT_USAGE_OR_SYNTAX)
            p_empty = json.loads(proc_empty.stdout)
            self.assertEqual(p_empty["error"]["code"], "TARGET-EMPTY")

            sdir = _make_valid_skill(Path(td), name="sec-ignore-skill")
            proc_sec = _run_cli([str(sdir), "--ignore-rule", "SEC-SECRET-KEY", "--format", "json"])
            self.assertEqual(proc_sec.returncode, checker.EXIT_USAGE_OR_SYNTAX)
            p_sec = json.loads(proc_sec.stdout)
            self.assertEqual(p_sec["error"]["code"], "CLI-FORBIDDEN-IGNORE")

    def test_ignored_rules_and_single_file_coverage_explicit_in_output(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            sdir = _make_valid_skill(Path(td), name="cov-skill")
            # 1. Ignored rule explicitly disclosed in JSON and Markdown
            proc_ign_md = _run_cli(
                [str(sdir), "--max-lines", "1", "--ignore-rule", "SIZE-BUDGET-LINES", "--format", "md"]
            )
            self.assertEqual(proc_ign_md.returncode, checker.EXIT_PASS)
            self.assertIn("已忽略规则", proc_ign_md.stdout)
            self.assertIn("SIZE-BUDGET-LINES", proc_ign_md.stdout)

            proc_ign_json = _run_cli(
                [str(sdir), "--max-lines", "1", "--ignore-rule", "SIZE-BUDGET-LINES", "--format", "json"]
            )
            self.assertEqual(proc_ign_json.returncode, checker.EXIT_PASS)
            p_ign = json.loads(proc_ign_json.stdout)
            self.assertEqual(p_ign["summary"]["ignored_rules"], ["SIZE-BUDGET-LINES"])

            # 2. Single-file SKILL.md explicitly discloses package graph not verified
            proc_file_md = _run_cli([str(sdir / "SKILL.md"), "--format", "md"])
            self.assertEqual(proc_file_md.returncode, checker.EXIT_PASS)
            self.assertIn("单文件模式", proc_file_md.stdout)
            self.assertIn("未验证技能包导航图与孤立文件", proc_file_md.stdout)

            proc_file_json = _run_cli([str(sdir / "SKILL.md"), "--format", "json"])
            self.assertEqual(proc_file_json.returncode, checker.EXIT_PASS)
            p_file = json.loads(proc_file_json.stdout)
            self.assertEqual(p_file["mode"], "file")
            self.assertIn("单文件模式", p_file["summary"].get("coverage_note", ""))


class TestSourcesCatalogValidation(unittest.TestCase):
    def _make_skill_with_sources(
        self,
        root: Path,
        name: str,
        sources_md: str,
        guide_md: str | None = None,
    ) -> Path:
        body = (
            "# Sample Skill\n\n"
            "See [guide](./references/guide.md#usage) and [sources](./references/sources.md).\n"
        )
        sdir = _make_valid_skill(root, name=name, body=body)
        _write(sdir / "references" / "sources.md", sources_md)
        if guide_md is not None:
            _write(sdir / "references" / "guide.md", guide_md)
        return sdir

    def test_valid_sequential_sources_and_sibling_ref_pass(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            sdir = self._make_skill_with_sources(
                Path(td),
                "src-ok",
                "# 权威来源\n\n"
                "- SRC-001 [Spec A](https://example.invalid/a) — MIT｜用途 A。\n"
                "- SRC-002 [Spec B](https://example.invalid/b) — CC BY 4.0｜用途 B。\n\n"
                "```md\n- SRC-999 [Ignored In Fence](https://example.invalid/z)\n```\n"
                "<!-- - SRC-888 [Ignored Comment](https://example.invalid/c) -->\n",
                guide_md="# Guide\n\n## Usage\n\nBased on `SRC-001` and `SRC-002`.\n",
            )
            rep = checker.run_check(checker.CheckConfig(target=sdir, strict=True))
            self.assertEqual(rep.exit_code, checker.EXIT_PASS, rep.findings)

    def test_sources_sequence_gap_duplicate_format_empty_and_url_dup(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            # 1. Gap: SRC-001 -> SRC-003
            s_gap = self._make_skill_with_sources(
                root,
                "src-gap",
                "# 权威来源\n\n"
                "- SRC-001 [A](https://example.invalid/1) — MIT｜A。\n"
                "- SRC-003 [C](https://example.invalid/3) — MIT｜C。\n",
            )
            rep_gap = checker.run_check(checker.CheckConfig(target=s_gap))
            self.assertEqual(rep_gap.exit_code, checker.EXIT_VIOLATION)
            self.assertTrue(any(f["rule_id"] == "SRC-SEQUENCE" for f in rep_gap.findings))

            # 2. Duplicate ID + duplicate URL
            s_dup = self._make_skill_with_sources(
                root,
                "src-dup",
                "# 权威来源\n\n"
                "- SRC-001 [A](https://example.invalid/same) — MIT｜A。\n"
                "- SRC-001 [B](https://example.invalid/same) — MIT｜B。\n",
            )
            rep_dup = checker.run_check(checker.CheckConfig(target=s_dup, strict=True))
            rids_dup = {f["rule_id"] for f in rep_dup.findings}
            self.assertEqual(rep_dup.exit_code, checker.EXIT_VIOLATION)
            self.assertIn("SRC-DUPLICATE", rids_dup)
            self.assertIn("SRC-URL-DUPLICATE", rids_dup)

            # 3. Malformed ID (SRC-000, SRC-1)
            s_fmt = self._make_skill_with_sources(
                root,
                "src-fmt",
                "# 权威来源\n\n"
                "- SRC-000 [Zero](https://example.invalid/0) — MIT｜0。\n"
                "- SRC-1 [One](https://example.invalid/1) — MIT｜1。\n",
            )
            rep_fmt = checker.run_check(checker.CheckConfig(target=s_fmt))
            self.assertEqual(rep_fmt.exit_code, checker.EXIT_VIOLATION)
            self.assertTrue(any(f["rule_id"] == "SRC-ID-FORMAT" for f in rep_fmt.findings))

            # 4. Empty sources.md
            s_empty = self._make_skill_with_sources(root, "src-empty", "# 权威来源\n\n暂无。\n")
            rep_empty = checker.run_check(checker.CheckConfig(target=s_empty))
            self.assertEqual(rep_empty.exit_code, checker.EXIT_VIOLATION)
            self.assertTrue(any(f["rule_id"] == "SRC-EMPTY" for f in rep_empty.findings))

    def test_sources_forbids_parent_and_local_links_and_dangling_refs(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            # 1. ../LICENSE link inside sources.md must fail SRC-PARENT-LINK
            s_parent = self._make_skill_with_sources(
                root,
                "src-parent",
                "# 权威来源\n\n见 [许可](../LICENSE)。\n\n"
                "- SRC-001 [A](https://example.invalid/1) — MIT｜A。\n",
            )
            _write(s_parent / "LICENSE", "MIT License\n")
            rep_p = checker.run_check(checker.CheckConfig(target=s_parent))
            self.assertEqual(rep_p.exit_code, checker.EXIT_VIOLATION)
            self.assertTrue(any(f["rule_id"] == "SRC-PARENT-LINK" for f in rep_p.findings))

            # 2. Local sibling link ./guide.md inside sources.md must fail SRC-LOCAL-LINK
            s_local = self._make_skill_with_sources(
                root,
                "src-local",
                "# 权威来源\n\n见 [指南](./guide.md#usage)。\n\n"
                "- SRC-001 [A](https://example.invalid/1) — MIT｜A。\n",
            )
            rep_l = checker.run_check(checker.CheckConfig(target=s_local))
            self.assertEqual(rep_l.exit_code, checker.EXIT_VIOLATION)
            self.assertTrue(any(f["rule_id"] == "SRC-LOCAL-LINK" for f in rep_l.findings))

            # 3. Dangling SRC-999 reference in sibling references/guide.md
            s_dang = self._make_skill_with_sources(
                root,
                "src-dangling",
                "# 权威来源\n\n- SRC-001 [A](https://example.invalid/1) — MIT｜A。\n",
                guide_md="# Guide\n\n## Usage\n\nSee `SRC-001` and unknown `SRC-999`.\n",
            )
            rep_d = checker.run_check(checker.CheckConfig(target=s_dang))
            self.assertEqual(rep_d.exit_code, checker.EXIT_VIOLATION)
            self.assertTrue(any(f["rule_id"] == "SRC-DANGLING-REF" for f in rep_d.findings))


class TestSelfDogfoodingAndContractSync(unittest.TestCase):
    def test_skill_md_structure_and_zero_cross_skill_relpaths(self) -> None:
        skill_md = SKILL_DIR / "SKILL.md"
        text = skill_md.read_text(encoding="utf-8")
        lines = text.splitlines()
        self.assertGreaterEqual(len(lines), 85, f"SKILL.md unexpectedly short: {len(lines)} lines")
        self.assertLessEqual(len(lines), 105, f"SKILL.md exceeds compact target ceiling: {len(lines)} lines")
        # SKILL.md should not embed bare SRC-NNN citations (those live in references/)
        self.assertIsNone(re.search(r"\bSRC-\d{3}\b", text), "SKILL.md should not contain bare SRC-NNN")

        # Verify key structural sections: 4 auth states & 4 paths A-D
        for token in ("Audit", "Draft", "Edit", "Activate", "### A ·", "### B ·", "### C ·", "### D ·"):
            self.assertIn(token, text, f"Missing expected contract section/token: {token}")

        # Verify zero ../ links anywhere in SKILL.md or references/
        for md_path in [skill_md, *sorted((SKILL_DIR / "references").glob("*.md"))]:
            raw = md_path.read_text(encoding="utf-8")
            _, _, _, fm_end, _ = checker.extract_frontmatter(raw, md_path.name)
            masked, _ = checker.mask_protected_spans(raw, md_path.name, fm_end)
            links, _ = checker.extract_links_and_imports(masked, md_path.name)
            for lk in links:
                self.assertNotIn(
                    "..",
                    Path(lk["target"].partition("#")[0]).parts,
                    f"Unexpected '..' link in {md_path.name}: {lk['target']}",
                )

    def test_source_catalog_cases_routing_license_notice_and_openai_yaml(self) -> None:
        # 1. references/sources.md: 30 sequential SRC-001..SRC-030, snapshot date, LICENSE/NOTICE text
        sources_path = SKILL_DIR / "references" / "sources.md"
        self.assertTrue(sources_path.is_file())
        sources_text = sources_path.read_text(encoding="utf-8")
        self.assertIn("2026-12-25", sources_text)
        self.assertIn("`LICENSE`", sources_text)
        self.assertIn("`NOTICE`", sources_text)
        self.assertNotIn("../", sources_text)
        src_ids = re.findall(r"^- (SRC-\d{3})\b", sources_text, flags=re.MULTILINE)
        self.assertEqual(src_ids, [f"SRC-{i:03d}" for i in range(1, 31)])

        # 2. references/cases.md: exists, zero ../, zero bare relative links
        cases_path = SKILL_DIR / "references" / "cases.md"
        self.assertTrue(cases_path.is_file())
        cases_text = cases_path.read_text(encoding="utf-8")
        self.assertNotIn("../", cases_text)
        self.assertIn("案例 1", cases_text)
        self.assertIn("案例 4", cases_text)

        # 3. tests/routing.md: exists, has T01..T12 and B01..B05
        routing_path = SKILL_DIR / "tests" / "routing.md"
        self.assertTrue(routing_path.is_file())
        routing_text = routing_path.read_text(encoding="utf-8")
        for marker in ("`T01`", "`T11`", "`T12`", "`B01`", "`B05`"):
            self.assertIn(marker, routing_text)

        # 4. LICENSE & NOTICE integrity (no dangling local commit SHA, points to references/sources.md)
        lic_text = (SKILL_DIR / "LICENSE").read_text(encoding="utf-8")
        notice_text = (SKILL_DIR / "NOTICE").read_text(encoding="utf-8")
        self.assertIn("MIT License", lic_text)
        self.assertIn("ziyang-c23", lic_text)
        self.assertIn("references/sources.md", notice_text)
        self.assertNotIn("9aceb4a", notice_text)

        # 5. agents/openai.yaml series consistency
        oai_text = (SKILL_DIR / "agents" / "openai.yaml").read_text(encoding="utf-8")
        oai_data, _, oai_f = checker.parse_yaml_subset(oai_text, file="agents/openai.yaml")
        self.assertEqual(oai_f, [])
        self.assertIsInstance(oai_data, dict)
        sd = oai_data["interface"]["short_description"]
        self.assertGreaterEqual(len(sd), 25)
        self.assertLessEqual(len(sd), 64)
        self.assertIn("$agent-instructions", oai_data["interface"]["default_prompt"])
        self.assertIs(oai_data["policy"]["allow_implicit_invocation"], True)

    def test_skill_md_exit_codes_and_cli_flags_sync(self) -> None:
        skill_text = (SKILL_DIR / "SKILL.md").read_text(encoding="utf-8")
        doc_codes = {
            int(m.group(1))
            for m in re.finditer(r"-\s+\*\*退出码\s+(\d+)\*\*\s+—", skill_text)
        }
        self.assertEqual(doc_codes, set(checker.EXIT_CODE_DESCRIPTIONS.keys()))

        parser = checker.build_parser()
        valid_flags = set(parser._option_string_actions.keys())
        l0_section = skill_text.split("## L0 确定性静态核验", 1)[1].split("## 交付模板", 1)[0]
        doc_flags = set(re.findall(r"--[a-z][a-z0-9-]+", l0_section))
        self.assertTrue(doc_flags)
        self.assertTrue(doc_flags.issubset(valid_flags), f"Unknown CLI flags: {doc_flags - valid_flags}")

    def test_self_dogfooding_strict_pass_from_external_cwd_and_isolated_copy(self) -> None:
        with tempfile.TemporaryDirectory() as other_cwd:
            proc_pos = _run_cli(
                [str(SKILL_DIR), "--strict", "--require-openai-yaml", "--format", "json"],
                cwd=Path(other_cwd),
            )
            self.assertEqual(
                proc_pos.returncode,
                checker.EXIT_PASS,
                f"Self-check failed:\nSTDOUT:\n{proc_pos.stdout}\nSTDERR:\n{proc_pos.stderr}",
            )
            payload = json.loads(proc_pos.stdout)
            self.assertEqual(payload["status"], "PASS")
            self.assertEqual(
                payload["summary"]["counts"],
                {"security": 0, "syntax": 0, "error": 0, "warning": 0, "info": 0},
                payload["findings"],
            )
            graph = payload["units"][0]["graph"]
            self.assertEqual(graph["orphans"], [])
            self.assertEqual(graph["cycles"], [])
            self.assertLessEqual(graph["max_depth"], 1)

            proc_opt = _run_cli(["--path", str(SKILL_DIR), "--format", "md"], cwd=Path(other_cwd))
            self.assertEqual(proc_opt.returncode, checker.EXIT_PASS)
            self.assertIn("PASS · Exit 0", proc_opt.stdout)

            # Isolated standalone copy into a directory containing spaces and CJK characters
            iso_pkg = Path(other_cwd) / "单独 安装" / "agent-instructions"
            shutil.copytree(
                SKILL_DIR,
                iso_pkg,
                ignore=shutil.ignore_patterns("__pycache__", "*.pyc", ".DS_Store"),
            )
            iso_script = iso_pkg / "scripts" / "check_instructions.py"
            proc_iso = subprocess.run(
                [
                    sys.executable,
                    "-I",
                    "-B",
                    str(iso_script),
                    str(iso_pkg),
                    "--strict",
                    "--require-openai-yaml",
                    "--format",
                    "json",
                ],
                cwd=other_cwd,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(
                proc_iso.returncode,
                checker.EXIT_PASS,
                f"Isolated self-check failed:\nSTDOUT:\n{proc_iso.stdout}\nSTDERR:\n{proc_iso.stderr}",
            )
            iso_payload = json.loads(proc_iso.stdout)
            self.assertEqual(iso_payload["status"], "PASS")
            self.assertEqual(iso_payload["findings"], [])


if __name__ == "__main__":
    unittest.main()
