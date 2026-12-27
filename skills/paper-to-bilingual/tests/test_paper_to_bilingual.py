#!/usr/bin/env python3
"""Offline unit tests for the standalone paper-to-bilingual skill.

Pure Python 3.11+ standard library; works from any working directory,
without TMPDIR, without git, and without third-party packages.
"""

from __future__ import annotations

import base64
import gzip
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import unittest
from pathlib import Path

SKILL_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = SKILL_ROOT / "scripts"
BUILD_SCRIPT = SCRIPTS_DIR / "build_bilingual.py"
CHECK_SCRIPT = SCRIPTS_DIR / "check_bilingual.py"
TEMPLATE_MD = SKILL_ROOT / "assets" / "bilingual-template.md"
KATEX_ARCHIVE = SKILL_ROOT / "assets" / "katex-0.16.22.tar.gz"

sys.path.insert(0, str(SCRIPTS_DIR))
import build_bilingual  # noqa: E402
import check_bilingual  # noqa: E402

# Minimal valid 1x1 transparent PNG.
TINY_PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
)


def _clean_env(extra: dict[str, str] | None = None) -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if k not in ("TMPDIR", "TMP", "TEMP", "CHROME")}
    if extra:
        env.update(extra)
    return env


def _run_py(
    script: Path,
    args: list[str],
    cwd: Path | None = None,
    env: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-I", "-B", str(script), *args],
        cwd=str(cwd) if cwd else None,
        env=env if env is not None else _clean_env(),
        capture_output=True,
        text=True,
    )


class TestParserAndMarkdown(unittest.TestCase):
    def test_template_parses_and_passes_strict_check(self) -> None:
        text = TEMPLATE_MD.read_text(encoding="utf-8")
        doc = build_bilingual.parse_document(text, TEMPLATE_MD)
        self.assertGreaterEqual(len(doc.sections), 4)
        self.assertGreaterEqual(len(doc.pairs), 5)
        errors, warnings, summary = check_bilingual.check(doc, artifacts=False)
        self.assertEqual(errors, [])
        self.assertEqual(warnings, [])
        self.assertEqual(summary["status"], "ok")

    def test_code_fences_protect_fake_markers_and_headings(self) -> None:
        sample = """---
title_en: Fence Safety
title_zh: 围栏安全测试
layout: split
---

## 1. Demo / 1. 示例

<!-- EN -->
This paragraph shows literal markers inside both backtick and tilde fences:

```markdown
<!-- EN -->
## Fake Heading
TODO: not a real placeholder
![fake](does-not-exist.png)
<!-- ZH -->
```

~~~text
<!-- ZH -->
50\\% and a\\_b and A \\& B
~~~

<!-- ZH -->
本段在反引号与波浪线代码围栏内展示字面标记，外层解析器不应被干扰：

```markdown
<!-- EN -->
## 假标题
TODO: 非真实占位符
![fake](does-not-exist.png)
<!-- ZH -->
```

~~~text
<!-- EN -->
50\\% and a\\_b and A \\& B
~~~
"""
        doc = build_bilingual.parse_document(sample, Path("demo.md"))
        self.assertEqual(len(doc.sections), 1)
        self.assertEqual(len(doc.pairs), 1)
        errors, warnings, _ = check_bilingual.check(doc, artifacts=False)
        self.assertEqual(errors, [])
        self.assertEqual(warnings, [])

        rendered = build_bilingual.md_to_html(doc.pairs[0].en)
        self.assertIn("<pre><code class=\"language-markdown\">", rendered)
        self.assertIn("&lt;!-- EN --&gt;", rendered)
        self.assertIn(r"50\%", rendered)
        self.assertIn(r"a\_b", rendered)

    def test_parser_rejects_structural_violations(self) -> None:
        bad_cases = [
            # Content outside language block
            "## 1. A / 1. 甲\nstray text\n<!-- EN -->\na\n<!-- ZH -->\n甲\n",
            # Empty block
            "## 1. A / 1. 甲\n<!-- EN -->\n\n<!-- ZH -->\n甲\n",
            # Consecutive identical blocks
            "## 1. A / 1. 甲\n<!-- EN -->\na\n<!-- EN -->\nb\n<!-- ZH -->\n甲\n",
            # Unpaired block at EOF
            "## 1. A / 1. 甲\n<!-- EN -->\na\n",
            # Unclosed code fence
            "## 1. A / 1. 甲\n<!-- EN -->\n```python\nx = 1\n<!-- ZH -->\n甲\n",
            # Invalid layout
            "---\nlayout: grid\n---\n## 1. A / 1. 甲\n<!-- EN -->\na\n<!-- ZH -->\n甲\n",
            # Invalid source_lang
            "---\nsource_lang: fr\n---\n## 1. A / 1. 甲\n<!-- EN -->\na\n<!-- ZH -->\n甲\n",
        ]
        for idx, case in enumerate(bad_cases):
            with self.subTest(case=idx):
                with self.assertRaises(build_bilingual.BilingualError):
                    build_bilingual.parse_document(case, Path(f"bad-{idx}.md"))

    def test_math_escapes_table_pipes_and_no_private_macros(self) -> None:
        m_piz = "\\" + "Piz"
        m_ba = "\\" + "ba"
        md = (
            "Rate is $50\\%$ with $a\\_b$ and $A \\& B$, plus inline `50\\% $x$`.\n\n"
            "$$\\mathcal{L} = \\sum_i x_i * y_i$$\n\n"
            f"Private macros like {m_piz} and {m_ba} must stay untouched by default.\n\n"
            "| Metric | Formula | Value |\n"
            "| --- | :---: | ---: |\n"
            "| Prob | $P(y|x)$ | **0.91** |\n"
            "| Code | `a|b` | 12 |\n"
        )
        out = build_bilingual.md_to_html(md)
        self.assertIn(r"$50\%$", out)
        self.assertIn(r"$a\_b$", out)
        self.assertIn(r"$A \&amp; B$", out)
        self.assertIn(r"<code>50\% $x$</code>", out)
        self.assertIn(r"$$\mathcal{L} = \sum_i x_i * y_i$$", out)
        self.assertNotIn("π0", out)
        self.assertIn(m_piz, out)
        self.assertIn(m_ba, out)
        self.assertIn('<div class="table-wrap"><table>', out)
        self.assertIn("$P(y|x)$", out)
        self.assertIn("<code>a|b</code>", out)
        # Ensure each tbody row has exactly 3 cells (math & code pipes did not split cells).
        tbody = out.split("<tbody>", 1)[1].split("</tbody>", 1)[0]
        rows = re.findall(r"<tr>(.*?)</tr>", tbody, flags=re.DOTALL)
        self.assertEqual(len(rows), 2)
        for row in rows:
            self.assertEqual(len(re.findall(r"<td\b", row)), 3)

    def test_explicit_macros_json_expansion(self) -> None:
        md = "Inline $\\vecx + 1$ and code `\\vecx`."
        out = build_bilingual.md_to_html(md, macros={"\\vecx": "\\mathbf{x}"})
        self.assertIn(r"$\mathbf{x} + 1$", out)
        self.assertIn(r"<code>\vecx</code>", out)

    def test_unsafe_link_scheme_neutralized(self) -> None:
        out = build_bilingual.md_to_html("[click](javascript:alert(1))")
        self.assertNotIn("javascript:", out)
        self.assertIn('href="#"', out)


