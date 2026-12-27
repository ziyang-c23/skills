"""Standalone package contract tests for skills/research (no parent-repo dependency)."""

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
from urllib.parse import urlsplit

PACKAGE = Path(__file__).resolve().parents[1]
GUARD_SCRIPT = PACKAGE / "scripts" / "report_guard.py"
SCOUT_SCRIPT = PACKAGE / "scripts" / "scout.py"

SPEC = importlib.util.spec_from_file_location("report_guard_pkg", GUARD_SCRIPT)
guard = importlib.util.module_from_spec(SPEC)
sys.modules["report_guard_pkg"] = guard
SPEC.loader.exec_module(guard)

EXPECTED_REFERENCES = {
    "references/methodology-and-anti-patterns.md",
    "references/source-profiles.md",
    "references/verification-and-citations.md",
    "references/report-contracts.md",
    "references/cases.md",
    "references/sources.md",
}

EXPECTED_ASSETS = {
    "assets/fact-check-report.md",
    "assets/comparison-report.md",
    "assets/literature-review.md",
    "assets/citation-audit-report.md",
}

EXPECTED_SCRIPTS = {
    "scripts/scout.py",
    "scripts/report_guard.py",
}

EXPECTED_SCOUT_FLAGS = {
    "--format",
    "--timeout",
    "--profile",
    "--sources",
    "--limit",
    "--days",
    "--hub",
    "--include-auth-sources",
    "--local-pulse",
    "--max-chars",
    "--last-page",
    "--out",
    "--bib",
    "--no-cache",
    "--cache-dir",
}

SIBLING_SKILLS = (
    "agent-instructions",
    "repo-docs",
    "decision-memory",
    "paper-to-bilingual",
    "zh-deai-language",
    "zh-academic-style",
)


