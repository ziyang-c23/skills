#!/usr/bin/env python3
"""Offline unit, adversarial anti-tamper & standalone package integrity tests for decision-memory.

Zero third-party dependencies (Python 3.11+ stdlib unittest only).
All tests run completely offline inside ephemeral temporary directories and
remain 100% standalone when skills/decision-memory/ is copied out of the repo.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

SKILL_DIR = Path(__file__).resolve().parent.parent
SCRIPT_PATH = SKILL_DIR / "scripts" / "notes_guard.py"
sys.path.insert(0, str(SCRIPT_PATH.parent))

import notes_guard as ng  # noqa: E402


# ---------------------------------------------------------------------------
# Test fixtures & helpers
# ---------------------------------------------------------------------------


def make_lifecycle_note(
    title: str = "采用 SQLite 持久化本地状态",
    status: str = "proposed",
    archived_date: str | None = None,
    body: str = "选择 SQLite 以消除外部服务依赖，备选方案为纯 JSON 文件。\n",
    prefix: str = "# Agent Note: ",
) -> str:
    lines = [f"{prefix}{title}", ""]
    if status == "rejected":
        lines.append("Status: rejected — 迁移复杂度高于收益")
    elif archived_date is not None:
        lines.append("Status: implemented")
        lines.append(f"Archived: {archived_date}")
    else:
        lines.append(f"Status: {status}")
    if archived_date is None:
        lines.append("")
    lines.append(body.rstrip("\n"))
    return "\n".join(lines) + "\n"


def write_file(path: Path, content: str | bytes) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(content, bytes):
        path.write_bytes(content)
    else:
        path.write_text(content, encoding="utf-8", newline="\n")
    return path


def init_git_repo(repo_dir: Path) -> None:
    env = {
        **os.environ,
        "GIT_AUTHOR_NAME": "Test Bot",
        "GIT_AUTHOR_EMAIL": "test@example.com",
        "GIT_COMMITTER_NAME": "Test Bot",
        "GIT_COMMITTER_EMAIL": "test@example.com",
    }
    subprocess.run(
        ["git", "init", "-q", "-b", "main"],
        cwd=repo_dir,
        check=True,
        capture_output=True,
        env=env,
    )


def git_commit_all(repo_dir: Path, message: str) -> str:
    env = {
        **os.environ,
        "GIT_AUTHOR_NAME": "Test Bot",
        "GIT_AUTHOR_EMAIL": "test@example.com",
        "GIT_COMMITTER_NAME": "Test Bot",
        "GIT_COMMITTER_EMAIL": "test@example.com",
    }
    subprocess.run(
        ["git", "add", "-A"], cwd=repo_dir, check=True, capture_output=True, env=env
    )
    subprocess.run(
        ["git", "commit", "-q", "-m", message],
        cwd=repo_dir,
        check=True,
        capture_output=True,
        env=env,
    )
    res = subprocess.run(
        ["git", "rev-parse", "HEAD"],
        cwd=repo_dir,
        check=True,
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=env,
    )
    return res.stdout.strip()


def run_cli(
    *args: str,
    cwd: Path | None = None,
    env: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-I", "-B", str(SCRIPT_PATH), *args],
        cwd=cwd,
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )


def snapshot_tree(root: Path) -> dict[str, tuple[int, bytes]]:
    """Capture (mtime_ns, raw_bytes) of all regular files under root for read-only assertions."""
    snap: dict[str, tuple[int, bytes]] = {}
    for p in sorted(root.rglob("*")):
        if p.is_file() and not p.is_symlink():
            st = p.stat()
            snap[p.relative_to(root).as_posix()] = (st.st_mtime_ns, p.read_bytes())
    return snap


# ---------------------------------------------------------------------------
# Guard v2 & adversarial regression test suite
# ---------------------------------------------------------------------------


class TestNotesGuardV2(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    # T01: Happy path — active + archived + --seal + verify with --base
    def test_01_lifecycle_happy_path_seal_and_base(self) -> None:
        init_git_repo(self.root)
        notes = self.root / ".agents/notes"
        write_file(
            notes / "proposed/feature/2026-01-10-cache.md",
            make_lifecycle_note("增加本地缓存", status="proposed"),
        )
        write_file(
            notes / "implemented/architecture/2026-01-11-storage.md",
            make_lifecycle_note("存储层拆分", status="implemented"),
        )
        write_file(
            notes / "rejected/process/2026-01-12-auto-merge.md",
            make_lifecycle_note("自动合并策略", status="rejected"),
        )
        write_file(
            notes / "archived/bug-fix/2026-01-05-race-fix.md",
            make_lifecycle_note("修复竞态条件", archived_date="2026-02-01"),
        )

        proc = run_cli("--root", str(self.root), "--seal", "--format", "json")
        self.assertEqual(proc.returncode, ng.EXIT_OK, proc.stdout + proc.stderr)
        data = json.loads(proc.stdout)
        self.assertTrue(data["ok"])
        self.assertTrue(data["sealed_written"])
        self.assertEqual(data["mode"], "lifecycle")
        self.assertEqual(data["counts"]["notes_checked"], 4)
        self.assertEqual(data["counts"]["archived_files"], 1)
        self.assertEqual(data["counts"]["unsealed"], 0)
        self.assertEqual(data["counts"]["newly_sealed"], 1)
        self.assertEqual(
            data["newly_sealed_files"], ["archived/bug-fix/2026-01-05-race-fix.md"]
        )

        base_commit = git_commit_all(self.root, "seal initial archive")

        proc2 = run_cli(
            "--root", str(self.root), "--base", base_commit, "--format", "json"
        )
        self.assertEqual(proc2.returncode, ng.EXIT_OK, proc2.stdout + proc2.stderr)
        data2 = json.loads(proc2.stdout)
        self.assertEqual(data2["base_commit"], base_commit)
        self.assertEqual(data2["counts"]["unsealed"], 0)
        self.assertEqual(data2["counts"]["newly_sealed"], 0)
        self.assertEqual(data2["warnings"], [])

    # T02: Defect 1 — non-seal mode MUST NOT misreport "新增封存 N 个"
    def test_02_non_seal_unsealed_distinguishes_counts_and_exit_1(self) -> None:
        notes = self.root / ".agents/notes"
        write_file(
            notes / "archived/feature/2026-02-01-legacy.md",
            make_lifecycle_note("旧特性归档", archived_date="2026-03-01"),
        )

        proc_md = run_cli("--root", str(self.root), "--format", "md")
        self.assertEqual(proc_md.returncode, ng.EXIT_VALIDATION)
        self.assertIn("待封存：1 个", proc_md.stdout)
        self.assertIn("本次新增封存：0 个", proc_md.stdout)
        self.assertNotIn("新增封存：1", proc_md.stdout)
        self.assertNotIn("新增封存 1", proc_md.stdout)
        self.assertFalse((notes / "archive-seals.json").exists())

        proc_json = run_cli("--root", str(self.root), "--format", "json")
        self.assertEqual(proc_json.returncode, ng.EXIT_VALIDATION)
        data = json.loads(proc_json.stdout)
        self.assertEqual(data["counts"]["unsealed"], 1)
        self.assertEqual(data["counts"]["newly_sealed"], 0)
        self.assertFalse(data["sealed_written"])
        self.assertEqual(data["issues"][0]["code"], "UNSEALED_FILE")

    # T03: Defect 2 — OS junk files (.DS_Store, Thumbs.db, Desktop.ini, ._*) ignored & never sealed
    def test_03_ignore_os_junk_files_everywhere(self) -> None:
        notes = self.root / ".agents/notes"
        write_file(notes / ".DS_Store", b"\x00\x00\x00\x01Bud1")
        write_file(notes / "archived/.DS_Store", b"junk")
        write_file(notes / "archived/feature/Thumbs.db", b"junk")
        write_file(notes / "archived/feature/Desktop.ini", "[.ShellClassInfo]\n")
        write_file(notes / "archived/feature/._2026-02-01-ok.md", b"\x00\x05\x16\x07")
        write_file(notes / "proposed/feature/.gitkeep", "")
        write_file(
            notes / "archived/feature/2026-02-01-ok.md",
            make_lifecycle_note("正常归档", archived_date="2026-02-10"),
        )

        proc = run_cli("--root", str(self.root), "--seal", "--format", "json")
        self.assertEqual(proc.returncode, ng.EXIT_OK, proc.stdout + proc.stderr)
        manifest = json.loads(
            (notes / "archive-seals.json").read_text(encoding="utf-8")
        )
        self.assertEqual(
            list(manifest["files"].keys()), ["archived/feature/2026-02-01-ok.md"]
        )

    # T04: Defect 3 — undated / malformed / uppercase .MD in archived/ MUST be rejected & never sealed
    def test_04_archived_malformed_md_cannot_bypass_validation(self) -> None:
        notes = self.root / ".agents/notes"
        write_file(
            notes / "archived/feature/no-date-bypass.md",
            "# Random doc without date or status\n",
        )
        write_file(
            notes / "archived/feature/sub/2026-01-01-nested.md",
            make_lifecycle_note("嵌套归档", archived_date="2026-01-02"),
        )
        write_file(
            notes / "archived/feature/2026-01-01-upper.MD",
            make_lifecycle_note("大写后缀", archived_date="2026-01-02"),
        )
        write_file(
            notes / "archived/feature/2026-01-03-missing-archived-line.md",
            "# Agent Note: 缺少归档日期\n\nStatus: implemented\n\n正文\n",
        )

        proc = run_cli("--root", str(self.root), "--seal", "--format", "json")
        self.assertEqual(proc.returncode, ng.EXIT_VALIDATION)
        data = json.loads(proc.stdout)
        self.assertFalse(data["sealed_written"])
        self.assertEqual(data["counts"]["newly_sealed"], 0)
        self.assertFalse((notes / "archive-seals.json").exists())
        codes = {issue["code"] for issue in data["issues"]}
        self.assertIn("INVALID_ARCHIVE_NOTE_NAME", codes)
        self.assertIn("NOTE_ARCHIVED_DATE_ERROR", codes)

    # T05: Non-markdown attachments in archived/ ARE allowed and sealed cleanly
    def test_05_archived_non_md_attachment_is_sealed(self) -> None:
        notes = self.root / ".agents/notes"
        write_file(
            notes / "archived/architecture/2026-01-10-topo.md",
            make_lifecycle_note("网络拓扑归档", archived_date="2026-02-01"),
        )
        write_file(
            notes / "archived/architecture/2026-01-10-topo-assets/diagram.svg",
            "<svg></svg>\n",
        )
        proc = run_cli("--root", str(self.root), "--seal", "--format", "json")
        self.assertEqual(proc.returncode, ng.EXIT_OK, proc.stdout + proc.stderr)
        data = json.loads(proc.stdout)
        self.assertEqual(data["counts"]["newly_sealed"], 2)
        self.assertIn(
            "archived/architecture/2026-01-10-topo-assets/diagram.svg",
            data["newly_sealed_files"],
        )

    # T06: Exit code 2 for CLI errors, bad manifest JSON, bool version trap
    def test_06_exit_code_2_cli_manifest_and_policy_errors(self) -> None:
        proc_cli = run_cli(
            "--root", str(self.root), "--mode", "invalid", "--format", "json"
        )
        self.assertEqual(proc_cli.returncode, ng.EXIT_USAGE_OR_DATA)
        self.assertEqual(
            json.loads(proc_cli.stdout)["exit_code"], ng.EXIT_USAGE_OR_DATA
        )

        notes = self.root / ".agents/notes"
        write_file(notes / "archive-seals.json", "{broken json")
        proc_json = run_cli("--root", str(self.root), "--format", "json")
        self.assertEqual(proc_json.returncode, ng.EXIT_USAGE_OR_DATA)
        self.assertEqual(
            json.loads(proc_json.stdout)["issues"][0]["code"], "MANIFEST_INVALID_JSON"
        )

        # Python bool trap: isinstance(True, int) is True and True == 1
        write_file(
            notes / "archive-seals.json", json.dumps({"version": True, "files": {}})
        )
        proc_bool = run_cli("--root", str(self.root), "--format", "json")
        self.assertEqual(proc_bool.returncode, ng.EXIT_USAGE_OR_DATA)
        self.assertEqual(
            json.loads(proc_bool.stdout)["issues"][0]["code"], "MANIFEST_SCHEMA_ERROR"
        )

    # T07: --base leading '-' option injection -> exit 2
    def test_07_base_option_injection_rejected_with_exit_2(self) -> None:
        notes = self.root / ".agents/notes"
        notes.mkdir(parents=True)
        for evil_base in ["--exec=id", "-c", "--all", "HEAD:foo", "HEAD\nmain"]:
            proc = run_cli(
                "--root", str(self.root), f"--base={evil_base}", "--format", "json"
            )
            self.assertEqual(
                proc.returncode,
                ng.EXIT_USAGE_OR_DATA,
                f"Expected exit 2 for --base={evil_base!r}, got {proc.returncode}",
            )
            data = json.loads(proc.stdout)
            self.assertEqual(data["issues"][0]["code"], "INVALID_BASE_REF")

    # T08: Exit code 3 for non-git repo or unresolvable --base commit
    def test_08_exit_code_3_git_unavailable_or_bad_base(self) -> None:
        notes = self.root / ".agents/notes"
        notes.mkdir(parents=True)
        ceiling_env = {**os.environ, "GIT_CEILING_DIRECTORIES": str(self.root.parent)}

        proc_nogit = run_cli(
            "--root", str(self.root), "--base", "HEAD", "--format", "json",
            env=ceiling_env,
        )
        self.assertEqual(proc_nogit.returncode, ng.EXIT_GIT_ERROR)
        self.assertEqual(
            json.loads(proc_nogit.stdout)["issues"][0]["code"], "GIT_COMMAND_FAILED"
        )

        init_git_repo(self.root)
        write_file(notes / "AGENTS.md", "# Notes\n")
        git_commit_all(self.root, "init")
        proc_badref = run_cli(
            "--root", str(self.root), "--base", "deadbeefdeadbeef", "--format", "json",
            env=ceiling_env,
        )
        self.assertEqual(proc_badref.returncode, ng.EXIT_GIT_ERROR)

    # T09: Exit code 4 when sealed file is modified on disk
    def test_09_exit_code_4_tampered_sealed_file_content(self) -> None:
        notes = self.root / ".agents/notes"
        target = write_file(
            notes / "archived/feature/2026-01-10-auth.md",
            make_lifecycle_note("认证方案", archived_date="2026-02-01"),
        )
        self.assertEqual(
            run_cli("--root", str(self.root), "--seal").returncode, ng.EXIT_OK
        )

        target.write_text(
            make_lifecycle_note("认证方案（被暗改）", archived_date="2026-02-01"),
            encoding="utf-8",
        )
        proc = run_cli("--root", str(self.root), "--format", "json")
        self.assertEqual(proc.returncode, ng.EXIT_TAMPER_OR_SYMLINK)
        self.assertEqual(
            json.loads(proc.stdout)["issues"][0]["code"], "TAMPER_FILE_MODIFIED"
        )

    # T10: Exit code 4 when attacker rewrites BOTH sealed file AND manifest vs --base
    def test_10_exit_code_4_simultaneous_content_and_manifest_rewrite_caught_by_base(
        self,
    ) -> None:
        init_git_repo(self.root)
        notes = self.root / ".agents/notes"
        target = write_file(
            notes / "archived/architecture/2026-01-10-wire.md",
            make_lifecycle_note("协议版本 v1", archived_date="2026-01-20"),
        )
        self.assertEqual(
            run_cli("--root", str(self.root), "--seal").returncode, ng.EXIT_OK
        )
        base_commit = git_commit_all(self.root, "sealed v1")

        new_content = make_lifecycle_note("协议版本被篡改", archived_date="2026-01-20")
        target.write_text(new_content, encoding="utf-8")
        new_hash = ng.compute_sha256(target)
        write_file(
            notes / "archive-seals.json",
            json.dumps(
                {
                    "version": 1,
                    "files": {"archived/architecture/2026-01-10-wire.md": new_hash},
                },
                indent=2,
                sort_keys=True,
            )
            + "\n",
        )

        proc = run_cli(
            "--root", str(self.root), "--base", base_commit, "--format", "json"
        )
        self.assertEqual(proc.returncode, ng.EXIT_TAMPER_OR_SYMLINK)
        self.assertEqual(
            json.loads(proc.stdout)["issues"][0]["code"], "TAMPER_BASE_MODIFIED"
        )

    # T11: Exit code 4 when attacker deletes whole archive-seals.json vs --base
    def test_11_exit_code_4_manifest_deleted_vs_base(self) -> None:
        init_git_repo(self.root)
        notes = self.root / ".agents/notes"
        write_file(
            notes / "archived/testing/2026-01-15-fuzz.md",
            make_lifecycle_note("模糊测试基线", archived_date="2026-01-25"),
        )
        self.assertEqual(
            run_cli("--root", str(self.root), "--seal").returncode, ng.EXIT_OK
        )
        base_commit = git_commit_all(self.root, "sealed fuzz")

        (notes / "archive-seals.json").unlink()
        proc = run_cli(
            "--root", str(self.root), "--base", base_commit, "--format", "json"
        )
        self.assertEqual(proc.returncode, ng.EXIT_TAMPER_OR_SYMLINK)
        codes = {i["code"] for i in json.loads(proc.stdout)["issues"]}
        self.assertIn("TAMPER_BASE_DELETED", codes)

    # T12: Symlink on .agents/notes checked BEFORE reading manifest
    def test_12_symlink_notes_dir_blocked_before_manifest_read(self) -> None:
        outside = Path(tempfile.mkdtemp())
        try:
            write_file(
                outside / "archive-seals.json", "{corrupt json that must never be read"
            )
            (self.root / ".agents").mkdir()
            os.symlink(outside, self.root / ".agents/notes")

            proc = run_cli("--root", str(self.root), "--format", "json")
            self.assertEqual(proc.returncode, ng.EXIT_TAMPER_OR_SYMLINK)
            data = json.loads(proc.stdout)
            self.assertEqual(data["issues"][0]["code"], "SYMLINK_FORBIDDEN")
        finally:
            shutil.rmtree(outside, ignore_errors=True)

    # T13: Symlink on archive-seals.json (broken symlink) & subdirectory symlink -> exit 4
    def test_13_symlink_manifest_and_subdir_blocked_with_exit_4(self) -> None:
        outside = Path(tempfile.mkdtemp())
        try:
            notes = self.root / ".agents/notes"
            notes.mkdir(parents=True)
            os.symlink(outside / "nonexistent.json", notes / "archive-seals.json")
            proc = run_cli("--root", str(self.root), "--format", "json")
            self.assertEqual(proc.returncode, ng.EXIT_TAMPER_OR_SYMLINK)
            self.assertEqual(
                json.loads(proc.stdout)["issues"][0]["code"], "SYMLINK_FORBIDDEN"
            )

            (notes / "archive-seals.json").unlink()
            write_file(
                outside / "2026-01-01-leak.md",
                make_lifecycle_note("外部泄露", archived_date="2026-01-02"),
            )
            (notes / "archived").mkdir()
            os.symlink(outside, notes / "archived/feature")

            proc2 = run_cli("--root", str(self.root), "--format", "json")
            self.assertEqual(proc2.returncode, ng.EXIT_TAMPER_OR_SYMLINK)
            self.assertEqual(
                json.loads(proc2.stdout)["issues"][0]["code"], "SYMLINK_FORBIDDEN"
            )
        finally:
            shutil.rmtree(outside, ignore_errors=True)

    # T14: Symlink masquerading as .DS_Store is STILL caught as exit 4
    def test_14_symlink_named_ds_store_still_rejected(self) -> None:
        notes = self.root / ".agents/notes"
        (notes / "archived/feature").mkdir(parents=True)
        os.symlink("/etc/hosts", notes / "archived/feature/.DS_Store")
        proc = run_cli("--root", str(self.root), "--format", "json")
        self.assertEqual(proc.returncode, ng.EXIT_TAMPER_OR_SYMLINK)
        self.assertEqual(
            json.loads(proc.stdout)["issues"][0]["code"], "SYMLINK_FORBIDDEN"
        )

    # T15: Separate --root (exported snapshot outside git) and --repo (trusted git repo)
    def test_15_exported_snapshot_root_separated_from_trusted_repo(self) -> None:
        repo_dir = self.root / "trusted-repo"
        snapshot_dir = self.root / "exported-snapshot"
        repo_dir.mkdir()
        init_git_repo(repo_dir)

        notes = repo_dir / ".agents/notes"
        write_file(
            notes / "archived/feature/2026-02-10-export.md",
            make_lifecycle_note("导出快照验证", archived_date="2026-02-15"),
        )
        self.assertEqual(
            run_cli("--root", str(repo_dir), "--seal").returncode, ng.EXIT_OK
        )
        base_commit = git_commit_all(repo_dir, "seal export baseline")

        shutil.copytree(repo_dir / ".agents", snapshot_dir / ".agents")
        self.assertFalse((snapshot_dir / ".git").exists())

        proc_ok = run_cli(
            "--root",
            str(snapshot_dir),
            "--repo",
            str(repo_dir),
            "--base",
            base_commit,
            "--format",
            "json",
        )
        self.assertEqual(proc_ok.returncode, ng.EXIT_OK, proc_ok.stdout + proc_ok.stderr)

        tampered = snapshot_dir / ".agents/notes/archived/feature/2026-02-10-export.md"
        tampered.write_text(
            make_lifecycle_note("快照被篡改", archived_date="2026-02-15"),
            encoding="utf-8",
        )
        new_digest = ng.compute_sha256(tampered)
        write_file(
            snapshot_dir / ".agents/notes/archive-seals.json",
            json.dumps(
                {
                    "version": 1,
                    "files": {"archived/feature/2026-02-10-export.md": new_digest},
                },
                sort_keys=True,
                indent=2,
            )
            + "\n",
        )
        proc_fail = run_cli(
            "--root",
            str(snapshot_dir),
            "--repo",
            str(repo_dir),
            "--base",
            base_commit,
            "--format",
            "json",
        )
        self.assertEqual(proc_fail.returncode, ng.EXIT_TAMPER_OR_SYMLINK)

    # T16: Monorepo subdirectory snapshot with --repo-subdir
    def test_16_monorepo_subdir_snapshot_with_repo_subdir(self) -> None:
        repo_dir = self.root / "monorepo"
        snapshot_dir = self.root / "pkg-snapshot"
        repo_dir.mkdir()
        init_git_repo(repo_dir)

        pkg_notes = repo_dir / "packages/core/.agents/notes"
        write_file(
            pkg_notes / "archived/architecture/2026-03-01-core.md",
            make_lifecycle_note("核心包决策", archived_date="2026-03-05"),
        )
        self.assertEqual(
            run_cli("--root", str(repo_dir / "packages/core"), "--seal").returncode,
            ng.EXIT_OK,
        )
        base_commit = git_commit_all(repo_dir, "seal monorepo subpackage")

        shutil.copytree(repo_dir / "packages/core/.agents", snapshot_dir / ".agents")
        proc = run_cli(
            "--root",
            str(snapshot_dir),
            "--repo",
            str(repo_dir),
            "--repo-subdir",
            "packages/core",
            "--base",
            base_commit,
            "--format",
            "json",
        )
        self.assertEqual(proc.returncode, ng.EXIT_OK, proc.stdout + proc.stderr)

    # T17: Deterministic sort_keys=True output & atomic os.replace() write
    def test_17_deterministic_sorted_manifest_and_atomic_write(self) -> None:
        notes = self.root / ".agents/notes"
        p_z = write_file(
            notes / "archived/testing/2026-01-01-z.md",
            make_lifecycle_note("Z 记录", archived_date="2026-01-02"),
        )
        write_file(
            notes / "archive-seals.json",
            json.dumps(
                {
                    "version": 1,
                    "files": {"archived/testing/2026-01-01-z.md": ng.compute_sha256(p_z)},
                },
                indent=2,
            )
            + "\n",
        )
        write_file(
            notes / "archived/architecture/2026-01-01-a.md",
            make_lifecycle_note("A 记录", archived_date="2026-01-02"),
        )

        with mock.patch("notes_guard.os.replace", wraps=os.replace) as spy_replace:
            report = ng.execute_guard(
                root=self.root,
                repo=None,
                repo_subdir_raw=None,
                notes_dir_raw=".agents/notes",
                base=None,
                seal=True,
                cli_mode="auto",
                cli_classes=None,
                cli_policy_path=None,
            )
            self.assertEqual(report.exit_code, ng.EXIT_OK)
            spy_replace.assert_called_once()

        raw_manifest = (notes / "archive-seals.json").read_text(encoding="utf-8")
        parsed = json.loads(raw_manifest)
        expected = json.dumps(parsed, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
        self.assertEqual(raw_manifest, expected)
        self.assertEqual(
            list(parsed["files"].keys()),
            [
                "archived/architecture/2026-01-01-a.md",
                "archived/testing/2026-01-01-z.md",
            ],
        )
        leftover_tmp = [p.name for p in notes.iterdir() if p.name.endswith(".tmp")]
        self.assertEqual(leftover_tmp, [])

    # T18: Research / Paper repo with --notes-dir + --classes (CLI)
    def test_18_research_repo_custom_notes_dir_and_classes_cli(self) -> None:
        notes = self.root / "docs/research-decisions"
        write_file(
            notes / "proposed/theory/2026-04-01-convergence-bound.md",
            make_lifecycle_note("收敛界假设", status="proposed"),
        )
        write_file(
            notes / "implemented/experiment/2026-04-02-ablation-grid.md",
            make_lifecycle_note("消融网格设定", status="implemented"),
        )
        write_file(
            notes / "archived/dataset/2026-03-20-split-v1.md",
            make_lifecycle_note("数据集划分 v1", archived_date="2026-04-05"),
        )

        proc = run_cli(
            "--root",
            str(self.root),
            "--notes-dir",
            "docs/research-decisions",
            "--classes",
            "theory,experiment,dataset,writing",
            "--seal",
            "--format",
            "json",
        )
        self.assertEqual(proc.returncode, ng.EXIT_OK, proc.stdout + proc.stderr)
        data = json.loads(proc.stdout)
        self.assertEqual(data["mode"], "lifecycle")
        self.assertEqual(data["notes_dir"], "docs/research-decisions")
        self.assertEqual(data["counts"]["notes_checked"], 3)
        self.assertEqual(data["counts"]["newly_sealed"], 1)

    # T19: Auto-discovered notes-policy.json with custom classes & title_prefixes
    def test_19_auto_discovered_policy_file_custom_classes_and_prefix(self) -> None:
        notes = self.root / "research/decisions"
        write_file(
            notes / "notes-policy.json",
            json.dumps(
                {
                    "version": 1,
                    "mode": "lifecycle",
                    "classes": ["hypothesis", "protocol", "ablation"],
                    "title_prefixes": ["# Research Note: ", "# Agent Note: "],
                },
                indent=2,
            )
            + "\n",
        )
        write_file(
            notes / "implemented/protocol/2026-05-01-eval-seed.md",
            make_lifecycle_note(
                "固定 5 组随机种子", status="implemented", prefix="# Research Note: "
            ),
        )
        write_file(
            notes / "archived/ablation/2026-04-15-drop-norm.md",
            make_lifecycle_note(
                "移除 LayerNorm 对照",
                archived_date="2026-05-02",
                prefix="# Research Note: ",
            ),
        )

        proc = run_cli(
            "--root",
            str(self.root),
            "--notes-dir",
            "research/decisions",
            "--seal",
            "--format",
            "json",
        )
        self.assertEqual(proc.returncode, ng.EXIT_OK, proc.stdout + proc.stderr)
        data = json.loads(proc.stdout)
        self.assertEqual(data["counts"]["notes_checked"], 2)
        self.assertEqual(data["counts"]["newly_sealed"], 1)

    # T20: --mode adr (flat layout, Nygard + MADR YAML frontmatter)
    def test_20_adr_mode_flat_nygard_and_madr_frontmatter(self) -> None:
        adr_dir = self.root / "docs/adr"
        write_file(
            adr_dir / "0001-record-architecture-decisions.md",
            "# 1. Record Architecture Decisions\n\n## Status\n\nAccepted\n\n## Context\n\nWe need ADRs.\n",
        )
        write_file(
            adr_dir / "ADR-0002-use-postgres.md",
            "---\nstatus: proposed\ndate: 2026-05-01\n---\n\n# Use PostgreSQL\n\nRelational storage fits workload.\n",
        )
        write_file(
            adr_dir / "archived/0000-legacy-kv.md",
            "---\nstatus: superseded\narchived: 2026-04-20\n---\n\n# Legacy KV Store\n\nSuperseded by ADR-0002.\n",
        )

        proc = run_cli(
            "--root",
            str(self.root),
            "--notes-dir",
            "docs/adr",
            "--mode",
            "adr",
            "--seal",
            "--format",
            "json",
        )
        self.assertEqual(proc.returncode, ng.EXIT_OK, proc.stdout + proc.stderr)
        data = json.loads(proc.stdout)
        self.assertEqual(data["mode"], "adr")
        self.assertEqual(data["counts"]["notes_checked"], 3)
        self.assertEqual(data["counts"]["newly_sealed"], 1)
        self.assertEqual(data["newly_sealed_files"], ["archived/0000-legacy-kv.md"])

    # T21: ADR mode rejects archiving a 'proposed' ADR and rejects missing Archived date
    def test_21_adr_mode_rejects_proposed_in_archived_and_missing_archived_date(
        self,
    ) -> None:
        adr_dir = self.root / "docs/adr"
        write_file(
            adr_dir / "archived/0003-still-proposed.md",
            "# 3. Still Proposed\n\nStatus: proposed\nArchived: 2026-05-01\n\nDraft only.\n",
        )
        write_file(
            adr_dir / "archived/0004-no-archived-date.md",
            "# 4. Missing Archived Date\n\nStatus: accepted\n\nBody.\n",
        )

        proc = run_cli(
            "--root",
            str(self.root),
            "--notes-dir",
            "docs/adr",
            "--mode",
            "adr",
            "--seal",
            "--format",
            "json",
        )
        self.assertEqual(proc.returncode, ng.EXIT_VALIDATION)
        codes = {i["code"] for i in json.loads(proc.stdout)["issues"]}
        self.assertIn("NOTE_STATUS_ERROR", codes)
        self.assertIn("NOTE_ARCHIVED_DATE_ERROR", codes)
        self.assertFalse((adr_dir / "archive-seals.json").exists())

    # T22: Exit code precedence — tamper (4) overrides validation error (1)
    def test_22_exit_code_precedence_tamper_4_beats_validation_1(self) -> None:
        notes = self.root / ".agents/notes"
        sealed = write_file(
            notes / "archived/feature/2026-01-10-sealed.md",
            make_lifecycle_note("已封存记录", archived_date="2026-01-15"),
        )
        self.assertEqual(
            run_cli("--root", str(self.root), "--seal").returncode, ng.EXIT_OK
        )

        write_file(notes / "proposed/feature/bad-name.md", "bad\n")
        sealed.write_text(
            make_lifecycle_note("已封存记录被篡改", archived_date="2026-01-15"),
            encoding="utf-8",
        )

        proc = run_cli("--root", str(self.root), "--format", "json")
        self.assertEqual(proc.returncode, ng.EXIT_TAMPER_OR_SYMLINK)
        data = json.loads(proc.stdout)
        exit_codes = {i["exit_code"] for i in data["issues"]}
        self.assertEqual(exit_codes, {ng.EXIT_VALIDATION, ng.EXIT_TAMPER_OR_SYMLINK})

    # T23: Encoding & BOM & invalid calendar date handling (no unhandled crash)
    def test_23_non_utf8_bom_and_invalid_calendar_date(self) -> None:
        notes = self.root / ".agents/notes"
        write_file(notes / "proposed/feature/2026-01-01-non-utf8.md", b"\xff\xfe\x00\x00")
        write_file(
            notes / "proposed/feature/2026-01-02-bom.md",
            ("\ufeff" + make_lifecycle_note("含 BOM", status="proposed")).encode(
                "utf-8"
            ),
        )
        write_file(
            notes / "proposed/feature/2026-02-30-leap.md",
            make_lifecycle_note("无效日期", status="proposed"),
        )

        proc = run_cli("--root", str(self.root), "--format", "json")
        self.assertEqual(proc.returncode, ng.EXIT_VALIDATION)
        codes = {i["code"] for i in json.loads(proc.stdout)["issues"]}
        self.assertIn("NOTE_ENCODING_ERROR", codes)
        self.assertIn("NOTE_BOM_FORBIDDEN", codes)
        self.assertIn("INVALID_DATE", codes)

    # T24: Path traversal in --notes-dir rejected & misplaced archive-seals.json rejected
    def test_24_notes_dir_traversal_and_misplaced_control_file(self) -> None:
        proc_trav = run_cli(
            "--root", str(self.root), "--notes-dir", "../outside", "--format", "json"
        )
        self.assertEqual(proc_trav.returncode, ng.EXIT_USAGE_OR_DATA)
        self.assertEqual(
            json.loads(proc_trav.stdout)["issues"][0]["code"], "INVALID_RELPATH"
        )

        notes = self.root / ".agents/notes"
        write_file(
            notes / "archived/feature/archive-seals.json",
            '{"version": 1, "files": {}}\n',
        )
        proc_misplaced = run_cli("--root", str(self.root), "--format", "json")
        self.assertEqual(proc_misplaced.returncode, ng.EXIT_VALIDATION)
        self.assertEqual(
            json.loads(proc_misplaced.stdout)["issues"][0]["code"],
            "MISPLACED_CONTROL_FILE",
        )

    # T25: Categorized ADR mode + symlinked parent (.agents) + missing git executable (exit 3)
    def test_25_categorized_adr_parent_symlink_and_git_missing(self) -> None:
        adr_dir = self.root / "docs/adr"
        write_file(
            adr_dir / "ml/0001-quantize-int8.md",
            "# 1. Quantize to INT8\n\nStatus: accepted\n\nReduces VRAM by 2x.\n",
        )
        write_file(
            adr_dir / "archived/ml/0000-fp32-only.md",
            "# 0. FP32 Only\n\nStatus: superseded\nArchived: 2026-05-10\n\nReplaced by 0001.\n",
        )
        proc = run_cli(
            "--root",
            str(self.root),
            "--notes-dir",
            "docs/adr",
            "--mode",
            "adr",
            "--classes",
            "ml,infra",
            "--seal",
            "--format",
            "json",
        )
        self.assertEqual(proc.returncode, ng.EXIT_OK, proc.stdout + proc.stderr)
        self.assertEqual(
            json.loads(proc.stdout)["newly_sealed_files"],
            ["archived/ml/0000-fp32-only.md"],
        )

        with mock.patch(
            "notes_guard.subprocess.run", side_effect=FileNotFoundError("git")
        ):
            with self.assertRaises(ng.GuardError) as ctx:
                ng.run_git(self.root, "status")
            self.assertEqual(ctx.exception.exit_code, ng.EXIT_GIT_ERROR)
            self.assertEqual(ctx.exception.code, "GIT_UNAVAILABLE")

        outside = Path(tempfile.mkdtemp())
        try:
            (outside / "notes").mkdir()
            os.symlink(outside, self.root / ".agents")
            proc_parent = run_cli("--root", str(self.root), "--format", "json")
            self.assertEqual(proc_parent.returncode, ng.EXIT_TAMPER_OR_SYMLINK)
            self.assertEqual(
                json.loads(proc_parent.stdout)["issues"][0]["code"], "SYMLINK_FORBIDDEN"
            )
        finally:
            shutil.rmtree(outside, ignore_errors=True)

    # T26: --mode auto detects docs/adr minimal ADR, catches bad status & duplicate ADR IDs
    def test_26_auto_mode_minimal_adr_and_duplicate_id_detection(self) -> None:
        adr_dir = self.root / "docs/adr"
        write_file(
            adr_dir / "0001-postgres-write-model.md",
            "# Use PostgreSQL for Write Model\n\nChosen for ACID transactions and team familiarity; rejected document store due to relational billing invariants.\n",
        )
        proc_ok = run_cli("--root", str(self.root), "--mode", "auto", "--format", "json")
        self.assertEqual(proc_ok.returncode, ng.EXIT_OK, proc_ok.stdout + proc_ok.stderr)
        data = json.loads(proc_ok.stdout)
        self.assertEqual(data["mode"], "adr")
        self.assertEqual(data["notes_dir"], "docs/adr")
        self.assertEqual(data["counts"]["notes_checked"], 1)

        # Add duplicate numeric ID and invalid status ADR
        write_file(
            adr_dir / "ADR-0001-duplicate.md",
            "# Duplicate ID\n\nBody.\n",
        )
        write_file(
            adr_dir / "0002-bad-status.md",
            "# Bad Status\n\nStatus: totally-unknown\n\nBody.\n",
        )
        proc_fail = run_cli("--root", str(self.root), "--mode", "auto", "--format", "json")
        self.assertEqual(proc_fail.returncode, ng.EXIT_VALIDATION)
        codes = {i["code"] for i in json.loads(proc_fail.stdout)["issues"]}
        self.assertIn("ADR_DUPLICATE_ID", codes)
        self.assertIn("NOTE_STATUS_ERROR", codes)

    # T27: --mode auto fail-closed on empty repo + coexistence warning
    def test_27_auto_mode_empty_repo_fail_closed_and_coexistence_warning(self) -> None:
        proc_empty = run_cli("--root", str(self.root), "--mode", "auto", "--format", "json")
        self.assertEqual(proc_empty.returncode, ng.EXIT_VALIDATION)
        self.assertEqual(
            json.loads(proc_empty.stdout)["issues"][0]["code"], "NOTES_DIR_MISSING"
        )

        write_file(
            self.root / ".agents/notes/implemented/feature/2026-06-01-x.md",
            make_lifecycle_note("功能 X", status="implemented"),
        )
        write_file(
            self.root / "docs/adr/0001-y.md",
            "# Decision Y\n\nShort rationale.\n",
        )
        proc_both = run_cli("--root", str(self.root), "--mode", "auto", "--format", "json")
        self.assertEqual(proc_both.returncode, ng.EXIT_OK, proc_both.stdout + proc_both.stderr)
        data = json.loads(proc_both.stdout)
        self.assertEqual(data["mode"], "lifecycle")
        self.assertTrue(any("docs/adr" in w for w in data["warnings"]))

    # T28: Policy downgrade defense — removing a class from notes-policy.json cannot hide deleted seals vs --base
    def test_28_policy_downgrade_cannot_evade_base_tamper_detection(self) -> None:
        init_git_repo(self.root)
        notes = self.root / "docs/research-notes"
        write_file(
            notes / "notes-policy.json",
            json.dumps(
                {"version": 1, "mode": "lifecycle", "classes": ["theory", "dataset"]},
                indent=2,
            )
            + "\n",
        )
        write_file(
            notes / "archived/dataset/2026-01-01-split.md",
            make_lifecycle_note("数据集切分", archived_date="2026-02-01"),
        )
        self.assertEqual(
            run_cli(
                "--root", str(self.root), "--notes-dir", "docs/research-notes", "--seal"
            ).returncode,
            ng.EXIT_OK,
        )
        base_commit = git_commit_all(self.root, "seal dataset split")

        # Attacker drops 'dataset' from policy and wipes the sealed file & entry
        write_file(
            notes / "notes-policy.json",
            json.dumps(
                {"version": 1, "mode": "lifecycle", "classes": ["theory"]},
                indent=2,
            )
            + "\n",
        )
        (notes / "archived/dataset/2026-01-01-split.md").unlink()
        write_file(
            notes / "archive-seals.json",
            json.dumps({"version": 1, "files": {}}, indent=2) + "\n",
        )

        proc = run_cli(
            "--root",
            str(self.root),
            "--notes-dir",
            "docs/research-notes",
            "--base",
            base_commit,
            "--format",
            "json",
        )
        self.assertEqual(proc.returncode, ng.EXIT_TAMPER_OR_SYMLINK)
        self.assertEqual(
            json.loads(proc.stdout)["issues"][0]["code"], "TAMPER_BASE_DELETED"
        )

    # T29: P1 — Trusted --base blocks candidate dir swap, whole-dir deletion & dual-layout evasion
    def test_29_trusted_base_blocks_dir_replacement_whole_dir_deletion_and_dual_layout(
        self,
    ) -> None:
        trusted_repo = self.root / "trusted-repo"
        trusted_repo.mkdir()
        init_git_repo(trusted_repo)

        write_file(
            trusted_repo / "docs/adr/archived/0001-test.md",
            "# 1. Sealed ADR\n\nStatus: implemented\nArchived: 2026-04-01\n\nOriginal rationale.\n",
        )
        self.assertEqual(
            run_cli(
                "--root",
                str(trusted_repo),
                "--notes-dir",
                "docs/adr",
                "--mode",
                "adr",
                "--seal",
            ).returncode,
            ng.EXIT_OK,
        )
        base_sha = git_commit_all(trusted_repo, "seal docs/adr")

        # Case 1: Candidate replaces docs/adr with only .agents/notes/README.md
        snap_swap = self.root / "snap-swap"
        write_file(snap_swap / ".agents/notes/README.md", "# Decoy notes dir\n")
        proc_auto_swap = run_cli(
            "--root",
            str(snap_swap),
            "--repo",
            str(trusted_repo),
            "--base",
            base_sha,
            "--format",
            "json",
        )
        self.assertEqual(proc_auto_swap.returncode, ng.EXIT_TAMPER_OR_SYMLINK)
        self.assertIn(
            "TAMPER_BASE_DELETED",
            {i["code"] for i in json.loads(proc_auto_swap.stdout)["issues"]},
        )

        # Case 2: Explicit --mode adr --notes-dir docs/adr on missing sealed dir -> exit 4 (not 1)
        proc_explicit_missing = run_cli(
            "--root",
            str(snap_swap),
            "--repo",
            str(trusted_repo),
            "--notes-dir",
            "docs/adr",
            "--mode",
            "adr",
            "--base",
            base_sha,
            "--format",
            "json",
        )
        self.assertEqual(proc_explicit_missing.returncode, ng.EXIT_TAMPER_OR_SYMLINK)
        self.assertIn(
            "TAMPER_BASE_DELETED",
            {i["code"] for i in json.loads(proc_explicit_missing.stdout)["issues"]},
        )

        # Case 3: Candidate has both .agents/notes/README.md and docs/adr/README.md (missing seals)
        write_file(snap_swap / "docs/adr/README.md", "# Wiped ADR dir\n")
        proc_dual_wiped = run_cli(
            "--root",
            str(snap_swap),
            "--repo",
            str(trusted_repo),
            "--base",
            base_sha,
            "--format",
            "json",
        )
        self.assertEqual(proc_dual_wiped.returncode, ng.EXIT_TAMPER_OR_SYMLINK)
        self.assertIn(
            "TAMPER_BASE_UNCOVERED_DIR",
            {i["code"] for i in json.loads(proc_dual_wiped.stdout)["issues"]},
        )

        # Case 4: Empty candidate with no decision dirs at all -> still exit 4 vs sealed baseline
        snap_empty = self.root / "snap-empty"
        snap_empty.mkdir()
        proc_empty = run_cli(
            "--root",
            str(snap_empty),
            "--repo",
            str(trusted_repo),
            "--base",
            base_sha,
            "--format",
            "json",
        )
        self.assertEqual(proc_empty.returncode, ng.EXIT_TAMPER_OR_SYMLINK)
        self.assertIn(
            "TAMPER_BASE_DELETED",
            {i["code"] for i in json.loads(proc_empty.stdout)["issues"]},
        )

        # Case 5: Trusted repo has BOTH .agents/notes and docs/adr sealed -> auto refuses, explicit passes
        write_file(
            trusted_repo / ".agents/notes/archived/feature/2026-04-02-dual.md",
            make_lifecycle_note("双布局封存", archived_date="2026-04-10"),
        )
        self.assertEqual(
            run_cli(
                "--root",
                str(trusted_repo),
                "--notes-dir",
                ".agents/notes",
                "--mode",
                "lifecycle",
                "--seal",
            ).returncode,
            ng.EXIT_OK,
        )
        dual_sha = git_commit_all(trusted_repo, "seal both layouts")

        proc_dual_auto = run_cli(
            "--root",
            str(trusted_repo),
            "--base",
            dual_sha,
            "--format",
            "json",
        )
        self.assertEqual(proc_dual_auto.returncode, ng.EXIT_TAMPER_OR_SYMLINK)
        self.assertIn(
            "TAMPER_BASE_UNCOVERED_DIR",
            {i["code"] for i in json.loads(proc_dual_auto.stdout)["issues"]},
        )

        for notes_dir_arg, mode_arg in (
            (".agents/notes", "lifecycle"),
            ("docs/adr", "adr"),
        ):
            proc_ok = run_cli(
                "--root",
                str(trusted_repo),
                "--notes-dir",
                notes_dir_arg,
                "--mode",
                mode_arg,
                "--base",
                dual_sha,
                "--format",
                "json",
            )
            self.assertEqual(
                proc_ok.returncode, ng.EXIT_OK, proc_ok.stdout + proc_ok.stderr
            )

    # T30: P1 — Date-prefixed ADR parsed as full date BEFORE numeric ID (same year, leap day, archived)
    def test_30_date_prefixed_adr_parsing_same_year_leap_day_and_archived(self) -> None:
        adr_dir = self.root / "docs/adr"
        # Same-year valid date ADRs + leap day MUST NOT collide as ID "2026"
        write_file(
            adr_dir / "2026-01-01-a.md",
            "# Decision A\n\nFirst 2026 decision rationale.\n",
        )
        write_file(
            adr_dir / "2026-03-02-b.md",
            "# Decision B\n\nSecond 2026 decision rationale.\n",
        )
        write_file(
            adr_dir / "2024-02-29-leap.md",
            "# Leap Day Decision\n\nValid leap day date.\n",
        )
        write_file(
            adr_dir / "archived/2026-01-15-old.md",
            "# Old Jan Decision\n\nStatus: superseded\nArchived: 2026-04-01\n\nOld rationale.\n",
        )
        write_file(
            adr_dir / "archived/2026-03-20-older.md",
            "# Old Mar Decision\n\nStatus: implemented\nArchived: 2026-04-02\n\nOld rationale.\n",
        )

        proc_seal = run_cli(
            "--root",
            str(self.root),
            "--notes-dir",
            "docs/adr",
            "--mode",
            "adr",
            "--seal",
            "--format",
            "json",
        )
        self.assertEqual(proc_seal.returncode, ng.EXIT_OK, proc_seal.stdout + proc_seal.stderr)
        self.assertEqual(json.loads(proc_seal.stdout)["counts"]["notes_checked"], 5)

        # Immediate read-only re-read passes
        proc_reread = run_cli(
            "--root", str(self.root), "--notes-dir", "docs/adr", "--mode", "adr", "--format", "json"
        )
        self.assertEqual(proc_reread.returncode, ng.EXIT_OK, proc_reread.stdout + proc_reread.stderr)

        # Invalid calendar dates (active, non-leap Feb 29, archived) MUST fail with INVALID_DATE
        write_file(
            adr_dir / "2026-02-30-a.md",
            "# Bad Feb 30\n\nInvalid date must fail.\n",
        )
        write_file(
            adr_dir / "2025-02-29-nonleap.md",
            "# Bad Non-Leap Feb 29\n\nInvalid leap day must fail.\n",
        )
        write_file(
            adr_dir / "archived/2026-02-30-bad-archived.md",
            "# Bad Archived Date\n\nStatus: implemented\nArchived: 2026-04-03\n\nBody.\n",
        )
        proc_bad = run_cli(
            "--root",
            str(self.root),
            "--notes-dir",
            "docs/adr",
            "--mode",
            "adr",
            "--format",
            "json",
        )
        self.assertEqual(proc_bad.returncode, ng.EXIT_VALIDATION)
        bad_issues = json.loads(proc_bad.stdout)["issues"]
        invalid_date_paths = {
            i["path"] for i in bad_issues if i["code"] == "INVALID_DATE"
        }
        self.assertEqual(
            invalid_date_paths,
            {
                "2026-02-30-a.md",
                "2025-02-29-nonleap.md",
                "archived/2026-02-30-bad-archived.md",
            },
        )

    # T31: P2 — --seal rejects backslash filenames before writing & preserves existing manifest
    def test_31_seal_rejects_backslash_attachment_and_roundtrips_read_in_both_modes(
        self,
    ) -> None:
        # Lifecycle mode
        notes = self.root / ".agents/notes"
        write_file(
            notes / "archived/feature/2026-01-10-ok.md",
            make_lifecycle_note("正常归档", archived_date="2026-01-20"),
        )
        self.assertEqual(
            run_cli(
                "--root", str(self.root), "--notes-dir", ".agents/notes", "--mode", "lifecycle", "--seal"
            ).returncode,
            ng.EXIT_OK,
        )
        manifest_path = notes / "archive-seals.json"
        original_bytes = manifest_path.read_bytes()

        # Add POSIX filename containing a literal backslash
        bad_attachment = write_file(
            notes / "archived/feature/foo\\bar.csv", "col1,col2\n1,2\n"
        )
        proc_bad_seal = run_cli(
            "--root",
            str(self.root),
            "--notes-dir",
            ".agents/notes",
            "--mode",
            "lifecycle",
            "--seal",
            "--format",
            "json",
        )
        self.assertEqual(proc_bad_seal.returncode, ng.EXIT_VALIDATION)
        data = json.loads(proc_bad_seal.stdout)
        self.assertFalse(data["sealed_written"])
        self.assertIn("INVALID_PATH", {i["code"] for i in data["issues"]})
        self.assertEqual(manifest_path.read_bytes(), original_bytes)

        # Clean up bad file and verify read-only re-read succeeds
        bad_attachment.unlink()
        self.assertEqual(
            run_cli(
                "--root", str(self.root), "--notes-dir", ".agents/notes", "--mode", "lifecycle"
            ).returncode,
            ng.EXIT_OK,
        )

        # ADR mode
        adr_dir = self.root / "docs/adr"
        write_file(
            adr_dir / "archived/0001-ok.md",
            "# 1. Sealed ADR\n\nStatus: implemented\nArchived: 2026-04-01\n\nBody.\n",
        )
        bad_adr_att = write_file(adr_dir / "archived/foo\\bar.csv", "a,b\n")
        proc_adr_bad = run_cli(
            "--root",
            str(self.root),
            "--notes-dir",
            "docs/adr",
            "--mode",
            "adr",
            "--seal",
            "--format",
            "json",
        )
        self.assertEqual(proc_adr_bad.returncode, ng.EXIT_VALIDATION)
        self.assertFalse((adr_dir / "archive-seals.json").exists())

        bad_adr_att.unlink()
        self.assertEqual(
            run_cli(
                "--root", str(self.root), "--notes-dir", "docs/adr", "--mode", "adr", "--seal"
            ).returncode,
            ng.EXIT_OK,
        )
        self.assertEqual(
            run_cli(
                "--root", str(self.root), "--notes-dir", "docs/adr", "--mode", "adr"
            ).returncode,
            ng.EXIT_OK,
        )

    # T32: P2 — allow_abbrev=False rejects --se and --sea with exit 2 and zero disk writes
    def test_32_allow_abbrev_false_blocks_se_and_sea_without_writing_manifest(
        self,
    ) -> None:
        adr_dir = self.root / "docs/adr"
        write_file(
            adr_dir / "archived/0001-old.md",
            "# 1. Old ADR\n\nStatus: implemented\nArchived: 2026-04-01\n\nRationale.\n",
        )
        for abbrev in ("--se", "--sea"):
            proc = run_cli("--root", str(self.root), abbrev, "--format", "json")
            self.assertEqual(
                proc.returncode,
                ng.EXIT_USAGE_OR_DATA,
                f"Expected exit 2 for abbreviated flag {abbrev!r}, got {proc.returncode}",
            )
            self.assertEqual(
                json.loads(proc.stdout)["issues"][0]["code"], "CLI_ARGUMENT_ERROR"
            )
            self.assertFalse((adr_dir / "archive-seals.json").exists())

    # T33: P2 — ADR blocks archiving 'rejected' status & rejects status-heading-only empty body
    def test_33_adr_blocks_archived_rejected_and_status_heading_only_empty_body(
        self,
    ) -> None:
        adr_dir = self.root / "docs/adr"
        write_file(
            adr_dir / "archived/0001-rejected.md",
            "# 1. Rejected ADR\n\nStatus: rejected\nArchived: 2026-05-01\n\nNever implemented.\n",
        )
        write_file(
            adr_dir / "0002-status-only.md",
            "# 2. Status Heading Only\n\n## Status\n\nAccepted\n",
        )

        proc = run_cli(
            "--root",
            str(self.root),
            "--notes-dir",
            "docs/adr",
            "--mode",
            "adr",
            "--seal",
            "--format",
            "json",
        )
        self.assertEqual(proc.returncode, ng.EXIT_VALIDATION)
        codes = {i["code"] for i in json.loads(proc.stdout)["issues"]}
        self.assertIn("NOTE_STATUS_ERROR", codes)
        self.assertIn("NOTE_EMPTY_BODY", codes)
        self.assertFalse((adr_dir / "archive-seals.json").exists())

        # Adding real body to active ADR makes active ADR valid (after removing rejected archive)
        (adr_dir / "archived/0001-rejected.md").unlink()
        write_file(
            adr_dir / "0002-status-only.md",
            "# 2. Status With Body\n\n## Status\n\nAccepted\n\nChosen to isolate write load.\n",
        )
        proc_ok = run_cli(
            "--root",
            str(self.root),
            "--notes-dir",
            "docs/adr",
            "--mode",
            "adr",
            "--format",
            "json",
        )
        self.assertEqual(proc_ok.returncode, ng.EXIT_OK, proc_ok.stdout + proc_ok.stderr)

    # T34: Error report preserves parsed --mode and --notes-dir context on GuardError
    def test_34_error_report_preserves_adr_mode_and_notes_dir_context(self) -> None:
        adr_dir = self.root / "docs/adr"
        write_file(adr_dir / "archive-seals.json", "{corrupt json")
        proc = run_cli(
            "--root",
            str(self.root),
            "--notes-dir",
            "docs/adr",
            "--mode",
            "adr",
            "--format",
            "json",
        )
        self.assertEqual(proc.returncode, ng.EXIT_USAGE_OR_DATA)
        data = json.loads(proc.stdout)
        self.assertEqual(data["mode"], "adr")
        self.assertEqual(data["notes_dir"], "docs/adr")
        self.assertEqual(data["issues"][0]["code"], "MANIFEST_INVALID_JSON")

    # T37: Empty body, late/conflicting rejected status, comments/fences & duplicate JSON keys
    def test_37_archived_empty_body_rejected_and_metadata_edge_cases(self) -> None:
        # 1. Lifecycle archived note with empty body -> exit 1 NOTE_EMPTY_BODY, refuses --seal
        notes = self.root / ".agents/notes"
        write_file(
            notes / "archived/feature/2026-01-10-empty.md",
            "# Agent Note: 空正文归档\n\nStatus: implemented\nArchived: 2026-02-01\n",
        )
        proc_lc_empty = run_cli(
            "--root", str(self.root), "--notes-dir", ".agents/notes",
            "--mode", "lifecycle", "--seal", "--format", "json",
        )
        self.assertEqual(proc_lc_empty.returncode, ng.EXIT_VALIDATION)
        lc_data = json.loads(proc_lc_empty.stdout)
        self.assertIn("NOTE_EMPTY_BODY", {i["code"] for i in lc_data["issues"]})
        self.assertFalse(lc_data["sealed_written"])
        self.assertFalse((notes / "archive-seals.json").exists())

        # 2. ADR archived empty body + comment-only body + late Status: rejected + conflicting statuses
        adr_dir = self.root / "docs/adr"
        write_file(
            adr_dir / "archived/0001-empty.md",
            "# Empty Archived ADR\n\nArchived: 2026-03-01\n",
        )
        write_file(
            adr_dir / "archived/0002-comment-only.md",
            "# Comment Only ADR\n\nArchived: 2026-03-01\n<!-- Status: accepted -->\n",
        )
        filler_lines = "\n".join(f"Paragraph line {i}." for i in range(1, 30))
        write_file(
            adr_dir / "archived/0003-late-rejected.md",
            f"# Late Rejected ADR\n\nArchived: 2026-03-01\n\n{filler_lines}\n\nStatus: rejected\n",
        )
        write_file(
            adr_dir / "archived/0004-conflict-status.md",
            "# Conflicting Status\n\nStatus: accepted\nStatus: rejected\nArchived: 2026-03-01\n\nReal body.\n",
        )
        write_file(
            adr_dir / "archived/0005-fm-dup.md",
            "---\nstatus: accepted\nstatus: rejected\narchived: 2026-03-01\n---\n\n# Dup FM\n\nReal body.\n",
        )
        write_file(
            adr_dir / "archived/0006-comment-masked-rejected.md",
            "# Masked Rejected\n\n<!--\nStatus: accepted\n-->\nStatus: rejected\nArchived: 2026-03-01\n\nBody.\n",
        )
        proc_adr_bad = run_cli(
            "--root", str(self.root), "--notes-dir", "docs/adr",
            "--mode", "adr", "--seal", "--format", "json",
        )
        self.assertEqual(proc_adr_bad.returncode, ng.EXIT_VALIDATION)
        adr_bad_data = json.loads(proc_adr_bad.stdout)
        self.assertFalse(adr_bad_data["sealed_written"])
        by_path: dict[str, set[str]] = {}
        for item in adr_bad_data["issues"]:
            by_path.setdefault(item["path"] or "", set()).add(item["code"])
        self.assertIn("NOTE_EMPTY_BODY", by_path["archived/0001-empty.md"])
        self.assertIn("NOTE_EMPTY_BODY", by_path["archived/0002-comment-only.md"])
        self.assertIn("NOTE_STATUS_ERROR", by_path["archived/0003-late-rejected.md"])
        self.assertIn("NOTE_STATUS_ERROR", by_path["archived/0004-conflict-status.md"])
        self.assertIn("NOTE_STATUS_ERROR", by_path["archived/0005-fm-dup.md"])
        self.assertIn("NOTE_STATUS_ERROR", by_path["archived/0006-comment-masked-rejected.md"])

        # 3. Status: rejected inside HTML comment or fenced code block MUST NOT false-positive
        adr_ok = self.root / "docs/decisions"
        write_file(
            adr_ok / "archived/0001-comment-and-fence.md",
            (
                "# Safe Example ADR\n\n"
                "Status: implemented\n"
                "Archived: 2026-04-01\n\n"
                "<!-- Example comment: Status: rejected -->\n"
                "```md\n"
                "Status: rejected\n"
                "```\n"
                "Real rationale paragraph.\n"
            ),
        )
        proc_adr_ok = run_cli(
            "--root", str(self.root), "--notes-dir", "docs/decisions",
            "--mode", "adr", "--seal", "--format", "json",
        )
        self.assertEqual(proc_adr_ok.returncode, ng.EXIT_OK, proc_adr_ok.stdout + proc_adr_ok.stderr)

        # 4. Duplicate JSON keys in manifest and policy MUST fail with exit 2
        dup_manifest = '{"version": 1, "files": {}, "files": {}}\n'
        write_file(adr_ok / "archive-seals.json", dup_manifest)
        proc_dup_m = run_cli(
            "--root", str(self.root), "--notes-dir", "docs/decisions",
            "--mode", "adr", "--format", "json",
        )
        self.assertEqual(proc_dup_m.returncode, ng.EXIT_USAGE_OR_DATA)
        self.assertEqual(
            json.loads(proc_dup_m.stdout)["issues"][0]["code"], "MANIFEST_INVALID_JSON"
        )

        bad_policy = self.root / "dup-policy.json"
        write_file(bad_policy, '{"version": 1, "mode": "adr", "mode": "lifecycle"}\n')
        (adr_ok / "archive-seals.json").unlink()
        proc_dup_p = run_cli(
            "--root", str(self.root), "--notes-dir", "docs/decisions",
            "--policy", str(bad_policy), "--format", "json",
        )
        self.assertEqual(proc_dup_p.returncode, ng.EXIT_USAGE_OR_DATA)
        self.assertEqual(
            json.loads(proc_dup_p.stdout)["issues"][0]["code"], "POLICY_INVALID_JSON"
        )

    # T38: Invalid --base wording, explicit --policy, and monorepo --repo-subdir tamper negative test
    def test_38_invalid_base_output_policy_and_monorepo_subpackage_tamper(self) -> None:
        init_git_repo(self.root)
        notes = self.root / "packages/core/.agents/notes"
        archived = write_file(
            notes / "archived/architecture/2026-03-01-core.md",
            make_lifecycle_note("核心子包决策", archived_date="2026-03-05"),
        )
        self.assertEqual(
            run_cli(
                "--root", str(self.root / "packages/core"), "--seal"
            ).returncode,
            ng.EXIT_OK,
        )
        base_sha = git_commit_all(self.root, "seal subpackage")

        # Invalid --base must NOT display "可信基线" in Markdown and must report base_status == "failed"
        proc_bad_md = run_cli(
            "--root", str(self.root / "packages/core"),
            "--base", "NONEXISTENT_COMMIT_REF", "--format", "md",
        )
        self.assertEqual(proc_bad_md.returncode, ng.EXIT_GIT_ERROR)
        self.assertNotIn("可信基线", proc_bad_md.stdout)
        self.assertIn("解析失败", proc_bad_md.stdout)

        proc_bad_json = run_cli(
            "--root", str(self.root / "packages/core"),
            "--base", "NONEXISTENT_COMMIT_REF", "--format", "json",
        )
        self.assertEqual(proc_bad_json.returncode, ng.EXIT_GIT_ERROR)
        bad_j = json.loads(proc_bad_json.stdout)
        self.assertIsNone(bad_j["base_commit"])
        self.assertEqual(bad_j["base_status"], "failed")

        # Valid --base reports resolved baseline manifest details
        proc_ok = run_cli(
            "--root", str(self.root / "packages/core"),
            "--base", base_sha, "--format", "json",
        )
        self.assertEqual(proc_ok.returncode, ng.EXIT_OK, proc_ok.stdout + proc_ok.stderr)
        ok_j = json.loads(proc_ok.stdout)
        self.assertEqual(ok_j["base_status"], "resolved")
        self.assertTrue(ok_j["baseline_manifest_found"])
        self.assertEqual(ok_j["baseline_entries_count"], 1)

        # Monorepo snapshot tamper test: rewriting BOTH file & manifest under --repo-subdir -> exit 4
        snap = self.root / "pkg-snap"
        shutil.copytree(self.root / "packages/core/.agents", snap / ".agents")
        tampered = snap / ".agents/notes/archived/architecture/2026-03-01-core.md"
        tampered.write_text(
            make_lifecycle_note("核心子包被暗改", archived_date="2026-03-05"),
            encoding="utf-8",
        )
        write_file(
            snap / ".agents/notes/archive-seals.json",
            json.dumps(
                {
                    "version": 1,
                    "files": {
                        "archived/architecture/2026-03-01-core.md": ng.compute_sha256(tampered)
                    },
                },
                sort_keys=True,
                indent=2,
            )
            + "\n",
        )
        proc_sub_tamper = run_cli(
            "--root", str(snap),
            "--repo", str(self.root),
            "--repo-subdir", "packages/core",
            "--base", base_sha,
            "--format", "json",
        )
        self.assertEqual(proc_sub_tamper.returncode, ng.EXIT_TAMPER_OR_SYMLINK)
        self.assertEqual(
            json.loads(proc_sub_tamper.stdout)["issues"][0]["code"],
            "TAMPER_BASE_MODIFIED",
        )

        # Explicit --policy override works and invalid schema fails with exit 2
        custom_policy = self.root / "trusted-policy.json"
        write_file(
            custom_policy,
            json.dumps(
                {
                    "version": 1,
                    "mode": "lifecycle",
                    "classes": ["architecture"],
                    "title_prefixes": ["# Agent Note: "],
                }
            )
            + "\n",
        )
        proc_pol_ok = run_cli(
            "--root", str(self.root / "packages/core"),
            "--policy", str(custom_policy),
            "--format", "json",
        )
        self.assertEqual(proc_pol_ok.returncode, ng.EXIT_OK, proc_pol_ok.stdout + proc_pol_ok.stderr)
        self.assertEqual(json.loads(proc_pol_ok.stdout)["classes"], ["architecture"])

        bad_schema_policy = self.root / "bad-schema-policy.json"
        write_file(bad_schema_policy, json.dumps({"version": 1, "unknown_key": 123}))
        proc_pol_bad = run_cli(
            "--root", str(self.root / "packages/core"),
            "--policy", str(bad_schema_policy),
            "--format", "json",
        )
        self.assertEqual(proc_pol_bad.returncode, ng.EXIT_USAGE_OR_DATA)
        self.assertEqual(
            json.loads(proc_pol_bad.stdout)["issues"][0]["code"], "POLICY_SCHEMA_ERROR"
        )
        # Keep unused variable warning away
        self.assertTrue(archived.is_file())

    # T39: --expect-unsealed authorization scope gate, binary attachment & non-seal mtime invariance
    def test_39_seal_scope_expect_unsealed_and_readonly_mtime_invariance(self) -> None:
        notes = self.root / ".agents/notes"
        approved = "archived/architecture/2026-04-01-approved.md"
        stray = "archived/architecture/stray-unapproved.csv"
        bin_att = "archived/architecture/2026-04-01-approved-assets/chart.png"

        write_file(
            notes / approved,
            make_lifecycle_note("已批准归档", archived_date="2026-04-10"),
        )
        write_file(notes / stray, "col\n1\n")
        write_file(notes / bin_att, b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\xff\xfe")

        # 1. Read-only run MUST report complete pending list & preserve exact mtime_ns + bytes
        before_snap = snapshot_tree(self.root)
        proc_ro_md = run_cli("--root", str(self.root), "--format", "md")
        self.assertEqual(proc_ro_md.returncode, ng.EXIT_VALIDATION)
        self.assertIn("完整待封存清单", proc_ro_md.stdout)
        self.assertIn(approved, proc_ro_md.stdout)
        self.assertIn(stray, proc_ro_md.stdout)
        self.assertIn(bin_att, proc_ro_md.stdout)
        self.assertEqual(snapshot_tree(self.root), before_snap)

        proc_ro_json = run_cli("--root", str(self.root), "--format", "json")
        self.assertEqual(proc_ro_json.returncode, ng.EXIT_VALIDATION)
        self.assertEqual(
            json.loads(proc_ro_json.stdout)["unsealed_files"],
            sorted([approved, stray, bin_att]),
        )
        self.assertEqual(snapshot_tree(self.root), before_snap)

        # 2. --seal with --expect-unsealed blocks when stray unapproved file is present (0 disk writes)
        proc_mismatch = run_cli(
            "--root", str(self.root),
            "--expect-unsealed", approved,
            "--expect-unsealed", bin_att,
            "--seal", "--format", "json",
        )
        self.assertEqual(proc_mismatch.returncode, ng.EXIT_VALIDATION)
        mm_data = json.loads(proc_mismatch.stdout)
        self.assertFalse(mm_data["sealed_written"])
        self.assertIn("SEAL_SCOPE_MISMATCH", {i["code"] for i in mm_data["issues"]})
        self.assertEqual(snapshot_tree(self.root), before_snap)

        # 3. Remove stray file -> exact match seals cleanly (including binary .png attachment)
        (notes / stray).unlink()
        proc_seal = run_cli(
            "--root", str(self.root),
            "--expect-unsealed", approved,
            "--expect-unsealed", bin_att,
            "--seal", "--format", "json",
        )
        self.assertEqual(proc_seal.returncode, ng.EXIT_OK, proc_seal.stdout + proc_seal.stderr)
        s_data = json.loads(proc_seal.stdout)
        self.assertTrue(s_data["sealed_written"])
        self.assertEqual(s_data["newly_sealed_files"], sorted([approved, bin_att]))

        # 4. Repeat --seal is idempotent (sealed_written == False) & read-only preserves mtime_ns
        after_seal_snap = snapshot_tree(self.root)
        proc_repeat = run_cli("--root", str(self.root), "--seal", "--format", "json")
        self.assertEqual(proc_repeat.returncode, ng.EXIT_OK)
        self.assertFalse(json.loads(proc_repeat.stdout)["sealed_written"])
        self.assertEqual(snapshot_tree(self.root), after_seal_snap)

        proc_recheck = run_cli("--root", str(self.root), "--format", "json")
        self.assertEqual(proc_recheck.returncode, ng.EXIT_OK)
        self.assertEqual(snapshot_tree(self.root), after_seal_snap)

    # T43: G3 regression — empty code fences & pure HTML comments rejected in both modes;
    # non-empty code blocks allowed; post-seal re-check without --seal/--expect-unsealed passes.
    def test_43_empty_fence_and_comment_only_body_blocked_both_modes(self) -> None:
        # 1. Exact G3 ADR sample: empty tilde fence + whitespace-only backtick fence + active empty fence
        adr_dir = self.root / "docs/adr"
        write_file(
            adr_dir / "archived/0001-reader.md",
            "# Reader\n\nArchived: 2026-01-02\nStatus: implemented\n~~~\n~~~\n",
        )
        proc_adr_tilde = run_cli(
            "--root", str(self.root),
            "--mode", "adr", "--notes-dir", "docs/adr",
            "--expect-unsealed", "archived/0001-reader.md",
            "--seal", "--format", "json",
        )
        self.assertEqual(proc_adr_tilde.returncode, ng.EXIT_VALIDATION)
        adr_tilde_data = json.loads(proc_adr_tilde.stdout)
        self.assertFalse(adr_tilde_data["sealed_written"])
        self.assertIn("NOTE_EMPTY_BODY", {i["code"] for i in adr_tilde_data["issues"]})
        self.assertFalse((adr_dir / "archive-seals.json").exists())

        write_file(
            adr_dir / "archived/0002-ws-fence.md",
            "# WS Fence\n\nArchived: 2026-01-02\nStatus: implemented\n```md\n   \n```\n",
        )
        write_file(
            adr_dir / "0003-active-empty-fence.md",
            "# Active Empty Fence\n\nStatus: accepted\n\n```\n```\n",
        )
        proc_adr_multi = run_cli(
            "--root", str(self.root),
            "--mode", "adr", "--notes-dir", "docs/adr",
            "--seal", "--format", "json",
        )
        self.assertEqual(proc_adr_multi.returncode, ng.EXIT_VALIDATION)
        adr_by_path: dict[str, set[str]] = {}
        for item in json.loads(proc_adr_multi.stdout)["issues"]:
            adr_by_path.setdefault(item["path"] or "", set()).add(item["code"])
        self.assertIn("NOTE_EMPTY_BODY", adr_by_path["archived/0002-ws-fence.md"])
        self.assertIn("NOTE_EMPTY_BODY", adr_by_path["0003-active-empty-fence.md"])
        self.assertFalse((adr_dir / "archive-seals.json").exists())

        # 2. Exact G3 lifecycle sample: pure HTML comment & empty fence in archived and active notes
        lc_dir = self.root / ".agents/notes"
        write_file(
            lc_dir / "archived/architecture/2026-01-01-reader.md",
            "# Agent Note: Reader\n\nStatus: implemented\nArchived: 2026-02-01\n<!-- todo -->",
        )
        proc_lc_comment = run_cli(
            "--root", str(self.root),
            "--mode", "lifecycle", "--notes-dir", ".agents/notes",
            "--expect-unsealed", "archived/architecture/2026-01-01-reader.md",
            "--seal", "--format", "json",
        )
        self.assertEqual(proc_lc_comment.returncode, ng.EXIT_VALIDATION)
        lc_comment_data = json.loads(proc_lc_comment.stdout)
        self.assertFalse(lc_comment_data["sealed_written"])
        self.assertIn("NOTE_EMPTY_BODY", {i["code"] for i in lc_comment_data["issues"]})
        self.assertFalse((lc_dir / "archive-seals.json").exists())

        write_file(
            lc_dir / "archived/architecture/2026-01-02-empty-fence.md",
            "# Agent Note: Empty Fence\n\nStatus: implemented\nArchived: 2026-02-01\n~~~\n~~~\n",
        )
        write_file(
            lc_dir / "proposed/architecture/2026-01-03-comment-only.md",
            "# Agent Note: Active Comment Only\n\nStatus: proposed\n\n<!-- draft only -->\n",
        )
        proc_lc_multi = run_cli(
            "--root", str(self.root),
            "--mode", "lifecycle", "--notes-dir", ".agents/notes",
            "--seal", "--format", "json",
        )
        self.assertEqual(proc_lc_multi.returncode, ng.EXIT_VALIDATION)
        lc_by_path: dict[str, set[str]] = {}
        for item in json.loads(proc_lc_multi.stdout)["issues"]:
            lc_by_path.setdefault(item["path"] or "", set()).add(item["code"])
        self.assertIn("NOTE_EMPTY_BODY", lc_by_path["archived/architecture/2026-01-02-empty-fence.md"])
        self.assertIn("NOTE_EMPTY_BODY", lc_by_path["proposed/architecture/2026-01-03-comment-only.md"])
        self.assertFalse((lc_dir / "archive-seals.json").exists())

        # 3. Positive control: non-empty code fence IS valid substantive body in both modes,
        # and post-seal re-check succeeds only when BOTH --seal and --expect-unsealed are removed.
        ok_adr = self.root / "decisions"
        write_file(
            ok_adr / "archived/0001-code-only.md",
            "# Code Block Rationale\n\nStatus: implemented\nArchived: 2026-04-01\n\n```sql\nSELECT 1;\n```\n",
        )
        proc_ok_seal = run_cli(
            "--root", str(self.root),
            "--mode", "adr", "--notes-dir", "decisions",
            "--expect-unsealed", "archived/0001-code-only.md",
            "--seal", "--format", "json",
        )
        self.assertEqual(proc_ok_seal.returncode, ng.EXIT_OK, proc_ok_seal.stdout + proc_ok_seal.stderr)
        self.assertTrue(json.loads(proc_ok_seal.stdout)["sealed_written"])

        # Re-check keeping stale --expect-unsealed fails with SEAL_SCOPE_MISMATCH
        proc_stale_expect = run_cli(
            "--root", str(self.root),
            "--mode", "adr", "--notes-dir", "decisions",
            "--expect-unsealed", "archived/0001-code-only.md",
            "--format", "json",
        )
        self.assertEqual(proc_stale_expect.returncode, ng.EXIT_VALIDATION)
        self.assertIn(
            "SEAL_SCOPE_MISMATCH",
            {i["code"] for i in json.loads(proc_stale_expect.stdout)["issues"]},
        )

        # Re-check removing BOTH --seal and --expect-unsealed passes cleanly (unsealed=0, newly_sealed=0)
        proc_clean_recheck = run_cli(
            "--root", str(self.root),
            "--mode", "adr", "--notes-dir", "decisions",
            "--format", "json",
        )
        self.assertEqual(proc_clean_recheck.returncode, ng.EXIT_OK, proc_clean_recheck.stdout + proc_clean_recheck.stderr)
        recheck_data = json.loads(proc_clean_recheck.stdout)
        self.assertEqual(recheck_data["counts"]["unsealed"], 0)
        self.assertEqual(recheck_data["counts"]["newly_sealed"], 0)

        ok_lc = self.root / "custom-lc"
        write_file(
            ok_lc / "archived/architecture/2026-04-01-code.md",
            "# Agent Note: Code Body\n\nStatus: implemented\nArchived: 2026-04-05\n```sh\necho ok\n```\n",
        )
        proc_lc_code = run_cli(
            "--root", str(self.root),
            "--mode", "lifecycle", "--notes-dir", "custom-lc",
            "--expect-unsealed", "archived/architecture/2026-04-01-code.md",
            "--seal", "--format", "json",
        )
        self.assertEqual(proc_lc_code.returncode, ng.EXIT_OK, proc_lc_code.stdout + proc_lc_code.stderr)


# ---------------------------------------------------------------------------
# Standalone skill package self-integrity suite (zero ../ & zero orphans)
# ---------------------------------------------------------------------------


MD_LINK_RE = re.compile(r"\[[^\]]*\]\(([^)]+)\)")


class TestSkillPackageIntegrity(unittest.TestCase):
    def test_35_skill_semantics_routing_budget_and_openai_yaml(self) -> None:
        skill_md = SKILL_DIR / "SKILL.md"
        self.assertTrue(skill_md.is_file(), "SKILL.md missing")
        text = skill_md.read_text(encoding="utf-8")
        lines = text.splitlines()
        self.assertGreaterEqual(
            len(lines), 75, f"SKILL.md too short ({len(lines)} lines; target 75-105)"
        )
        self.assertLessEqual(
            len(lines), 105, f"SKILL.md too long ({len(lines)} lines; target 75-105)"
        )
        parsed = ng.parse_simple_frontmatter(lines)
        self.assertIsNotNone(parsed, "SKILL.md frontmatter unclosed")
        meta, _ = parsed
        self.assertEqual(meta.get("name"), "decision-memory")
        self.assertTrue(meta.get("description"), "description must be non-empty")

        # Verify required core semantic sections and guardrails are present
        for marker in (
            "## 既有布局探测与双档路由矩阵",
            "## 入库三门槛与反官僚铁律",
            "## 时空与效力写作规则",
            "## 核心生命周期工作流",
            "## 可选领域术语表协同（零默认税）",
            "## 按需必读路由",
            "## 边界与交付模板",
            "notes_guard.py",
            "PASS 边界",
            "常驻代理执行规则",
        ):
            self.assertIn(marker, text, f"Missing core semantic marker in SKILL.md: {marker}")

        # Verify agents/openai.yaml short_description fits 25-64 chars and names $decision-memory
        yaml_text = (SKILL_DIR / "agents/openai.yaml").read_text(encoding="utf-8")
        m_short = re.search(r'short_description:\s*"([^"]+)"', yaml_text)
        self.assertIsNotNone(m_short, "short_description missing in agents/openai.yaml")
        short_len = len(m_short.group(1))
        self.assertGreaterEqual(short_len, 25, f"short_description too short ({short_len})")
        self.assertLessEqual(short_len, 64, f"short_description too long ({short_len})")
        self.assertIn("$decision-memory", yaml_text)

    def test_36_standalone_links_no_cross_skill_no_orphans_no_private_paths(self) -> None:
        required_files = [
            "SKILL.md",
            "LICENSE",
            "NOTICE",
            "agents/openai.yaml",
            "references/admission-and-tiers.md",
            "references/lifecycle-and-archiving.md",
            "references/glossary-and-notation.md",
            "references/cases.md",
            "references/sources.md",
            "assets/adr-minimal.md",
            "assets/note-proposed.md",
            "assets/note-implemented.md",
            "assets/archived-agents.md",
            "assets/glossary-minimal.md",
            "scripts/notes_guard.py",
            "tests/routing.md",
        ]
        for rel in required_files:
            p = SKILL_DIR / rel
            self.assertTrue(p.is_file(), f"Missing required package file: {rel}")
            self.assertTrue(
                p.read_text(encoding="utf-8").strip(), f"Empty package file: {rel}"
            )

        notice_text = (SKILL_DIR / "NOTICE").read_text(encoding="utf-8")
        self.assertIn("DeepSeek", notice_text)
        self.assertIn("Matt Pocock", notice_text)

        skill_root_resolved = SKILL_DIR.resolve()
        md_files = [
            SKILL_DIR / "SKILL.md",
            *(SKILL_DIR / "references").glob("*.md"),
            *(SKILL_DIR / "assets").glob("*.md"),
        ]

        # Track links from SKILL.md to verify zero orphan references/ or assets/
        linked_from_entry: set[Path] = set()
        graph: dict[Path, set[Path]] = {}

        for md_path in md_files:
            content = md_path.read_text(encoding="utf-8")
            # Ban personal absolute paths anywhere in package docs
            self.assertNotRegex(
                content,
                r"/Users/[A-Za-z0-9._-]+|C:\\Users\\",
                f"Private personal path found in {md_path.relative_to(SKILL_DIR)}",
            )
            # Strip fenced code blocks and HTML comments before checking markdown links
            cleaned = re.sub(r"```.*?```", "", content, flags=re.DOTALL)
            cleaned = re.sub(r"<!--.*?-->", "", cleaned, flags=re.DOTALL)
            targets: set[Path] = set()
            for raw_target in MD_LINK_RE.findall(cleaned):
                target = raw_target.strip().split("#", 1)[0]
                if not target or target.startswith(("http://", "https://", "mailto:")):
                    continue
                self.assertNotIn(
                    "..",
                    Path(target).parts,
                    f"Cross-directory '..' link forbidden in {md_path.relative_to(SKILL_DIR)}: {raw_target}",
                )
                resolved = (md_path.parent / target).resolve()
                self.assertTrue(
                    resolved.is_relative_to(skill_root_resolved),
                    f"Link escapes skill root in {md_path.relative_to(SKILL_DIR)}: {raw_target}",
                )
                self.assertTrue(
                    resolved.exists(),
                    f"Broken local link in {md_path.relative_to(SKILL_DIR)}: {raw_target}",
                )
                targets.add(resolved)
                if md_path == SKILL_DIR / "SKILL.md":
                    linked_from_entry.add(resolved)
            graph[md_path.resolve()] = targets

        # Verify every reference and asset is 1-hop linked from SKILL.md (zero orphans)
        for folder in ("references", "assets"):
            for f in (SKILL_DIR / folder).glob("*.md"):
                self.assertIn(
                    f.resolve(),
                    linked_from_entry,
                    f"Orphan file not linked from SKILL.md: {f.relative_to(SKILL_DIR)}",
                )

        # Verify zero link cycles across markdown files and zero inter-links among references/
        for ref_file in (SKILL_DIR / "references").glob("*.md"):
            self.assertEqual(
                graph.get(ref_file.resolve(), set()),
                set(),
                f"Reference file must not have local relative links (strict 1-hop DAG): {ref_file.name}",
            )

        visiting: set[Path] = set()
        visited: set[Path] = set()

        def has_cycle(node: Path) -> bool:
            if node in visiting:
                return True
            if node in visited:
                return False
            visiting.add(node)
            for nxt in graph.get(node, ()):
                if has_cycle(nxt):
                    return True
            visiting.remove(node)
            visited.add(node)
            return False

        for node in graph:
            self.assertFalse(has_cycle(node), f"Link cycle detected involving {node}")

        # Verify no personal paths in scripts/tests/yaml either
        for extra in (
            SKILL_DIR / "scripts/notes_guard.py",
            SKILL_DIR / "agents/openai.yaml",
            SKILL_DIR / "LICENSE",
            SKILL_DIR / "NOTICE",
            SKILL_DIR / "tests/routing.md",
        ):
            self.assertNotRegex(
                extra.read_text(encoding="utf-8"),
                r"/Users/[A-Za-z0-9._-]+|C:\\Users\\",
                f"Private personal path found in {extra.relative_to(SKILL_DIR)}",
            )

    def test_40_source_catalog_integrity(self) -> None:
        sources_path = SKILL_DIR / "references/sources.md"
        sources_text = sources_path.read_text(encoding="utf-8")
        self.assertIn("# 来源与许可目录", sources_text)
        self.assertRegex(sources_text, r"202\d-\d{2}-\d{2}")
        self.assertIn("`LICENSE`", sources_text)
        self.assertIn("`NOTICE`", sources_text)
        self.assertNotIn("../", sources_text)

        # Verify strict sequential SRC-001..SRC-NNN definition lines in minimalist single-line style
        self.assertNotIn("\n| ", sources_text, "sources.md must not use bloated multi-column tables")
        self.assertNotIn("Tobias Goldschmidt", sources_text)
        self.assertIn("Thomas Goldschmidt", sources_text)
        src_line_re = re.compile(
            r"^- `SRC-(\d{3})` (?:\[[^\]]+\]\(https://[^)\s]+\)|[^|\n]+仅核[^|\n]+)$"
        )
        defined_nums: list[int] = []
        entry_urls: list[str] = []
        for line in sources_text.splitlines():
            if line.startswith("- `SRC-"):
                m = src_line_re.match(line)
                self.assertIsNotNone(m, f"Malformed SRC catalog line: {line}")
                self.assertNotRegex(
                    line,
                    r"\bGPL\b|GPL-|CC-BY-NC",
                    f"Formal SRC catalog must not include GPL or CC-BY-NC source: {line}",
                )
                defined_nums.append(int(m.group(1)))
                entry_urls.extend(re.findall(r"\]\((https://[^)]+)\)", line))

        self.assertGreaterEqual(len(defined_nums), 58, "Expected 58-65 verified sources")
        self.assertLessEqual(len(defined_nums), 65, "Expected 58-65 verified sources")
        self.assertEqual(
            defined_nums,
            list(range(1, len(defined_nums) + 1)),
            f"SRC numbering must be strictly contiguous from SRC-001: {defined_nums}",
        )
        self.assertEqual(
            len(entry_urls),
            len(set(entry_urls)),
            "Duplicate external URLs found across SRC entries",
        )
        self.assertIn("https://github.com/WncFht/agent-maintenance", sources_text)
        self.assertIn("https://github.com/mattpocock/skills", sources_text)

        # Verify SKILL.md links sources.md with Not-When and contains ZERO bare SRC-NNN citations
        skill_text = (SKILL_DIR / "SKILL.md").read_text(encoding="utf-8")
        self.assertNotRegex(skill_text, r"\bSRC-\d{3}\b")
        sources_route_lines = [
            ln for ln in skill_text.splitlines() if "./references/sources.md" in ln
        ]
        self.assertEqual(len(sources_route_lines), 1)
        self.assertIn("常规决策", sources_route_lines[0])

        # Verify every SRC-NNN referenced in other references/*.md exists in defined set
        defined_ids = {f"SRC-{n:03d}" for n in defined_nums}
        for ref_file in (SKILL_DIR / "references").glob("*.md"):
            if ref_file.name == "sources.md":
                continue
            refs_used = set(re.findall(r"\bSRC-\d{3}\b", ref_file.read_text(encoding="utf-8")))
            self.assertTrue(
                refs_used.issubset(defined_ids),
                f"Dangling SRC reference in {ref_file.name}: {refs_used - defined_ids}",
            )

    def test_41_skill_md_exit_codes_and_cli_flags_sync(self) -> None:
        skill_text = (SKILL_DIR / "SKILL.md").read_text(encoding="utf-8")
        parser = ng.build_parser()
        parser_flags = {
            opt
            for action in parser._actions
            for opt in action.option_strings
            if opt.startswith("--") and opt != "--help"
        }
        doc_flags = set(re.findall(r"--[a-z][a-z0-9-]*", skill_text))
        # Ignore non-CLI git flags mentioned in prose (e.g. --untracked-files, --short)
        non_guard_flags = {"--short", "--untracked-files"}
        missing_in_doc = parser_flags - doc_flags
        self.assertEqual(
            missing_in_doc,
            set(),
            f"CLI flags implemented in notes_guard.py but missing in SKILL.md: {missing_in_doc}",
        )
        unknown_in_doc = (doc_flags - non_guard_flags) - parser_flags
        self.assertEqual(
            unknown_in_doc,
            set(),
            f"Unknown CLI flags mentioned in SKILL.md: {unknown_in_doc}",
        )

        # Verify all 5 exit codes & precedence are documented in SKILL.md
        self.assertIn("4 > 3 > 2 > 1 > 0", skill_text)
        for code in ("`0`", "`1`", "`2`", "`3`", "`4`"):
            self.assertIn(code, skill_text, f"Exit code {code} missing from SKILL.md")

        # Verify default CLI code block in SKILL.md is strictly read-only (no --seal) & uses -I -B
        code_blocks = re.findall(r"```sh\n(.*?)```", skill_text, flags=re.DOTALL)
        self.assertTrue(code_blocks, "Expected executable read-only sh block in SKILL.md")
        for block in code_blocks:
            self.assertNotIn("--seal", block, "Default SKILL.md code block must NOT include --seal")
            self.assertIn("python3 -I -B", block)

    def test_42_routing_cases_and_isolated_package_bootstrap(self) -> None:
        routing_text = (SKILL_DIR / "tests/routing.md").read_text(encoding="utf-8")
        self.assertNotIn("../", routing_text)
        for tid in ("`T01`", "`T06`", "`T09`", "`T10`", "`T13`", "`B01`", "`B05`"):
            self.assertIn(tid, routing_text, f"Missing routing case {tid} in tests/routing.md")

        # Standalone copytree into an isolated directory with Chinese & spaces + external CWD
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp_root = Path(tmp_str)
            isolated_skill = tmp_root / "单独 安装" / "decision-memory"
            shutil.copytree(
                SKILL_DIR,
                isolated_skill,
                ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
            )
            sample_repo = tmp_root / "sample-repo"
            write_file(
                sample_repo / "docs/adr/archived/0001-init.md",
                "# 1. Init\n\nStatus: implemented\nArchived: 2026-04-01\n\nChosen for durability.\n",
            )
            isolated_script = isolated_skill / "scripts/notes_guard.py"
            env = {**os.environ, "GIT_CEILING_DIRECTORIES": str(tmp_root)}

            proc_ro = subprocess.run(
                [
                    sys.executable, "-I", "-B", str(isolated_script),
                    "--root", str(sample_repo), "--mode", "auto", "--format", "json",
                ],
                cwd=tmp_root,
                env=env,
                capture_output=True,
                text=True,
                encoding="utf-8",
                check=False,
            )
            self.assertEqual(proc_ro.returncode, ng.EXIT_VALIDATION)
            self.assertEqual(
                json.loads(proc_ro.stdout)["unsealed_files"],
                ["archived/0001-init.md"],
            )

            proc_seal = subprocess.run(
                [
                    sys.executable, "-I", "-B", str(isolated_script),
                    "--root", str(sample_repo), "--notes-dir", "docs/adr", "--mode", "adr",
                    "--expect-unsealed", "archived/0001-init.md", "--seal", "--format", "json",
                ],
                cwd=tmp_root,
                env=env,
                capture_output=True,
                text=True,
                encoding="utf-8",
                check=False,
            )
            self.assertEqual(proc_seal.returncode, ng.EXIT_OK, proc_seal.stdout + proc_seal.stderr)
            self.assertTrue(json.loads(proc_seal.stdout)["sealed_written"])

            proc_verify = subprocess.run(
                [
                    sys.executable, "-I", "-B", str(isolated_script),
                    "--root", str(sample_repo), "--notes-dir", "docs/adr", "--mode", "adr",
                    "--format", "json",
                ],
                cwd=tmp_root,
                env=env,
                capture_output=True,
                text=True,
                encoding="utf-8",
                check=False,
            )
            self.assertEqual(proc_verify.returncode, ng.EXIT_OK, proc_verify.stdout + proc_verify.stderr)


if __name__ == "__main__":
    unittest.main(verbosity=2)
