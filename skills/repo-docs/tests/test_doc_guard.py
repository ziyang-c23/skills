"""Exercise the public CLI in a fresh tree, including its read-only contract."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from urllib.parse import quote

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "doc_guard.py"


def snapshot(root):
    return {p.relative_to(root): (p.lstat().st_mtime_ns,
                                 os.readlink(p) if p.is_symlink() else p.read_bytes() if p.is_file() else None)
            for p in root.rglob("*")}


class GuardTests(unittest.TestCase):
    def setUp(self):
        scratch = Path(os.environ.get("TMPDIR") or Path.cwd() / "tmp" / "repo-docs-tests")
        scratch.mkdir(parents=True, exist_ok=True)
        temp = tempfile.TemporaryDirectory(dir=scratch)
        self.addCleanup(temp.cleanup)
        self.parent = Path(temp.name).resolve()
        self.root = self.parent / "独立 项目"
        self.root.mkdir()

    def put(self, name, content):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
        return path

    def run_cli(self, command, *args, code=0, fmt="json"):
        before = snapshot(self.parent)
        proc = subprocess.run([sys.executable, "-I", "-B", str(SCRIPT), command, "--root", str(self.root),
                               "--format", fmt, *args], cwd=self.parent, capture_output=True, text=True)
        self.assertEqual(before, snapshot(self.parent))
        self.assertEqual(proc.returncode, code, proc)
        self.assertNotIn("Traceback", proc.stderr)
        if fmt == "text":
            return proc.stdout + proc.stderr
        data = json.loads(proc.stdout)
        self.assertEqual(data["exit_code"], code)
        self.assertEqual(data["schema_version"], 1)
        self.assertEqual(data["ok"], code == 0)
        return data

    def findings(self, *args, **kwargs):
        return self.run_cli(*args, **kwargs)["findings"]

    def test_unicode_gfm_and_directory(self):
        self.put("指南/README.md", "# 中文：标题！\n## Foo & Bar\n## Foo & Bar\n"
                 "## Foo & Bar\n## A - B\n## `a_b` **API**\nTitle\n===\n"
                 '<a name="Case"></a><span id="小节"></span>')
        anchors = [quote("中文标题"), "foo--bar", "foo--bar-1", "foo--bar-2", "a---b",
                   "a_b-api", "title", "Case", "小节"]
        self.put("index.md", "\n".join(f"[x](指南/#{a})" for a in anchors))
        self.assertFalse(self.findings("links"))

    def test_collision_and_case(self):
        self.put("x.md", "# A\n# A 1\n# A\n[x](#a-2) [y](#A) [z](#a-3)")
        self.assertEqual([i["kind"] for i in self.findings("links", code=1)], ["BROKEN_ANCHOR"] * 2)

    def test_missing_and_empty(self):
        (self.root / "folder").mkdir()
        self.put("x.md", "[x](folder/)\n![y](missing.png)\n[z](#)\n[a](#absent)")
        self.assertEqual([i["kind"] for i in self.findings("links", code=1)],
                         ["MISSING_README", "BROKEN_LINK", "EMPTY_ANCHOR", "BROKEN_ANCHOR"])

    def test_excluded_markdown(self):
        self.put("x.md", "````py\n# Ghost\n```\n[x](bad)\n````\n~~~\n<img src='bad'>\n~~~\n"
                 "    [x](bad)\n<!--\n[x](bad)\n-->\n`[x](bad)`\n[x](#ghost)")
        result = self.findings("links", code=1)
        self.assertEqual([(i["kind"], i["line"]) for i in result], [("BROKEN_ANCHOR", 14)])

    def test_reference_html_spaces_query_and_external(self):
        self.put("a b.md", "# Anchor")
        self.put("item(1).png", "")
        self.put("x.md", '[r]: <a b.md#anchor>\n![x](item(1).png#part)\n'
                 '<a href="a%20b.md?x=1#anchor">x</a>\n[x](https://invalid.test) [y](mailto:x)')
        result = self.run_cli("links", "--inbound", "a b.md")
        self.assertEqual(result["skipped_external"], 2)
        self.assertEqual([i["line"] for i in result["findings"]], [1, 3])

    def test_directory_subtree_and_readme_alias(self):
        self.put("dir/readme.md", "# 测试")
        self.put("dir/sub/x.md", "# X")
        self.put("index.md", "[a](dir/#测试)\n[b](dir/sub/x.md?plain=1#L1)")
        self.assertEqual(len(self.findings("links", "--inbound", "dir")), 2)
        self.assertEqual(len(self.findings("links", "--inbound", "dir/readme.md")), 1)

    def test_inbound_removed(self):
        self.put("sub/unchanged.md", "[x](" + ".." + "/old.md#gone)")
        self.assertEqual({i["kind"] for i in self.findings("links", "--inbound", "old.md", code=1)},
                         {"INBOUND", "BROKEN_LINK"})

    def test_escape_and_priority(self):
        self.put("x.md", "[a](missing) [b](%2E%2E/out) [c](file:///private) [d](/absolute)")
        result = self.findings("links", code=4)
        self.assertEqual(sum(i["kind"] == "OUTSIDE_ROOT" for i in result), 3)
        self.findings("links", "--inbound", "..", code=4)
        self.findings("budget", "--hard", ".." + "/x=1", code=4)

    def test_outside_symlink(self):
        outside = self.parent / "outside"
        outside.mkdir()
        (outside / "x.md").write_bytes(b"\xff")
        (self.root / "alias").symlink_to(outside, target_is_directory=True)
        (self.root / "other.md").symlink_to(outside / "x.md")
        self.put("a.md", "[x](alias/x.md)")
        for command in ("links", "budget", "residue"):
            self.assertTrue(self.findings(command, code=4))

    def test_invalid_encoding(self):
        self.put("x.md", "").write_bytes(b"\xff")
        self.findings("links", code=2)

    def test_budget(self):
        self.put("a.md", "中　文\t\n`x` ")
        self.assertEqual(self.findings("budget")[0]["count"], 5)
        self.findings("budget", "--hard", "a.md=5")
        self.findings("budget", "--hard", "./a.md=4", code=1)
        self.assertEqual(self.findings("budget", "--hard", "gone.md=5", code=1)[0]["kind"],
                         "MISSING_BUDGET_FILE")

    def test_policy_and_glob(self):
        for path in ("docs/x.md", "docs/sub/y.md", "z.md"):
            self.put(path, "abc")
        self.put("doc-policy.json", '{"hard_limits":{"z.md":1},"soft_limits":{"docs/**/*.md":2}}')
        self.findings("budget", code=1)
        rows = self.findings("budget", "--hard", "z.md=3", "--soft", "docs/*.md=1")
        self.assertEqual(sum(i.get("advisory_only", False) for i in rows), 3)

    def test_policy_discovery(self):
        self.put("x.md", "abc")
        self.put("scripts/doc-policy.json", '{"version":1,"hard_limits":{"x.md":2}}')
        self.put("doc-policy.json", '{"hard_limits":{"x.md":3}}')
        self.findings("budget", code=1)
        self.findings("budget", "--policy", "doc-policy.json")
        self.put("scripts/doc-policy.json", '{"version":true}')
        self.findings("budget", code=2)

    def test_malformed_policy(self):
        for value in ("true", "0", "-1", "2.5", '"4"', "null", "["):
            self.put("policy", '{"hard_limits":{"x.md":' + value + '}}')
            self.findings("budget", "--policy", "policy", code=2)
        self.findings("budget", "--hard", "x.md=n", code=2)
        self.run_cli("links", "--unknown", fmt="text", code=2)

    def test_advisory(self):
        self.put("x.md", "上一轮讨论\n上一步\nRFC 2119\nAs discussed")
        self.put(".hidden/x.py", "# next PR")
        rows = self.findings("residue")
        self.assertEqual([r["line"] for r in rows], [1, 4])
        self.assertTrue(all(r["advisory_only"] for r in rows))
        self.assertEqual(len(self.findings("residue", "--include-code")), 3)

    def test_redacted(self):
        fake = "example" * 4
        self.put("x.md", "/" + "home/" + fake + "/x\n" + "token=" + fake + "\n"
                 + "-----BEGIN " + "PRIVATE KEY-----\n" + "ghp_" + fake)
        rows = self.findings("residue", code=4)
        self.assertEqual(len(rows), 4)
        self.assertNotIn(fake, str(rows))
        self.assertNotIn(fake, self.run_cli("residue", code=4, fmt="text"))

    def test_route_and_relative_path(self):
        name = "api/users/guide.md"
        self.put(name, "GET /api/users/me\nhttps://example.com/" + "home/docs\n[broken](missing)")
        self.assertFalse(self.findings("residue"))
        self.assertEqual(self.findings("links", code=1)[0]["path"], name)
        self.assertEqual(self.findings("budget")[0]["path"], name)

    def test_platform_paths(self):
        paths = ["/" + "Users/", "file:///" + "Users/", "/" + "home/", "c:" + "\\users\\"]
        self.put("x.md", "\n".join(p + "sample_user" for p in paths))
        rows = self.findings("residue", code=4)
        self.assertEqual([i["line"] for i in rows], [1, 2, 3, 4])
        self.assertNotIn("sample_user", str(rows))

    def test_inline_backticks_and_comments(self):
        self.put("x.md", "```inline``` then text\n[x](missing)\nUse `<!--` here.\n"
                 "[y](missing)\n<!-- [ignored](bad) --> [z](missing)\n")
        self.assertEqual([r["line"] for r in self.findings("links", code=1)], [2, 4, 5])

    def test_nested_list(self):
        self.put("x.md", "    - [code](ignored)\n\n- top\n    - [x](bad)\n    1. [y](%2e%2e/out)")
        self.assertEqual([(r["line"], r["kind"]) for r in self.findings("links", code=4)],
                         [(4, "BROKEN_LINK"), (5, "OUTSIDE_ROOT")])

    def test_badge_titles_and_empty(self):
        self.put("img.png", "")
        self.put("x.md", """[![CI](img.png)](broken)