class ResearchPackageTests(unittest.TestCase):
    def test_01_skill_md_frontmatter_and_budget(self) -> None:
        entry = (PACKAGE / "SKILL.md").read_text(encoding="utf-8")
        m = re.match(r"^---\nname: research\ndescription: ([^\n]+)\n---\n", entry)
        self.assertIsNotNone(m, "SKILL.md must have minimal name + description frontmatter")
        desc = m.group(1)
        self.assertLessEqual(len(desc), 600)
        self.assertRegex(desc, r"[\u4e00-\u9fff]")
        self.assertRegex(desc, r"[A-Za-z]{6,}")
        # No far targets from sibling skills
        for bad in ("instruction audits", "prose editing"):
            self.assertNotIn(bad, desc.lower())
        lines = entry.splitlines()
        self.assertTrue(75 <= len(lines) <= 105, f"SKILL.md line count={len(lines)}")
        self.assertLessEqual(len(entry.encode("utf-8")), 10240)

    def test_02_openai_yaml_contract(self) -> None:
        oai = (PACKAGE / "agents/openai.yaml").read_text(encoding="utf-8")
        m_sd = re.search(r'^\s*short_description:\s*"([^"\n]+)"\s*$', oai, re.MULTILINE)
        self.assertIsNotNone(m_sd)
        self.assertLessEqual(len(m_sd.group(1)), 64)
        self.assertRegex(m_sd.group(1), r"[\u4e00-\u9fff]")
        self.assertRegex(oai, r'default_prompt:\s*"[^"]*\$research\b')
        self.assertIn("policy:\n  allow_implicit_invocation: true", oai)

    def test_03_license_and_notice_provenance(self) -> None:
        lic = (PACKAGE / "LICENSE").read_text(encoding="utf-8")
        notice = (PACKAGE / "NOTICE").read_text(encoding="utf-8")
        self.assertIn("Copyright (c) 2026 ziyang-c23", lic)
        self.assertIn("\nScope\n", lic)
        self.assertIn("Copyright (c) 2026 Matt Pocock", notice)
        self.assertIn("d65391149dbb5fe76478e76fa8d5122b2aa5a70e", notice)
        self.assertIn("Dabao-Team/lineage@a623020", notice)
        self.assertIn("Copyright (c) 2026 Dabao-Team", notice)
        self.assertIn("references/sources.md", notice)

    def test_04_closed_directory_and_purity(self) -> None:
        expected = (
            EXPECTED_REFERENCES
            | EXPECTED_ASSETS
            | EXPECTED_SCRIPTS
            | {
                "SKILL.md",
                "LICENSE",
                "NOTICE",
                "agents/openai.yaml",
                "tests/routing.md",
                "tests/test_scout.py",
                "tests/test_report_guard.py",
                "tests/test_package.py",
            }
        )
        actual: set[str] = set()
        for path in PACKAGE.rglob("*"):
            if "__pycache__" in path.parts:
                continue
            self.assertFalse(path.is_symlink(), path)
            if path.is_file():
                rel = path.relative_to(PACKAGE).as_posix()
                actual.add(rel)
                if not rel.startswith("tests/"):
                    text = path.read_text(encoding="utf-8")
                    self.assertNotIn(".." + "/", text, rel)
                    self.assertNotIn("skill://", text, rel)
                    self.assertNotRegex(text, r"/(?:Users|home)/[A-Za-z0-9._-]+/", rel)
                    for sib in SIBLING_SKILLS:
                        self.assertNotIn(sib, text, f"{rel} references sibling skill {sib}")
        self.assertEqual(actual, expected)

    def test_05_single_hop_navigation_topology(self) -> None:
        entry_masked = guard.mask_markdown((PACKAGE / "SKILL.md").read_text(encoding="utf-8"))
        links = [
            url.partition("#")[0]
            for line in entry_masked.splitlines()
            for _, _, url in guard._iter_md_links(line)
            if not url.startswith(("http://", "https://", "#"))
        ]
        self.assertTrue(all(u.startswith("./") for u in links), links)
        normalized = {Path(os.path.normpath(u)).as_posix() for u in links}
        self.assertEqual(normalized, EXPECTED_REFERENCES | EXPECTED_ASSETS | EXPECTED_SCRIPTS)

        # Leaf markdown files must have zero internal links (strict 0/0/1 topology)
        for rel in sorted(EXPECTED_REFERENCES | EXPECTED_ASSETS):
            text = guard.mask_markdown((PACKAGE / rel).read_text(encoding="utf-8"))
            internal = [
                url
                for line in text.splitlines()
                for _, _, url in guard._iter_md_links(line)
                if not url.startswith(("http://", "https://"))
            ]
            self.assertEqual(internal, [], f"Leaf file {rel} contains internal links: {internal}")

    def test_06_sources_catalog_invariants_and_closure(self) -> None:
        src_text = (PACKAGE / "references/sources.md").read_text(encoding="utf-8")
        self.assertIn("2026-12-27", src_text)
        self.assertNotIn("| --- |", src_text, "sources.md must use single-line list, not Markdown tables")
        self.assertNotIn("link.springer.com", src_text)
        self.assertNotIn("www.nature.com/articles/s41598-023-41032-5", src_text)

        entries = [ln for ln in src_text.splitlines() if ln.startswith("- SRC-")]
        self.assertTrue(70 <= len(entries) <= 75, f"sources.md count={len(entries)}")
        ids = [ln.split()[1] for ln in entries]
        self.assertEqual(ids, [f"SRC-{n:03d}" for n in range(1, len(entries) + 1)])

        urls: set[str] = set()
        for ln in entries:
            m = re.search(r"\]\((https://[^)\s]+)\)", ln)
            self.assertIsNotNone(m, ln)
            url = m.group(1)
            parts = urlsplit(url)
            self.assertEqual(parts.scheme, "https")
            self.assertTrue(parts.hostname and "." in parts.hostname)
            self.assertIsNone(parts.username)
            self.assertNotIn(url, urls, url)
            urls.add(url)

        # Cross-document SRC-NNN reference closure
        defined = set(ids)
        for rel in ({"SKILL.md"} | EXPECTED_REFERENCES | EXPECTED_ASSETS) - {"references/sources.md"}:
            used = set(re.findall(r"\bSRC-\d{3}\b", (PACKAGE / rel).read_text(encoding="utf-8")))
            self.assertFalse(used - defined, f"Dangling SRC refs in {rel}: {used - defined}")

    def test_07_assets_templates_lightweight_and_clean(self) -> None:
        for rel in sorted(EXPECTED_ASSETS):
            text = (PACKAGE / rel).read_text(encoding="utf-8")
            lines = text.splitlines()
            self.assertTrue(10 <= len(lines) <= 28, f"{rel} has {len(lines)} lines")
            self.assertIn("〈", text, f"{rel} should use dedicated template placeholder markers")
            for bad in ("example.com", "example.org", "10.1234/", "[TBD]", "{{"):
                self.assertNotIn(bad, text, f"{rel} should not contain residue {bad}")

    def test_08_routing_md_completeness(self) -> None:
        text = (PACKAGE / "tests/routing.md").read_text(encoding="utf-8")
        self.assertNotIn(".." + "/", text)
        for n in range(1, 15):
            self.assertIn(f"`T{n:02d}`", text)
        for n in range(1, 7):
            self.assertIn(f"`B{n:02d}`", text)

    def test_09_report_guard_cli_bidirectional_sync(self) -> None:
        docs = (PACKAGE / "SKILL.md").read_text(encoding="utf-8") + "\n" + (
            PACKAGE / "references/report-contracts.md"
        ).read_text(encoding="utf-8")
        skill_text = (PACKAGE / "SKILL.md").read_text(encoding="utf-8")
        self.assertIn('python3 -I -B "${SKILL_DIR:?}/scripts/report_guard.py"', skill_text)
        self.assertIn("4 > 2 > 1 > 0", skill_text)
        self.assertIn("SEC-*", skill_text)
        for code in ("退出码 4", "退出码 2", "退出码 1", "退出码 0"):
            self.assertIn(code, skill_text)

        implemented: set[str] = set()
        for cmd in guard.COMMANDS:
            self.assertIn(f"report_guard.py\" {cmd}", skill_text)
            help_out = subprocess.check_output(
                [sys.executable, "-I", "-B", str(GUARD_SCRIPT), cmd, "--help"],
                text=True,
            )
            implemented.update(set(re.findall(r"--[a-z][a-z0-9-]*", help_out)) - {"--help"})
        for flag in implemented:
            self.assertIn(flag, docs, f"report_guard flag {flag} missing from docs")

    def test_10_scout_cli_docs_coverage_and_no_ghost_flags(self) -> None:
        skill_text = (PACKAGE / "SKILL.md").read_text(encoding="utf-8")
        self.assertIn('python3 -I -B "${SKILL_DIR:?}/scripts/scout.py"', skill_text)
        self.assertNotIn("python3.12", skill_text)
        self.assertNotIn(" scripts/scout.py", skill_text)
        for code in ("Exit 0", "Exit 2", "Exit 3", "Exit 4"):
            self.assertIn(code, skill_text)

        # Dynamically introspect live scout.py CLI flags across all 4 subcommands
        scout_implemented: set[str] = set()
        for cmd in ("search", "get", "fulltext", "cite-check"):
            self.assertIn(f'scout.py" {cmd}', skill_text)
            help_out = subprocess.check_output(
                [sys.executable, "-I", "-B", str(SCOUT_SCRIPT), cmd, "--help"],
                text=True,
            )
            scout_implemented.update(set(re.findall(r"--[a-z][a-z0-9-]*", help_out)) - {"--help"})
        self.assertEqual(scout_implemented, EXPECTED_SCOUT_FLAGS)

        all_docs = skill_text + "\n" + "\n".join(
            (PACKAGE / rel).read_text(encoding="utf-8") for rel in EXPECTED_REFERENCES
        )
        for flag in scout_implemented:
            self.assertIn(flag, all_docs, f"scout flag {flag} missing from docs")

        # Verify zero ghost flags: every --flag documented in SKILL.md exists in scout or report_guard
        guard_flags = set()
        for cmd in guard.COMMANDS:
            out = subprocess.check_output(
                [sys.executable, "-I", "-B", str(GUARD_SCRIPT), cmd, "--help"], text=True
            )
            guard_flags.update(set(re.findall(r"--[a-z][a-z0-9-]*", out)) - {"--help"})

        known_flags = scout_implemented | guard_flags
        doc_flags = set(re.findall(r"(?<![A-Za-z0-9-])--[a-z][a-z0-9-]*", skill_text))
        self.assertEqual(doc_flags, known_flags, f"CLI flag drift: diff={doc_flags ^ known_flags}")

    def test_11_catalog_self_check_strict(self) -> None:
        proc = subprocess.run(
            [sys.executable, "-I", "-B", str(GUARD_SCRIPT), "catalog", str(PACKAGE), "--strict", "--format", "json"],
            capture_output=True,
            text=True,
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        data = json.loads(proc.stdout)
        self.assertTrue(data["ok"])
        self.assertEqual(data["findings"], [])

    def test_12_isolated_cjk_space_bootstrap(self) -> None:
        scratch = os.environ.get("TMPDIR") or tempfile.gettempdir()
        Path(scratch).mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=scratch) as td:
            root = Path(td).resolve() / "独立 安装" / "research"
            shutil.copytree(PACKAGE, root, ignore=shutil.ignore_patterns("__pycache__"))

            # 1) catalog --strict
            p_cat = subprocess.run(
                [sys.executable, "-I", "-B", str(root / "scripts/report_guard.py"), "catalog", str(root), "--strict", "--format", "json"],
                cwd=td,
                capture_output=True,
                text=True,
            )
            self.assertEqual(p_cat.returncode, 0, p_cat.stdout + p_cat.stderr)

            # 2) report on a minimal valid draft
            sample = Path(td) / "draft.md"
            sample.write_text("# 核查\n\n结论成立（见 [OSV](https://osv.dev/)）。\n", encoding="utf-8")
            p_rep = subprocess.run(
                [sys.executable, "-I", "-B", str(root / "scripts/report_guard.py"), "report", str(sample), "--contract", "auto", "--strict", "--format", "json"],
                cwd=td,
                capture_output=True,
                text=True,
            )
            self.assertEqual(p_rep.returncode, 0, p_rep.stdout + p_rep.stderr)

            # 3) scout.py --help
            p_scout = subprocess.run(
                [sys.executable, "-I", "-B", str(root / "scripts/scout.py"), "--help"],
                cwd=td,
                capture_output=True,
                text=True,
            )
            self.assertEqual(p_scout.returncode, 0, p_scout.stdout + p_scout.stderr)

            # 4) zero __pycache__ polluted inside copied skill package
            self.assertEqual(list(root.rglob("__pycache__")), [])


if __name__ == "__main__":
    unittest.main()
