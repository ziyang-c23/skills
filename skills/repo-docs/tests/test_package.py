"""Verify the installed directory without consulting a parent repository."""
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

PACKAGE = Path(__file__).resolve().parents[1]
SCRIPT = Path("scripts/doc_guard.py")
SPEC = importlib.util.spec_from_file_location("doc_guard", PACKAGE / SCRIPT)
guard = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(guard)


class PackageTests(unittest.TestCase):
    def test_identity_and_license(self):
        entry = (PACKAGE / "SKILL.md").read_text(encoding="utf-8")
        self.assertRegex(entry, r"^---\nname: repo-docs\ndescription: [^\n]+\n---\n")
        self.assertTrue(75 <= len(entry.splitlines()) <= 110)
        ui = (PACKAGE / "agents/openai.yaml").read_text(encoding="utf-8")
        self.assertRegex(ui, r'default_prompt: "[^"]*\$repo-docs\b')
        self.assertIn("Copyright (c) 2026 DeepSeek", (PACKAGE / "LICENSE").read_text(encoding="utf-8"))
        self.assertIn("WncFht/agent-maintenance", (PACKAGE / "NOTICE").read_text(encoding="utf-8"))

    def test_closed_tree(self):
        runtime = {SCRIPT}
        for folder in ("references", "assets"):
            runtime.update(path.relative_to(PACKAGE) for path in (PACKAGE / folder).glob("*.md"))
        self.assertEqual(len(runtime), 10)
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
            else:
                self.assertFalse(links, path)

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
                self.assertGreaterEqual(result["scanned"], 11)
                if command == "links":
                    self.assertFalse(result["findings"])
                if command == "residue":
                    self.assertTrue(all(i["advisory_only"] for i in result["findings"]))
