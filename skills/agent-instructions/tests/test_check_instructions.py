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

    def test_unclosed_frontmatter_and_standalone_agents_md(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            bad = _write(root / "SKILL.md", "---\nname: demo\n# no closing fence\n")
            rep_bad = checker.run_check(checker.CheckConfig(target=bad))
            self.assertEqual(rep_bad.exit_code, checker.EXIT_USAGE_OR_SYNTAX)
            self.assertTrue(any(f["rule_id"] == "FM-UNCLOSED" for f in rep_bad.findings))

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
            s1 = _make_valid_skill(
                root,
                name="skill-a",
                extra_fm="disable-model-invocation: true",
                oai_yaml='interface:\n  display_name: "A"\n  short_description: "Short desc for skill A"\n',
            )
            rep1 = checker.run_check(checker.CheckConfig(target=s1))
            self.assertEqual(rep1.exit_code, checker.EXIT_VIOLATION)
            self.assertTrue(any(f["rule_id"] == "OAI-INVOCATION-CONFLICT" for f in rep1.findings))

            s2 = _make_valid_skill(
                root,
                name="skill-b",
                oai_yaml=(
                    'interface:\n'
                    '  display_name: "B"\n'
                    f'  short_description: "{"a" * 65}"\n'
                    '  default_prompt: "Use $old-name to inspect."\n'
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
                "[nfc](./references/guide.md#café).\n"
            )
            sdir = _make_valid_skill(root, name="gfm-skill", body=body)
            _write(
                sdir / "references" / "guide.md",
                "# 指南\n\n"
                "## 0 · 中文（规范）与 C++_v2\n\n内容。\n\n"
                "## 示例\n\nA。\n\n"
                "## 示例-1\n\nB。\n\n"
                "## 示例\n\nC。\n\n"
                "## Cafe\u0301\n\nD。\n",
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


class TestSelfDogfoodingAndContractSync(unittest.TestCase):
    def test_skill_md_structure_and_zero_cross_skill_relpaths(self) -> None:
        skill_md = SKILL_DIR / "SKILL.md"
        text = skill_md.read_text(encoding="utf-8")
        lines = text.splitlines()
        self.assertLessEqual(len(lines), 130, f"SKILL.md exceeds compact target ceiling: {len(lines)} lines")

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

    def test_self_dogfooding_strict_pass_from_external_cwd(self) -> None:
        with tempfile.TemporaryDirectory() as other_cwd:
            proc_pos = _run_cli([str(SKILL_DIR), "--strict", "--format", "json"], cwd=Path(other_cwd))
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


if __name__ == "__main__":
    unittest.main()
