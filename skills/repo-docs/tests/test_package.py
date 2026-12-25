"""Verify the installed directory without consulting a parent repository."""
import importlib.util
import json
import os
from pathlib import Path
import re
import shlex
import shutil
from urllib.parse import urlsplit
import subprocess
import sys
import tempfile
import unittest

PACKAGE = Path(__file__).resolve().parents[1]
SOURCE_COUNT = 67
SCRIPT = Path("scripts/doc_guard.py")
SPEC = importlib.util.spec_from_file_location("doc_guard", PACKAGE / SCRIPT)
guard = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(guard)


class PackageTests(unittest.TestCase):
    def test_identity_and_license(self):
        entry = (PACKAGE / "SKILL.md").read_text(encoding="utf-8")
        self.assertRegex(entry, r"^---\nname: repo-docs\ndescription: [^\n]+\n---\n")
        self.assertTrue(80 <= len(entry.splitlines()) <= 100)
        ui = (PACKAGE / "agents/openai.yaml").read_text(encoding="utf-8")
        self.assertRegex(ui, r'default_prompt: "[^"]*\$repo-docs\b')
        self.assertIn("policy:\n  allow_implicit_invocation: true", ui)
        license_text = (PACKAGE / "LICENSE").read_text(encoding="utf-8")
        notice = (PACKAGE / "NOTICE").read_text(encoding="utf-8")
        self.assertIn("Copyright (c) 2026 ziyang-c23", license_text)
        self.assertIn("Scope", license_text)
        self.assertIn(license_text.split("\nScope")[0].strip().replace("ziyang-c23", "DeepSeek"), notice)
        self.assertIn("WncFht/agent-maintenance", notice)
        self.assertIn("deepseek-ai/deepseek-harness", notice)

    def test_closed_tree(self):
        runtime = {SCRIPT}
        runtime.update(Path("references", name + ".md") for name in (
            "pages-and-ia", "comments-and-residue", "verification-and-sync",
            "upgrades-and-postmortems", "experiments", "sources", "cases"))
        runtime.update(Path("assets", name + ".md") for name in (
            "tutorial", "module-readme", "upgrade-guide", "postmortem"))
        expected = runtime | {Path(p) for p in (
            "SKILL.md", "LICENSE", "NOTICE", "agents/openai.yaml", "tests/routing.md",
            "tests/test_doc_guard.py", "tests/test_package.py")}
        actual = set()
        for path in PACKAGE.rglob("*"):
            if "__pycache__" in path.parts:
                continue
            self.assertFalse(path.is_symlink(), path)
            self.assertNotIn(".agents", path.relative_to(PACKAGE).parts)
            if path.is_file():
                actual.add(path.relative_to(PACKAGE))
                source = path.read_text(encoding="utf-8")
                self.assertNotIn(".." + "/", source, path)
                self.assertNotRegex(source, r"/(?:Users|home)/[a-zA-Z0-9_-]+", path)
        self.assertEqual(actual, expected)

        for path in PACKAGE.rglob("*.md"):
            _, links = guard.parse(path.read_text(encoding="utf-8"))
            if path.name == "SKILL.md":
                self.assertEqual({Path(url) for _, url in links}, runtime)
            elif path.relative_to(PACKAGE) == Path("references/sources.md"):
                self.assertTrue(links)
                for _, url in links:
                    parts = urlsplit(url)
                    self.assertEqual(parts.scheme, "https")
                    self.assertTrue(parts.hostname and "." in parts.hostname)
                    self.assertIsNone(parts.username)
            else:
                self.assertFalse(links, path)

    def test_source_catalog(self):
        source = (PACKAGE / "references/sources.md").read_text(encoding="utf-8")
        self.assertIn("2026-12-25", source)
        entries = [line for line in source.splitlines() if line.startswith("- SRC-")]
        ids = [line.split()[1] for line in entries]
        self.assertEqual(ids, [f"SRC-{n:03}" for n in range(1, SOURCE_COUNT + 1)])
        urls = set()
        for line in entries:
            self.assertRegex(line, r"^- SRC-\d{3} \[[^\]]+ \([^)]+\)\]\(https://\S+\)$")
            self.assertRegex(line.split("](")[0], (
                r"CC BY|CC0|MIT|Apache-|BSD-|GPL-|BCP 78|公有领域|仅作参考|仅核书目|工作草案"
            ))
            links = guard.parse(line)[1]
            self.assertEqual(len(links), 1)
            url = links[0][1]
            self.assertNotIn(url, urls)
            urls.add(url)
        for path in PACKAGE.rglob("*.md"):
            used = set(re.findall(r"SRC-\d+", path.read_text(encoding="utf-8")))
            self.assertFalse(used - set(ids), path)
        commits = re.findall(r"\b[a-f0-9]{40}\b", (PACKAGE / "NOTICE").read_text(encoding="utf-8"))
        self.assertEqual(len(commits), 2)
        for sha in commits:
            self.assertIn("/tree/" + sha, source)

    def test_skill_md_exit_codes_and_cli_flags_sync(self):
        entry = (PACKAGE / "SKILL.md").read_text(encoding="utf-8")
        exits = next(line for line in entry.splitlines() if line.startswith("退出码"))
        self.assertEqual(re.findall(r"\d+", exits), ["0", "1", "2", "4"])
        flags = set()
        examples = re.findall(r"^python3 .+$", entry, re.M)
        self.assertEqual(len(examples), len(guard.COMMANDS))
        for command, example in zip(guard.COMMANDS, examples):
            args = shlex.split(example)
            self.assertEqual(args[:5], ["python3", "-I", "-B", "${SKILL_DIR:?}/scripts/doc_guard.py", command])
            self.assertIn("${ROOT:?}", args)
            help_text = subprocess.check_output(
                [sys.executable, "-I", "-B", str(PACKAGE / SCRIPT), command, "--help"], text=True)
            available = set(re.findall(r"--[\w-]+", help_text)) - {"--help"}
            self.assertTrue({a for a in args if a.startswith("--")} <= available)
            flags.update(available)
        self.assertEqual(set(re.findall(r"--[a-z][\w-]*", entry)), flags)


    def test_isolated_bootstrap(self):
        scratch = Path(os.environ.get("TMPDIR") or Path.cwd() / "tmp" / "repo-docs-tests")
        scratch.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=scratch) as folder:
            root = Path(folder).resolve() / "单独 安装" / "repo-docs"
            shutil.copytree(PACKAGE, root, ignore=shutil.ignore_patterns("__pycache__", Path(folder).name))
            for command in ("links", "budget", "residue"):
                args = [sys.executable, "-I", "-B", str(root / SCRIPT), command, "--root", str(root),
                        "--format", "json"]
                if command == "residue":
                    args.append("--include-code")
                proc = subprocess.run(args, cwd=folder, capture_output=True, text=True)
                self.assertEqual(proc.returncode, 0, proc)
                result = json.loads(proc.stdout)
                suffixes = {".md", ".py", ".yaml"} if command == "residue" else {".md"}
                self.assertEqual(result["scanned"], sum(p.suffix in suffixes for p in root.rglob("*")))
                if command == "links":
                    self.assertFalse(result["findings"])
                    self.assertEqual(result["skipped_external"], SOURCE_COUNT)
                if command == "residue":
                    self.assertTrue(all(i["advisory_only"] for i in result["findings"]))