class TestBuildAndCheckCLI(unittest.TestCase):
    def test_end_to_end_assets_figure_merge_collision_and_migration(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            src_dir = root / "paper input"
            (src_dir / "figs_a").mkdir(parents=True)
            (src_dir / "figs_b").mkdir(parents=True)
            (src_dir / "shared").mkdir(parents=True)
            (src_dir / "figs_a" / "chart.png").write_bytes(TINY_PNG)
            (src_dir / "figs_b" / "chart.png").write_bytes(TINY_PNG + b"\x00")
            (src_dir / "shared" / "overview.png").write_bytes(TINY_PNG)

            source_md = src_dir / "my-paper.md"
            original_content = """---
title_en: Symmetric Figure & Asset Test
title_zh: 对称插图与资产测试
authors: Alice, Bob
venue: TestConf
year: "2026"
source_lang: zh
layout: split
---

## 1. 概述 / 1. Overview

<!-- ZH -->
本段测试中文原文优先排版，以及同图配对合并为通栏图注的功能，确保公式 $50\\%$ 与列表正常渲染。

- 要点一：零第三方依赖
- 要点二：离线自包含

<!-- EN -->
This paragraph tests Chinese-source-first layout and same-figure full-width merging, ensuring formulas like $50\\%$ and lists render properly.

- Point 1: zero third-party dependencies
- Point 2: offline self-contained

<!-- ZH -->
![系统框架图](shared/overview.png)

*图 1：系统框架图中文图注。*

<!-- EN -->
![System overview](shared/overview.png)

*Figure 1: English caption for the system overview.*

<!-- ZH -->
对比图 A ![图A](figs_a/chart.png) 与图 B ![图B](figs_b/chart.png) 的实验结果。

<!-- EN -->
Compare panel A ![Panel A](figs_a/chart.png) with panel B ![Panel B](figs_b/chart.png).

## 参考文献 / References

<!-- ZH -->
[1] A. Researcher. *A Long Reference Title Written Purely in English for Citation Fidelity Testing*. Journal of Tests, 2026.

<!-- EN -->
[1] A. Researcher. *A Long Reference Title Written Purely in English for Citation Fidelity Testing*. Journal of Tests, 2026.
"""
            source_md.write_text(original_content, encoding="utf-8")
            before_bytes = source_md.read_bytes()

            out_dir = root / "out edition"
            log_file = root / "build.json"

            # 1. Self-contained build (no --shared-assets-dir): copies all images.
            res = _run_py(
                BUILD_SCRIPT,
                [
                    str(source_md),
                    "--output-dir",
                    str(out_dir),
                    "--formats",
                    "md,html",
                    "--log-path",
                    str(log_file),
                    "--strict",
                ],
                cwd=root,
            )
            self.assertEqual(res.returncode, 0, msg=res.stderr)
            payload = json.loads(res.stdout)
            self.assertEqual(payload["sections"], 2)
            self.assertEqual(payload["pairs"], 4)
            self.assertTrue(log_file.is_file())
            self.assertEqual(source_md.read_bytes(), before_bytes)

            html_path = out_dir / "my-paper.html"
            migrated_md = out_dir / "my-paper.md"
            self.assertTrue(html_path.is_file())
            self.assertTrue(migrated_md.is_file())
            self.assertTrue((out_dir / "assets" / "katex" / "katex.min.js").is_file())
            self.assertTrue((out_dir / "assets" / "katex" / "katex.min.css").is_file())
            self.assertTrue((out_dir / "assets" / "shared" / "overview.png").is_file())

            html_text = html_path.read_text(encoding="utf-8")
            self.assertIn('class="bilingual-figure"', html_text)
            self.assertIn('class="figure-caption-pair"', html_text)
            self.assertIn('class="layout-split source-zh"', html_text)
            self.assertIn("Chinese source + English translation", html_text)
            # ZH column must appear before EN column inside .pair.
            pair_chunk = html_text.split('<div class="pair">', 1)[1]
            self.assertLess(pair_chunk.index('class="lang zh"'), pair_chunk.index('class="lang en"'))

            # Check deterministic collision naming when two different files share a basename under assets/.
            # Here figs_a/chart.png -> assets/figs_a/chart.png and figs_b/chart.png -> assets/figs_b/chart.png.
            self.assertTrue((out_dir / "assets" / "figs_a" / "chart.png").is_file())
            self.assertTrue((out_dir / "assets" / "figs_b" / "chart.png").is_file())

            # Validate migrated self-contained output strictly (even after moving out_dir!).
            moved_dir = root / "moved edition"
            shutil.move(str(out_dir), str(moved_dir))
            chk = _run_py(
                CHECK_SCRIPT,
                [
                    str(moved_dir / "my-paper.md"),
                    "--output-dir",
                    str(moved_dir),
                    "--artifacts",
                    "--formats",
                    "md,html",
                    "--strict",
                    "--json",
                ],
                cwd=root,
            )
            self.assertEqual(chk.returncode, 0, msg=chk.stdout + chk.stderr)
            chk_data = json.loads(chk.stdout)
            self.assertEqual(chk_data["status"], "ok")
            self.assertEqual(chk_data["errors"], 0)
            self.assertEqual(chk_data["warnings"], 0)

            # 2. Shared assets dir mode: shared/overview.png stays relative, not copied.
            out_shared = root / "out-shared"
            res_shared = _run_py(
                BUILD_SCRIPT,
                [
                    str(source_md),
                    "--output-dir",
                    str(out_shared),
                    "--formats",
                    "html",
                    "--no-katex",
                    "--shared-assets-dir",
                    str(src_dir / "shared"),
                ],
                cwd=root,
            )
            self.assertEqual(res_shared.returncode, 0, msg=res_shared.stderr)
            self.assertFalse((out_shared / "assets" / "shared" / "overview.png").exists())
            self.assertFalse((out_shared / "assets" / "katex").exists())
            shared_html = (out_shared / "my-paper.html").read_text(encoding="utf-8")
            self.assertIn("../paper input/shared/overview.png", shared_html)

    def test_deterministic_hash_on_same_relative_collision(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "assets").mkdir()
            (root / "assets" / "dup.png").write_bytes(TINY_PNG)
            (root / "dup.png").write_bytes(TINY_PNG + b"\x01")
            md = "![a](assets/dup.png) and ![b](dup.png)"
            out1 = root / "o1"
            out2 = root / "o2"
            out1.mkdir()
            out2.mkdir()
            m1, map1 = build_bilingual._copy_referenced_assets(md, root, out1)
            m2, map2 = build_bilingual._copy_referenced_assets(md, root, out2)
            self.assertEqual(m1, [])
            self.assertEqual(m2, [])
            self.assertEqual(map1, map2)
            self.assertNotEqual(map1["assets/dup.png"], map1["dup.png"])

    def test_safe_tar_rejects_traversal_and_symlink(self) -> None:
        import io

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            bad_trav = root / "trav.tar.gz"
            with tarfile.open(bad_trav, "w:gz") as tf:
                ti = tarfile.TarInfo("katex/../../evil.txt")
                data = b"bad"
                ti.size = len(data)
                tf.addfile(ti, io.BytesIO(data))
            with self.assertRaises(build_bilingual.BilingualError):
                build_bilingual._safe_extract_katex_archive(bad_trav, root / "out1")

            bad_sym = root / "sym.tar.gz"
            with tarfile.open(bad_sym, "w:gz") as tf:
                ti = tarfile.TarInfo("katex/link.js")
                ti.type = tarfile.SYMTYPE
                ti.linkname = "/etc/passwd"
                tf.addfile(ti)
            with self.assertRaises(build_bilingual.BilingualError):
                build_bilingual._safe_extract_katex_archive(bad_sym, root / "out2")

    def test_missing_chrome_pdf_returns_nonzero_while_html_succeeds(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            out_dir = root / "out"
            # HTML-only works even with empty PATH and no CHROME.
            ok_env = _clean_env({"PATH": ""})
            res_html = _run_py(
                BUILD_SCRIPT,
                [str(TEMPLATE_MD), "--output-dir", str(out_dir), "--formats", "md,html"],
                cwd=root,
                env=ok_env,
            )
            self.assertEqual(res_html.returncode, 0, msg=res_html.stderr)

            # Requesting PDF with an empty PATH and non-existent --chrome must fail non-zero.
            # Also patch candidate check via a subprocess invoking build() with non-existent chrome?
            # Use a stub script that clears PATH & overrides find_chrome to simulate no Chrome host.
            probe = (
                "import sys; sys.path.insert(0, sys.argv[1]); "
                "import build_bilingual as b; "
                "b.find_chrome = lambda explicit=None: (_ for _ in ()).throw("
                "b.BilingualError('Chrome/Chromium not found; PDF was not generated.')); "
                "raise SystemExit(b.main([sys.argv[2], '--output-dir', sys.argv[3], '--formats', 'md,html,pdf']))"
            )
            res_pdf = subprocess.run(
                [sys.executable, "-I", "-B", "-c", probe, str(SCRIPTS_DIR), str(TEMPLATE_MD), str(out_dir)],
                cwd=str(root),
                env=ok_env,
                capture_output=True,
                text=True,
            )
            self.assertNotEqual(res_pdf.returncode, 0)
            self.assertIn("PDF", res_pdf.stderr)

    def test_check_bilingual_artifacts_errors_json_exit2_and_symlinks(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            work = root / "work"
            work.mkdir()
            src = work / "draft.md"
            src.write_text(TEMPLATE_MD.read_text(encoding="utf-8"), encoding="utf-8")

            # Missing HTML artifact MUST be an Error (Exit 1), even without --strict!
            res_missing = _run_py(
                CHECK_SCRIPT,
                [str(src), "--artifacts", "--formats", "html", "--json"],
                cwd=root,
            )
            self.assertEqual(res_missing.returncode, 1)
            data_missing = json.loads(res_missing.stdout)
            self.assertGreaterEqual(data_missing["errors"], 1)

            # Empty HTML artifact MUST also be an Error (Exit 1).
            (work / "draft.html").write_text("", encoding="utf-8")
            res_empty = _run_py(
                CHECK_SCRIPT,
                [str(src), "--artifacts", "--formats", "html", "--json"],
                cwd=root,
            )
            self.assertEqual(res_empty.returncode, 1)

            # Exit 2 paths MUST emit valid JSON when --json is passed (including allow_abbrev=False!).
            for bad_args in (
                [str(root / "nonexistent.md"), "--json"],
                [str(src), "--formats", "docx", "--json"],
                [str(src), "--art", "--json"],  # Abbreviated flag rejected by allow_abbrev=False
            ):
                with self.subTest(bad_args=bad_args):
                    res_e2 = _run_py(CHECK_SCRIPT, bad_args, cwd=root)
                    self.assertEqual(res_e2.returncode, 2)
                    parsed = json.loads(res_e2.stdout)
                    self.assertEqual(parsed["status"], "error")
                    self.assertGreaterEqual(parsed["errors"], 1)

            # Escaping symlink check.
            outside_img = root / "secret.png"
            outside_img.write_bytes(TINY_PNG)
            escape_link = work / "escape.png"
            os.symlink(outside_img, escape_link)
            sym_md = work / "sym.md"
            sym_md.write_text(
                "---\ntitle_en: S\ntitle_zh: 软链\n---\n\n## 1. A / 1. 甲\n\n"
                "<!-- EN -->\n![x](escape.png)\n\n<!-- ZH -->\n![图](escape.png)\n",
                encoding="utf-8",
            )
            res_sym = _run_py(CHECK_SCRIPT, [str(sym_md), "--json"], cwd=root)
            self.assertEqual(res_sym.returncode, 1)
            self.assertIn("escapes", res_sym.stdout)

            # Check pure read-only behavior on draft.md directory.
            before_files = sorted(p.name for p in work.iterdir())
            _run_py(CHECK_SCRIPT, [str(src), "--json"], cwd=root)
            after_files = sorted(p.name for p in work.iterdir())
            self.assertEqual(before_files, after_files)

    def test_chinese_short_heuristic_skips_math_code_and_catches_real_prose(self) -> None:
        sample = """---
title_en: Heuristic Test
title_zh: 启发式测试
---

## 1. Equations / 1. 公式

<!-- EN -->
$$\\sum_{i=1}^{N} \\alpha_i x_i + \\beta_i y_i + \\gamma_i z_i + \\delta_i w_i + \\epsilon_i u_i$$

<!-- ZH -->
$$\\sum_{i=1}^{N} \\alpha_i x_i + \\beta_i y_i + \\gamma_i z_i + \\delta_i w_i + \\epsilon_i u_i$$

## 2. Long Prose / 2. 长正文

<!-- EN -->
This is a genuinely long English academic paragraph with well over fifteen plain prose words that should trigger a warning when the Chinese translation is nearly empty.

<!-- ZH -->
简短。
"""
        doc = build_bilingual.parse_document(sample, Path("h.md"))
        errors, warnings, _ = check_bilingual.check(doc, artifacts=False)
        self.assertEqual(errors, [])
        self.assertEqual(len(warnings), 1)
        self.assertIn("unusually short", warnings[0])

    def test_p0_output_symlink_katex_and_assets_never_deleted_or_overwritten(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            victim_dir = root / "victim-outside-dir"
            victim_dir.mkdir()
            sentinel = victim_dir / "sentinel.txt"
            sentinel.write_text("KEEP-ME", encoding="utf-8")

            # Case A: out_dir/assets/katex symlink -> victim_dir (default bundled KaTeX archive).
            out_a = root / "out-a"
            (out_a / "assets").mkdir(parents=True)
            os.symlink(victim_dir, out_a / "assets" / "katex")
            res_a = _run_py(
                BUILD_SCRIPT,
                [str(TEMPLATE_MD), "--output-dir", str(out_a), "--formats", "html"],
                cwd=root,
            )
            self.assertEqual(res_a.returncode, 1)
            self.assertIn("symlink", res_a.stderr.lower())
            self.assertTrue(sentinel.is_file())
            self.assertEqual(sentinel.read_text(encoding="utf-8"), "KEEP-ME")
            self.assertFalse((victim_dir / "katex.min.js").exists())

            # Case B: out_dir/assets symlink -> victim_dir.
            out_b = root / "out-b"
            out_b.mkdir()
            os.symlink(victim_dir, out_b / "assets")
            res_b = _run_py(
                BUILD_SCRIPT,
                [str(TEMPLATE_MD), "--output-dir", str(out_b), "--formats", "html"],
                cwd=root,
            )
            self.assertEqual(res_b.returncode, 1)
            self.assertTrue(sentinel.is_file())
            self.assertEqual(sentinel.read_text(encoding="utf-8"), "KEEP-ME")

            # Case C: explicit --katex-dir with out_dir/assets/katex symlink -> victim_dir.
            fake_katex = root / "manual-katex"
            fake_katex.mkdir()
            (fake_katex / "katex.min.css").write_text("/* css */", encoding="utf-8")
            (fake_katex / "katex.min.js").write_text("// js", encoding="utf-8")
            out_c = root / "out-c"
            (out_c / "assets").mkdir(parents=True)
            os.symlink(victim_dir, out_c / "assets" / "katex")
            res_c = _run_py(
                BUILD_SCRIPT,
                [
                    str(TEMPLATE_MD),
                    "--output-dir",
                    str(out_c),
                    "--formats",
                    "html",
                    "--katex-dir",
                    str(fake_katex),
                ],
                cwd=root,
            )
            self.assertEqual(res_c.returncode, 1)
            self.assertTrue(sentinel.is_file())
            self.assertEqual(sentinel.read_text(encoding="utf-8"), "KEEP-ME")

            # Case D: image destination symlink inside output_dir/assets -> external file.
            src_dir = root / "src-img"
            src_dir.mkdir()
            (src_dir / "fig.png").write_bytes(TINY_PNG)
            src_md = src_dir / "paper.md"
            src_md.write_text(
                "---\ntitle_en: Img\ntitle_zh: 图\n---\n\n## 1. A / 1. 甲\n\n"
                "<!-- EN -->\n![a](fig.png)\n\n<!-- ZH -->\n![甲](fig.png)\n",
                encoding="utf-8",
            )
            victim_file = root / "victim-file.txt"
            victim_file.write_text("UNTOUCHED", encoding="utf-8")
            out_d = root / "out-d"
            (out_d / "assets").mkdir(parents=True)
            os.symlink(victim_file, out_d / "assets" / "fig.png")
            res_d = _run_py(
                BUILD_SCRIPT,
                [str(src_md), "--output-dir", str(out_d), "--formats", "html", "--no-katex"],
                cwd=root,
            )
            self.assertEqual(res_d.returncode, 1)
            self.assertEqual(victim_file.read_text(encoding="utf-8"), "UNTOUCHED")

    def test_p1_image_boundary_blocks_all_escape_vectors_and_allows_shared_dir(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            outside_img = root / "outside.png"
            outside_img.write_bytes(TINY_PNG)

            shared_dir = root / "shared-figs"
            shared_dir.mkdir()
            (shared_dir / "ok.png").write_bytes(TINY_PNG)

            work = root / "paper-dir"
            work.mkdir()
            os.symlink(root, work / "parent_link")
            os.symlink(outside_img, work / "leaf_link.png")

            escape_targets = [
                ("parent-dotdot", "../outside.png"),
                ("percent-encoded-dotdot", "%2e%2e/outside.png"),
                ("parent-dir-symlink", "parent_link/outside.png"),
                ("leaf-symlink", "leaf_link.png"),
                ("absolute-path", str(outside_img.resolve())),
            ]
            for name, img_ref in escape_targets:
                with self.subTest(vector=name):
                    md_file = work / f"{name}.md"
                    md_file.write_text(
                        "---\ntitle_en: Escape\ntitle_zh: 越界\n---\n\n## 1. A / 1. 甲\n\n"
                        f"<!-- EN -->\n![x]({img_ref})\n\n<!-- ZH -->\n![甲]({img_ref})\n",
                        encoding="utf-8",
                    )
                    out_dir = root / f"out-{name}"
                    b_res = _run_py(
                        BUILD_SCRIPT,
                        [
                            str(md_file),
                            "--output-dir",
                            str(out_dir),
                            "--formats",
                            "html",
                            "--no-katex",
                            "--strict",
                        ],
                        cwd=root,
                    )
                    self.assertEqual(b_res.returncode, 1, msg=f"build should fail for {name}")
                    self.assertFalse(
                        (out_dir / "assets" / "outside.png").exists(),
                        msg=f"escaped file copied for {name}",
                    )

                    c_res = _run_py(
                        CHECK_SCRIPT,
                        [str(md_file), "--strict", "--json"],
                        cwd=root,
                    )
                    self.assertEqual(c_res.returncode, 1, msg=f"check should fail for {name}")
                    c_data = json.loads(c_res.stdout)
                    self.assertGreaterEqual(c_data["errors"], 1)

            # Positive control: explicit --shared-assets-dir allows ../shared-figs/ok.png.
            ok_md = work / "shared-ok.md"
            ok_md.write_text(
                "---\ntitle_en: Shared OK\ntitle_zh: 共享合法\n---\n\n## 1. A / 1. 甲\n\n"
                "<!-- EN -->\n![ok](../shared-figs/ok.png)\n\n"
                "<!-- ZH -->\n![合法](../shared-figs/ok.png)\n",
                encoding="utf-8",
            )
            out_ok = root / "out-shared-ok"
            b_ok = _run_py(
                BUILD_SCRIPT,
                [
                    str(ok_md),
                    "--output-dir",
                    str(out_ok),
                    "--formats",
                    "html",
                    "--no-katex",
                    "--shared-assets-dir",
                    str(shared_dir),
                    "--strict",
                ],
                cwd=root,
            )
            self.assertEqual(b_ok.returncode, 0, msg=b_ok.stderr)
            self.assertFalse((out_ok / "assets" / "ok.png").exists())
            c_ok = _run_py(
                CHECK_SCRIPT,
                [
                    str(ok_md),
                    "--output-dir",
                    str(out_ok),
                    "--artifacts",
                    "--formats",
                    "html",
                    "--shared-assets-dir",
                    str(shared_dir),
                    "--strict",
                    "--json",
                ],
                cwd=root,
            )
            self.assertEqual(c_ok.returncode, 0, msg=c_ok.stdout + c_ok.stderr)

    def test_p1_url_scheme_sanitization_whatwg_and_chrome_flags(self) -> None:
        # 1. Control-char & HTML-entity obfuscated schemes in source_url and body links.
        self.assertEqual(build_bilingual.sanitize_url("java\tscript:alert(1)", mode="http_only"), "")
        self.assertEqual(build_bilingual.sanitize_url("java&#x09;script:alert(1)", mode="http_only"), "")
        self.assertEqual(build_bilingual.sanitize_url("file:///etc/passwd", mode="http_only"), "")
        self.assertEqual(
            build_bilingual.sanitize_url("https://example.org/p", mode="http_only"),
            "https://example.org/p",
        )

        self.assertEqual(build_bilingual.sanitize_url("java\tscript:alert(1)", mode="link"), "#")
        self.assertEqual(build_bilingual.sanitize_url("java&#x09;script:alert(1)", mode="link"), "#")
        self.assertEqual(build_bilingual.sanitize_url("vbscript:msgbox(1)", mode="link"), "#")
        self.assertEqual(build_bilingual.sanitize_url("data:text/html,<script>1</script>", mode="link"), "#")
        self.assertEqual(build_bilingual.sanitize_url("mailto:a@example.org", mode="link"), "mailto:a@example.org")
        self.assertEqual(build_bilingual.sanitize_url("#section-1", mode="link"), "#section-1")

        self.assertEqual(build_bilingual.sanitize_url("java\tscript:alert(1)", mode="image"), "")
        self.assertEqual(build_bilingual.sanitize_url("file:///etc/passwd", mode="image"), "")
        self.assertEqual(
            build_bilingual.sanitize_url("data:image/svg+xml;base64,PHN2Zz4=", mode="image"), ""
        )
        safe_data_uri = "data:image/png;base64," + base64.b64encode(TINY_PNG).decode("ascii")
        self.assertEqual(build_bilingual.sanitize_url(safe_data_uri, mode="image"), safe_data_uri)

        # 2. End-to-end HTML check: tabbed javascript source_url must be omitted.
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            md_path = root / "xss.md"
            md_path.write_text(
                "---\n"
                "title_en: URL Check\n"
                "title_zh: 协议检查\n"
                'source_url: "java\tscript:alert(1)"\n'
                "---\n\n"
                "## 1. Links / 1. 链接\n\n"
                "<!-- EN -->\n"
                "Bad [a](<java\tscript:alert(1)>) and [b](java&#x09;script:alert(1)) and [ok](https://example.org).\n\n"
                "<!-- ZH -->\n"
                "测试 [甲](<java\tscript:alert(1)>) 与 [正常](https://example.org)。\n",
                encoding="utf-8",
            )
            res = _run_py(
                BUILD_SCRIPT,
                [str(md_path), "--output-dir", str(root / "out"), "--formats", "html", "--no-katex"],
                cwd=root,
            )
            self.assertEqual(res.returncode, 0, msg=res.stderr)
            html_out = (root / "out" / "xss.html").read_text(encoding="utf-8")
            self.assertNotIn("javascript", html_out.lower())
            self.assertNotIn("java\tscript", html_out.lower())
            self.assertNotIn("Original paper", html_out)
            self.assertIn('href="https://example.org"', html_out)

            # Unsafe image scheme fails both check and build.
            bad_img = root / "badimg.md"
            bad_img.write_text(
                "---\ntitle_en: BadImg\ntitle_zh: 坏图\n---\n\n## 1. A / 1. 甲\n\n"
                "<!-- EN -->\n![x](file:///etc/passwd)\n\n<!-- ZH -->\n![甲](file:///etc/passwd)\n",
                encoding="utf-8",
            )
            self.assertEqual(_run_py(CHECK_SCRIPT, [str(bad_img), "--json"], cwd=root).returncode, 1)
            self.assertEqual(
                _run_py(
                    BUILD_SCRIPT,
                    [str(bad_img), "--output-dir", str(root / "out2"), "--formats", "html", "--no-katex"],
                    cwd=root,
                ).returncode,
                1,
            )

            # 3. Chrome PDF flags: sandbox stays on by default and --allow-file-access-from-files is absent.
            captured_cmds: list[list[str]] = []
            orig_run = build_bilingual.subprocess.run
            orig_find = build_bilingual.find_chrome

            def fake_run(cmd: list[str], **_kwargs: object) -> subprocess.CompletedProcess[str]:
                captured_cmds.append(list(cmd))
                for arg in cmd:
                    if arg.startswith("--print-to-pdf="):
                        Path(arg.split("=", 1)[1]).write_bytes(b"%PDF-1.4\n" + b"0" * 1200)
                return subprocess.CompletedProcess(cmd, 0, "", "")

            try:
                build_bilingual.find_chrome = lambda explicit=None: "/fake/chrome"
                build_bilingual.subprocess.run = fake_run  # type: ignore[assignment]
                html_dummy = root / "out" / "xss.html"
                build_bilingual.build_pdf(html_dummy, root / "out" / "a.pdf")
                build_bilingual.build_pdf(
                    html_dummy, root / "out" / "b.pdf", chrome_no_sandbox=True
                )
            finally:
                build_bilingual.subprocess.run = orig_run
                build_bilingual.find_chrome = orig_find

            self.assertEqual(len(captured_cmds), 2)
            self.assertNotIn("--no-sandbox", captured_cmds[0])
            self.assertNotIn("--allow-file-access-from-files", captured_cmds[0])
            self.assertIn("--no-sandbox", captured_cmds[1])
            self.assertNotIn("--allow-file-access-from-files", captured_cmds[1])

    def test_p2_skill_md_inline_example_passes_strict_check_and_build(self) -> None:
        skill_text = (SKILL_ROOT / "SKILL.md").read_text(encoding="utf-8")
        match = re.search(r"```markdown\n(.*?)\n```", skill_text, flags=re.DOTALL)
        self.assertIsNotNone(match, "SKILL.md must contain a markdown example block")
        example_md = match.group(1)  # type: ignore[union-attr]

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            sample = root / "skill-example.md"
            sample.write_text(example_md + "\n", encoding="utf-8")
            out_dir = root / "out"

            b_res = _run_py(
                BUILD_SCRIPT,
                [str(sample), "--output-dir", str(out_dir), "--formats", "md,html", "--strict"],
                cwd=root,
            )
            self.assertEqual(b_res.returncode, 0, msg=b_res.stderr)

            c_res = _run_py(
                CHECK_SCRIPT,
                [
                    str(out_dir / "skill-example.md"),
                    "--output-dir",
                    str(out_dir),
                    "--artifacts",
                    "--formats",
                    "md,html",
                    "--strict",
                    "--json",
                ],
                cwd=root,
            )
            self.assertEqual(c_res.returncode, 0, msg=c_res.stdout + c_res.stderr)
            c_data = json.loads(c_res.stdout)
            self.assertEqual(c_data["errors"], 0)
            self.assertEqual(c_data["warnings"], 0)

    def test_single_file_html_embeds_images_and_katex_without_assets_dir(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            src_dir = root / "paper"
            (src_dir / "figs").mkdir(parents=True)
            shared_dir = root / "shared-figs"
            shared_dir.mkdir(parents=True)
            (src_dir / "figs" / "chart.png").write_bytes(TINY_PNG)
            (shared_dir / "overview.png").write_bytes(TINY_PNG + b"\x01")

            source_md = src_dir / "standalone.md"
            source_md.write_text(
                "---\n"
                "title_en: Single-File Standalone Test\n"
                "title_zh: 单文件独立版测试\n"
                "source_lang: en\n"
                "layout: split\n"
                "---\n\n"
                "## 1. Formula and Figures / 1. 公式与插图\n\n"
                "<!-- EN -->\n"
                "Inline equation $E = mc^2$ and display math:\n\n"
                "$$\\sum_{i=1}^{n} x_i = 1$$\n\n"
                "<!-- ZH -->\n"
                "行内公式 $E = mc^2$ 与独立公式：\n\n"
                "$$\\sum_{i=1}^{n} x_i = 1$$\n\n"
                "<!-- EN -->\n"
                "![Overview](../shared-figs/overview.png)\n\n"
                "*Figure 1: Shared overview figure.*\n\n"
                "<!-- ZH -->\n"
                "![总览](../shared-figs/overview.png)\n\n"
                "*图 1：共享目录中的总览插图。*\n\n"
                "<!-- EN -->\n"
                "Inline chart ![Chart](figs/chart.png) in prose.\n\n"
                "<!-- ZH -->\n"
                "正文内嵌图表 ![图表](figs/chart.png) 示意。\n",
                encoding="utf-8",
            )

            out_sf = root / "out-single"
            res_sf = _run_py(
                BUILD_SCRIPT,
                [
                    str(source_md),
                    "--output-dir",
                    str(out_sf),
                    "--formats",
                    "html",
                    "--shared-assets-dir",
                    str(shared_dir),
                    "--single-file",
                    "--strict",
                ],
                cwd=root,
            )
            self.assertEqual(res_sf.returncode, 0, msg=res_sf.stderr)
            payload = json.loads(res_sf.stdout)
            self.assertTrue(payload["single_file"])

            html_path = out_sf / "standalone.html"
            self.assertTrue(html_path.is_file())
            self.assertFalse((out_sf / "assets").exists())

            html_text = html_path.read_text(encoding="utf-8")
            self.assertIn('<style data-katex="inline">', html_text)
            self.assertIn('<script data-katex="katex">', html_text)
            self.assertIn('<script data-katex="auto-render">', html_text)
            self.assertIn("data:font/woff2;base64,", html_text)
            self.assertIn("data:image/png;base64,", html_text)
            self.assertIn('class="bilingual-figure"', html_text)
            self.assertNotIn("assets/katex", html_text)
            self.assertNotIn("url(fonts/", html_text)
            self.assertNotIn("overview.png", html_text)
            self.assertNotIn("chart.png", html_text)

            # Copying ONLY the HTML file into an isolated empty directory passes --single-file check.
            isolated = root / "isolated-share"
            isolated.mkdir()
            shutil.copy2(html_path, isolated / html_path.name)
            chk_sf = _run_py(
                CHECK_SCRIPT,
                [
                    str(source_md),
                    "--output-dir",
                    str(isolated),
                    "--artifacts",
                    "--formats",
                    "html",
                    "--shared-assets-dir",
                    str(shared_dir),
                    "--single-file",
                    "--strict",
                    "--json",
                ],
                cwd=root,
            )
            self.assertEqual(chk_sf.returncode, 0, msg=chk_sf.stdout + chk_sf.stderr)
            chk_data = json.loads(chk_sf.stdout)
            self.assertEqual(chk_data["status"], "ok")
            self.assertTrue(chk_data["artifacts"]["single_file_verified"])

            # A regular (non-single-file) HTML build MUST fail check_bilingual --single-file.
            out_dir_bundle = root / "out-bundle"
            res_bundle = _run_py(
                BUILD_SCRIPT,
                [
                    str(source_md),
                    "--output-dir",
                    str(out_dir_bundle),
                    "--formats",
                    "html",
                    "--shared-assets-dir",
                    str(shared_dir),
                    "--strict",
                ],
                cwd=root,
            )
            self.assertEqual(res_bundle.returncode, 0, msg=res_bundle.stderr)
            chk_fail = _run_py(
                CHECK_SCRIPT,
                [
                    str(source_md),
                    "--output-dir",
                    str(out_dir_bundle),
                    "--artifacts",
                    "--formats",
                    "html",
                    "--shared-assets-dir",
                    str(shared_dir),
                    "--single-file",
                    "--json",
                ],
                cwd=root,
            )
            self.assertEqual(chk_fail.returncode, 1)
            fail_data = json.loads(chk_fail.stdout)
            self.assertFalse(fail_data["artifacts"]["single_file_verified"])
            self.assertTrue(
                any("external <link>" in msg for msg in fail_data["error_messages"])
            )
            self.assertTrue(
                any("non-inlined local image" in msg for msg in fail_data["error_messages"])
            )

    def test_single_file_md_migration_custom_katex_and_security_guards(self) -> None:
        import io

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            src_dir = root / "src"
            src_dir.mkdir()
            (src_dir / "fig.png").write_bytes(TINY_PNG)
            src_md = src_dir / "paper.md"
            src_md.write_text(
                "---\n"
                "title_en: Migration & Guards\n"
                "title_zh: 迁移与安全测试\n"
                "---\n\n"
                "## 1. Section / 1. 章节\n\n"
                "<!-- EN -->\n"
                "![Fig](fig.png)\n\n"
                "*Figure 1: Sample.*\n\n"
                "<!-- ZH -->\n"
                "![图](fig.png)\n\n"
                "*图 1：示例。*\n",
                encoding="utf-8",
            )

            # 1. md,html + --single-file: migrated .md keeps relative assets/ link, HTML is fully inlined, no assets/katex.
            out_mig = root / "out-mig"
            res_mig = _run_py(
                BUILD_SCRIPT,
                [
                    str(src_md),
                    "--output-dir",
                    str(out_mig),
                    "--formats",
                    "md,html",
                    "--single-file",
                    "--strict",
                ],
                cwd=root,
            )
            self.assertEqual(res_mig.returncode, 0, msg=res_mig.stderr)
            self.assertTrue((out_mig / "assets" / "fig.png").is_file())
            self.assertFalse((out_mig / "assets" / "katex").exists())
            migrated_md_text = (out_mig / "paper.md").read_text(encoding="utf-8")
            self.assertIn("assets/fig.png", migrated_md_text)
            self.assertNotIn("data:image/", migrated_md_text)
            chk_mig = _run_py(
                CHECK_SCRIPT,
                [
                    str(out_mig / "paper.md"),
                    "--output-dir",
                    str(out_mig),
                    "--artifacts",
                    "--formats",
                    "md,html",
                    "--single-file",
                    "--strict",
                    "--json",
                ],
                cwd=root,
            )
            self.assertEqual(chk_mig.returncode, 0, msg=chk_mig.stdout + chk_mig.stderr)

            # 2. Custom --katex-dir with woff2 + woff fallback + closing tag sequence escaping.
            custom_katex = root / "custom-katex"
            (custom_katex / "fonts").mkdir(parents=True)
            (custom_katex / "fonts" / "Test.woff2").write_bytes(b"wOF2mock")
            (custom_katex / "fonts" / "Test.woff").write_bytes(b"wOFFmock")
            (custom_katex / "katex.min.css").write_text(
                '@font-face{font-family:Test;src:url(fonts/Test.woff2) format("woff2"),'
                'url(fonts/Test.woff) format("woff"),url(fonts/Missing.ttf) format("truetype")}'
                "/* </style> */",
                encoding="utf-8",
            )
            (custom_katex / "katex.min.js").write_text(
                '/* </script> */ window.katex = {};', encoding="utf-8"
            )
            out_custom = root / "out-custom"
            res_custom = _run_py(
                BUILD_SCRIPT,
                [
                    str(src_md),
                    "--output-dir",
                    str(out_custom),
                    "--formats",
                    "html",
                    "--katex-dir",
                    str(custom_katex),
                    "--single-file",
                    "--strict",
                ],
                cwd=root,
            )
            self.assertEqual(res_custom.returncode, 0, msg=res_custom.stderr)
            custom_html = (out_custom / "paper.html").read_text(encoding="utf-8")
            self.assertIn("data:font/woff2;base64,", custom_html)
            self.assertNotIn("data:font/woff;base64,", custom_html)
            self.assertNotIn("Missing.ttf", custom_html)
            self.assertIn(r"<\/style>", custom_html)
            self.assertIn(r"<\/script>", custom_html)
            self.assertEqual(
                _run_py(
                    CHECK_SCRIPT,
                    [
                        str(src_md),
                        "--output-dir",
                        str(out_custom),
                        "--artifacts",
                        "--formats",
                        "html",
                        "--single-file",
                        "--strict",
                    ],
                    cwd=root,
                ).returncode,
                0,
            )

            # 3. --no-katex + --single-file still inlines images cleanly.
            out_nokatex = root / "out-nokatex"
            res_nk = _run_py(
                BUILD_SCRIPT,
                [
                    str(src_md),
                    "--output-dir",
                    str(out_nokatex),
                    "--formats",
                    "html",
                    "--no-katex",
                    "--single-file",
                    "--strict",
                ],
                cwd=root,
            )
            self.assertEqual(res_nk.returncode, 0, msg=res_nk.stderr)
            nk_html = (out_nokatex / "paper.html").read_text(encoding="utf-8")
            self.assertNotIn("data-katex", nk_html)
            self.assertIn("data:image/png;base64,", nk_html)

            # 4. Unsupported local image format (SVG) is rejected in --single-file mode.
            (src_dir / "diagram.svg").write_text("<svg></svg>", encoding="utf-8")
            svg_md = src_dir / "svg.md"
            svg_md.write_text(
                "---\ntitle_en: SVG\ntitle_zh: 矢量图\n---\n\n## 1. A / 1. 甲\n\n"
                "<!-- EN -->\n![s](diagram.svg)\n\n<!-- ZH -->\n![图](diagram.svg)\n",
                encoding="utf-8",
            )
            res_svg = _run_py(
                BUILD_SCRIPT,
                [
                    str(svg_md),
                    "--output-dir",
                    str(root / "out-svg"),
                    "--formats",
                    "html",
                    "--single-file",
                ],
                cwd=root,
            )
            self.assertEqual(res_svg.returncode, 1)
            self.assertIn("unsupported local image format", res_svg.stderr)

            # 5. Malicious KaTeX archive traversal is still rejected in --single-file mode.
            bad_tar = root / "bad-katex.tar.gz"
            with tarfile.open(bad_tar, "w:gz") as tf:
                ti = tarfile.TarInfo("katex/../../evil.js")
                data = b"bad"
                ti.size = len(data)
                tf.addfile(ti, io.BytesIO(data))
            res_bad_tar = _run_py(
                BUILD_SCRIPT,
                [
                    str(src_md),
                    "--output-dir",
                    str(root / "out-badtar"),
                    "--formats",
                    "html",
                    "--katex-archive",
                    str(bad_tar),
                    "--single-file",
                ],
                cwd=root,
            )
            self.assertEqual(res_bad_tar.returncode, 1)

            # 6. Symlink inside --katex-dir is rejected in --single-file mode.
            sym_katex = root / "sym-katex"
            sym_katex.mkdir()
            (sym_katex / "katex.min.css").write_text("", encoding="utf-8")
            (sym_katex / "katex.min.js").write_text("", encoding="utf-8")
            os.symlink(src_md, sym_katex / "leak.txt")
            res_sym_k = _run_py(
                BUILD_SCRIPT,
                [
                    str(src_md),
                    "--output-dir",
                    str(root / "out-symk"),
                    "--formats",
                    "html",
                    "--katex-dir",
                    str(sym_katex),
                    "--single-file",
                ],
                cwd=root,
            )
            self.assertEqual(res_sym_k.returncode, 1)
            self.assertIn("symlink", res_sym_k.stderr.lower())

            # 7. Remote HTTP(S) image emits a warning in --single-file build and strict check.
            remote_md = src_dir / "remote.md"
            remote_md.write_text(
                "---\ntitle_en: Remote\ntitle_zh: 外链图\n---\n\n## 1. A / 1. 甲\n\n"
                "<!-- EN -->\n![r](https://example.org/fig.png)\n\n"
                "<!-- ZH -->\n![图](https://example.org/fig.png)\n",
                encoding="utf-8",
            )
            out_remote = root / "out-remote"
            res_rem = _run_py(
                BUILD_SCRIPT,
                [
                    str(remote_md),
                    "--output-dir",
                    str(out_remote),
                    "--formats",
                    "html",
                    "--single-file",
                ],
                cwd=root,
            )
            self.assertEqual(res_rem.returncode, 0, msg=res_rem.stderr)
            rem_payload = json.loads(res_rem.stdout)
            self.assertTrue(
                any("remote image left external" in w for w in rem_payload["warnings"])
            )
            # Non-strict check passes; strict check flags the remote image warning.
            self.assertEqual(
                _run_py(
                    CHECK_SCRIPT,
                    [
                        str(remote_md),
                        "--output-dir",
                        str(out_remote),
                        "--artifacts",
                        "--formats",
                        "html",
                        "--single-file",
                    ],
                    cwd=root,
                ).returncode,
                0,
            )
            self.assertEqual(
                _run_py(
                    CHECK_SCRIPT,
                    [
                        str(remote_md),
                        "--output-dir",
                        str(out_remote),
                        "--artifacts",
                        "--formats",
                        "html",
                        "--single-file",
                        "--strict",
                    ],
                    cwd=root,
                ).returncode,
                1,
            )


    def test_a4_two_column_print_css_and_pair_classes(self) -> None:
        css = (SKILL_ROOT / "assets" / "style.css").read_text(encoding="utf-8")
        # Responsive collapse must be screen-only so A4 print width (<900px) stays two-column.
        self.assertIn("@media screen and (max-width: 900px)", css)
        self.assertNotIn("@media (max-width: 900px)", css)

        print_css = css.split("@media print", 1)[1]
        self.assertIn("size: A4 portrait;", print_css)
        self.assertIn("grid-template-columns: minmax(0, 1fr) minmax(0, 1fr);", print_css)
        self.assertIn(".layout-stacked .pair", print_css)
        self.assertIn(".pair.pair-has-table", print_css)
        self.assertIn(".pair.pair-long", print_css)

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            long_en = " ".join(["word"] * 400)
            long_zh = "这是一段用于测试超长双语配对块跨页分页的中文文本。" * 100
            md_path = root / "print-layout.md"
            md_path.write_text(
                "---\n"
                "title_en: A4 Two-Column Print Test\n"
                "title_zh: A4 双栏打印测试\n"
                "layout: split\n"
                "---\n\n"
                "## 1. Prose and Table / 1. 正文与表格\n\n"
                "<!-- EN -->\n"
                "Regular prose paragraph.\n\n"
                "<!-- ZH -->\n"
                "普通正文段落。\n\n"
                "<!-- EN -->\n"
                "| Metric | Score |\n"
                "|---|---:|\n"
                "| Acc | 95.2 |\n\n"
                "<!-- ZH -->\n"
                "| 指标 | 分数 |\n"
                "|---|---:|\n"
                "| 准确率 | 95.2 |\n\n"
                "<!-- EN -->\n"
                f"{long_en}\n\n"
                "<!-- ZH -->\n"
                f"{long_zh}\n",
                encoding="utf-8",
            )
            out_dir = root / "out"
            res = _run_py(
                BUILD_SCRIPT,
                [str(md_path), "--output-dir", str(out_dir), "--formats", "html", "--no-katex"],
                cwd=root,
            )
            self.assertEqual(res.returncode, 0, msg=res.stderr)
            html_out = (out_dir / "print-layout.html").read_text(encoding="utf-8")
            self.assertIn('<div class="pair">', html_out)
            self.assertIn('<div class="pair pair-has-table">', html_out)
            self.assertIn('<div class="pair pair-long">', html_out)


class TestPackageIntegrityAndStandalone(unittest.TestCase):
    def test_skill_frontmatter_budget_and_openai_yaml(self) -> None:
        skill_md = (SKILL_ROOT / "SKILL.md").read_text(encoding="utf-8")
        lines = skill_md.splitlines()
        self.assertGreaterEqual(len(lines), 85, f"SKILL.md too short: {len(lines)} lines")
        self.assertLessEqual(len(lines), 105, f"SKILL.md too long: {len(lines)} lines")
        meta, _ = build_bilingual.parse_front_matter(lines)
        self.assertEqual(set(meta.keys()), {"name", "description"})
        self.assertEqual(meta["name"], "paper-to-bilingual")

        oai = (SKILL_ROOT / "agents" / "openai.yaml").read_text(encoding="utf-8")
        self.assertIn("$paper-to-bilingual", oai)
        self.assertIn("allow_implicit_invocation: true", oai)
        m = re.search(r'short_description:\s*"([^"]+)"', oai)
        self.assertIsNotNone(m)
        self.assertLessEqual(len(m.group(1)), 64)  # type: ignore[union-attr]

    def test_license_notice_and_sources_continuity(self) -> None:
        lic = (SKILL_ROOT / "LICENSE").read_text(encoding="utf-8")
        self.assertIn("MIT License", lic)
        self.assertIn("ziyang-c23", lic)

        notice = (SKILL_ROOT / "NOTICE").read_text(encoding="utf-8")
        self.assertIn("Khan Academy", notice)
        self.assertIn("KaTeX", notice)

        sources = (SKILL_ROOT / "references" / "sources.md").read_text(encoding="utf-8")
        self.assertNotIn("../", sources)
        ids = re.findall(r"\bSRC-(\d{3})\b", sources)
        self.assertGreaterEqual(len(ids), 5)
        self.assertEqual([int(x) for x in ids], list(range(1, len(ids) + 1)))
        urls = re.findall(r"https://[^\s)]+", sources)
        self.assertEqual(len(urls), len(set(urls)))

    def test_zero_coupling_and_no_junk_files(self) -> None:
        forbidden = [
            "sustech-" + "slides-template",
            "论文" + "分享",
            "paper_" + "src",
            "slides-" + "beamer",
            "paper-" + "note",
            "md_" + "output",
            "papers." + "json",
            "figure-plan." + "json",
            "figure-" + "assets",
            "skill:" + "//",
            "\\" + "Piz",
            "\\" + "ModelSymbol",
            "\\" + "ModelSymbolBold",
            "uv " + "sync",
            "uv " + "run",
            "git rev-" + "parse",
            "/" + "Users/" + "chen",
        ]
        junk_names = {"pyproject.toml", "requirements.txt", "uv.lock", ".venv", "__pycache__"}
        for path in SKILL_ROOT.rglob("*"):
            self.assertFalse(path.is_symlink(), f"unexpected symlink: {path}")
            self.assertNotIn(path.name, junk_names, f"unexpected junk file: {path}")
            if not path.is_file() or path.suffix in (".gz", ".woff2", ".png"):
                continue
            if path.resolve() == Path(__file__).resolve():
                # Skip scanning this test file for the dynamically checked tokens (already split above),
                # but still ensure no literal "../" cross-skill links exist in docs.
                continue
            text = path.read_text(encoding="utf-8")
            for token in forbidden:
                self.assertNotIn(token, text, f"forbidden token {token!r} found in {path}")
            if path.suffix == ".md":
                self.assertNotIn("](../", text, f"cross-skill '../' link found in {path}")

    def test_standalone_copy_in_isolated_temp_dir(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            copied_skill = root / "独立 副本" / "paper-to-bilingual"
            shutil.copytree(SKILL_ROOT, copied_skill)
            out_dir = root / "输出 目录"

            build_res = _run_py(
                copied_skill / "scripts" / "build_bilingual.py",
                [
                    str(copied_skill / "assets" / "bilingual-template.md"),
                    "--output-dir",
                    str(out_dir),
                    "--formats",
                    "md,html",
                    "--strict",
                ],
                cwd=root,
            )
            self.assertEqual(build_res.returncode, 0, msg=build_res.stderr)
            self.assertTrue((out_dir / "bilingual-template.html").is_file())
            self.assertTrue((out_dir / "assets" / "katex" / "katex.min.js").is_file())

            chk_res = _run_py(
                copied_skill / "scripts" / "check_bilingual.py",
                [
                    str(out_dir / "bilingual-template.md"),
                    "--output-dir",
                    str(out_dir),
                    "--artifacts",
                    "--formats",
                    "md,html",
                    "--strict",
                ],
                cwd=root,
            )
            self.assertEqual(chk_res.returncode, 0, msg=chk_res.stdout + chk_res.stderr)


if __name__ == "__main__":
    unittest.main()