[![CI](missing.png)](img.png)
[x](bad "don't miss")
[y](bad 'say "yes"')
[empty]()
[ok](img.png "don't miss")
""")
        self.assertEqual([r["line"] for r in self.findings("links", code=1)], [1, 2, 3, 4, 5])

    def test_env_references_and_literals(self):
        self.put("x.py", "api_key = os.environ['API_KEY']\ntoken = process.env.TOKEN\n"
                 "secret = os.getenv('TOKEN')\npassword = settings.password")
        self.assertFalse(self.findings("residue", "--include-code"))
        self.put("x.md", "token=" + "sample_value\ntoken=" + '"process.env.TOKEN"')
        self.assertEqual(len(self.findings("residue", "--include-code", code=4)), 2)

    def test_frontmatter_and_setext(self):
        self.put("x.md", "---\nname: test\ndescription: hello world\n---\nReal\n---\n"
                 "[a](#description-hello-world)\n[b](#real)")
        self.assertEqual([r["line"] for r in self.findings("links", code=1)], [7])

    def test_read_error_context_and_priority(self):
        self.put("bad.md", "").write_bytes(b"\xff")
        self.put("good.md", "# X")
        for command in ("links", "residue", "budget"):
            result = self.run_cli(command, code=2)
            self.assertEqual(result["findings"][0]["path"], "bad.md")
            self.assertEqual(result["scanned"], 1)
        (self.root / "outside").symlink_to(self.parent)
        for command in ("links", "residue", "budget"):
            rows = self.findings(command, code=4)
            self.assertTrue({"OUTSIDE_ROOT", "READ_ERROR"} <= {r["kind"] for r in rows})

    def test_token_families(self):
        fake = "ABCD" * 6
        self.put("x.md", "\n".join(prefix + fake for prefix in
                                  ("AKIA", "Bearer ", "sk-proj-", "github_pat_", "ghp_")))
        rows = self.findings("residue", code=4)
        self.assertEqual([r["kind"] for r in rows], ["CREDENTIAL"] * 5)
        self.assertNotIn(fake, str(rows))

    def test_bom_frontmatter_and_nfc(self):
        self.put("x.md", "\ufeff---\r\nname: x\r\n---\r\n## Cafe\u0301\r\n## Café\r\n"
                 "## 概述（第一版）【草案】、&amp;测试\n<a id='e\u0301'></a>\n"
                 "[a](#café) [b](#cafe%CC%81-1) [c](#概述第一版草案测试) [d](#é)\n[bad](#name-x)")
        self.assertEqual([(r["line"], r["kind"]) for r in self.findings("links", code=1)],
                         [(9, "BROKEN_ANCHOR")])

    def test_quote_fence_and_list_continuation(self):
        self.put("x.md", "> ```\n> [code](ignore)\n> ```\n- text\n    [link](bad)\n"
                 "      [code](ignore)\n\n> ~~~\n> [code](ignore)\n[link](bad)")
        self.assertEqual([r["line"] for r in self.findings("links", code=1)], [5, 10])

    def test_removed_directory_and_readme(self):
        self.put("index.md", "[a](gone/#x)\n[b](gone/child.md)\n[c](gone2/)\n[d](gone)")
        for old, lines in (("gone/", [1, 2, 4]), ("gone/README.md", [1])):
            rows = self.findings("links", "--inbound", old, code=1)
            self.assertEqual([r["line"] for r in rows if r["kind"] == "INBOUND"], lines)
            self.assertEqual(sum(r["kind"] == "BROKEN_LINK" for r in rows), 4)

    def test_budget_normalizes_before_overrides(self):
        self.put("a.md", "abc")
        self.put("doc-policy.json", '{"hard_limits":{"./a.md":1},"soft_limits":{"./*.md":1}}')
        rows = self.findings("budget", "--hard", "a.md=1", "--hard", "./a.md=2", "--hard", "a.md=3",
                             "--soft", "*.md=1", "--soft", "./*.md=2", "--soft", "*.md=3")
        self.assertEqual([r["kind"] for r in rows], ["COUNT"])
        self.put("doc-policy.json", '{"hard_limits":{"a.md":1,"./a.md":2}}')
        self.findings("budget", code=2)

    def test_zero_coverage(self):
        self.put("x.py", "")
        for command in ("links", "budget", "residue"):
            result = self.run_cli(command, code=2)
            self.assertEqual(result["scanned"], 0)
            self.assertEqual(result["findings"][0]["kind"], "NO_FILES_SCANNED")
            self.assertIn("NO_FILES_SCANNED", self.run_cli(command, fmt="text", code=2))
        self.assertEqual(self.run_cli("residue", "--include-code")["scanned"], 1)

    def test_json_errors_and_no_abbreviation(self):
        for option in ("", "  ", str(self.parent / "private_missing")):
            rows = self.findings("links", "--root", option, code=2)
            self.assertEqual(rows[0]["kind"], "INVALID_ROOT")
            self.assertNotIn("private_missing", str(rows))
        self.put("x.md", "")
        for command, flag in (("links", "--inb=x"), ("budget", "--har=x.md=2"),
                              ("residue", "--include"), ("bad", "--format=json")):
            rows = self.findings(command, flag, code=2)
            self.assertEqual(rows[0]["kind"], "INVALID_ARGUMENTS")

    def test_config_references_and_quoted_literals(self):
        values = ["options.token", "cfg.token", '"options.token"', "other.value", "cfg.token.extra"]
        self.put("x.py", "\n".join("token=" + value for value in values))
        self.assertEqual([r["line"] for r in self.findings("residue", "--include-code", code=4)], [3, 4, 5])

    def test_literal_quote_inside_fence_and_link_positions(self):
        self.put("x.md", "```\n> [code](bad)\n```\n[a](z?private) [b](a)")
        rows = self.findings("links", code=1)
        self.assertEqual([(r["line"], r["link"]) for r in rows], [(4, 1), (4, 2)])
        self.assertNotIn("private", str(rows))
