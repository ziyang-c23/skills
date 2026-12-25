#!/usr/bin/env python3
"""Industrial-grade structure & append-only archive seal guard for decision memory (v2).

Zero third-party dependencies (Python 3.11+ stdlib only).

Exit codes (precedence: 4 > 3 > 2 > 1 > 0):
  0  All checks passed (and manifest atomically updated when --seal adds new entries).
  1  Format/structure/date/encoding/empty-body/status-conflict/duplicate-ID validation error,
     missing notes-dir (when no baseline seals exist), unsealed archive files, or seal-scope mismatch.
  2  CLI argument error (incl. --base option injection or abbreviated flags),
     policy JSON/schema error, or manifest JSON/schema error.
  3  Git unavailable, invalid --repo, unresolvable --base commit, or Git baseline error.
  4  Security violation: sealed content or protected directory tampered/deleted/uncovered
     (vs current manifest or --base), symlink detected, or path escape.
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Any, NoReturn

# ---------------------------------------------------------------------------
# Constants & exit codes
# ---------------------------------------------------------------------------

SCHEMA_VERSION = 2
MANIFEST_VERSION = 1
POLICY_VERSION = 1
MAX_TEXT_FILE_BYTES = 16 * 1024 * 1024  # 16 MiB cap for markdown/JSON metadata reads

MANIFEST_NAME = "archive-seals.json"
POLICY_NAME = "notes-policy.json"

EXIT_OK = 0
EXIT_VALIDATION = 1
EXIT_USAGE_OR_DATA = 2
EXIT_GIT_ERROR = 3
EXIT_TAMPER_OR_SYMLINK = 4

EXIT_PRECEDENCE = {
    EXIT_OK: 0,
    EXIT_VALIDATION: 1,
    EXIT_USAGE_OR_DATA: 2,
    EXIT_GIT_ERROR: 3,
    EXIT_TAMPER_OR_SYMLINK: 4,
}

DEFAULT_NOTES_DIR = ".agents/notes"
AUTO_CANDIDATES: tuple[tuple[str, str], ...] = (
    (".agents/notes", "lifecycle"),
    ("docs/adr", "adr"),
    ("docs/decisions", "adr"),
    ("decisions", "adr"),
)
ADR_CANDIDATE_DIRS: tuple[str, ...] = ("docs/adr", "docs/decisions", "decisions")
ADR_DIR_NAMES = frozenset({"adr", "adrs", "decisions"})

VALID_POLICY_MODES = ("lifecycle", "adr")
VALID_CLI_MODES = ("auto", "lifecycle", "adr")

DEFAULT_CLASSES = (
    "feature",
    "bug-fix",
    "simplification",
    "architecture",
    "process",
    "testing",
)
LIFECYCLE_STATES = ("proposed", "implemented", "rejected", "archived")
ACTIVE_LIFECYCLE_STATES = ("proposed", "implemented", "rejected")
ARCHIVED_STATE = "archived"
ADR_STATUSES = frozenset(
    {"proposed", "accepted", "implemented", "deprecated", "superseded", "rejected"}
)
ADR_NON_ARCHIVABLE_STATUSES = frozenset({"proposed", "rejected"})

META_FILE_NAMES = frozenset({"AGENTS.md", "README.md"})
ROOT_CONTROL_FILES = frozenset({MANIFEST_NAME, POLICY_NAME})
PLACEHOLDER_FILES = frozenset({".gitkeep"})
OS_JUNK_NAMES_LOWER = frozenset(
    {".ds_store", "thumbs.db", "desktop.ini", "ehthumbs.db", "icon\r"}
)

CLASS_SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9._-]*$")
LIFECYCLE_NAME_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})-([^\s/\\]+)\.md$")
# Match full YYYY-MM-DD date BEFORE numeric ADR ID so date prefixes are never parsed as a year ID.
ADR_NAME_RE = re.compile(
    r"^(?:(?P<date>\d{4}-\d{2}-\d{2})|(?:ADR-)?(?P<id>\d{4,}))-(?P<slug>[^\s/\\]+)\.md$"
)
DIGEST_RE = re.compile(r"^[0-9a-f]{64}$")
COMMIT_HASH_RE = re.compile(r"^[0-9a-f]{40}(?:[0-9a-f]{24})?$")
REJECTED_STATUS_RE = re.compile(r"^Status: rejected — \S.*$")
H1_RE = re.compile(r"^#\s+\S")
ADR_STATUS_ANY_RE = re.compile(r"^Status:\s*(.*)$", re.IGNORECASE)
ADR_ARCHIVED_ANY_RE = re.compile(r"^Archived:\s*(.*)$", re.IGNORECASE)
ADR_STATUS_HEADING_RE = re.compile(r"^##\s+Status\s*$", re.IGNORECASE)
FENCE_OPEN_RE = re.compile(r"^ {0,3}(`{3,}|~{3,})")
FRONTMATTER_KV_RE = re.compile(r"^([A-Za-z0-9_-]+)\s*:\s*(.*)$")


# ---------------------------------------------------------------------------
# Data structures & exceptions
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Issue:
    code: str
    exit_code: int
    severity: str  # "security" | "error"
    message: str
    path: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "code": self.code,
            "exit_code": self.exit_code,
            "path": self.path,
            "severity": self.severity,
            "message": self.message,
        }


@dataclass
class Policy:
    mode: str = "lifecycle"
    classes: tuple[str, ...] = DEFAULT_CLASSES
    title_prefixes: tuple[str, ...] = ("# Agent Note: ",)
    source: str = "default"


@dataclass
class GuardReport:
    exit_code: int = EXIT_OK
    mode: str = "unresolved"
    root: str = ""
    repo: str | None = None
    notes_dir: str | None = None
    base: str | None = None
    base_commit: str | None = None
    base_status: str = "not_requested"  # "not_requested" | "resolved" | "failed"
    baseline_manifest_path: str | None = None
    baseline_manifest_found: bool | None = None
    baseline_entries_count: int | None = None
    policy_source: str = "default"
    classes: list[str] = field(default_factory=list)
    seal_requested: bool = False
    sealed_written: bool = False
    notes_checked: int = 0
    archived_files_count: int = 0
    manifest_entries_count: int = 0
    unsealed_count: int = 0
    newly_sealed_count: int = 0
    unsealed_files: list[str] = field(default_factory=list)
    newly_sealed_files: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    issues: list[Issue] = field(default_factory=list)

    def add_issue(
        self,
        exit_code: int,
        code: str,
        message: str,
        path: str | None = None,
    ) -> None:
        severity = "security" if exit_code == EXIT_TAMPER_OR_SYMLINK else "error"
        self.issues.append(
            Issue(
                code=code,
                exit_code=exit_code,
                severity=severity,
                message=message,
                path=path,
            )
        )
        if EXIT_PRECEDENCE[exit_code] > EXIT_PRECEDENCE[self.exit_code]:
            self.exit_code = exit_code

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": SCHEMA_VERSION,
            "ok": self.exit_code == EXIT_OK,
            "exit_code": self.exit_code,
            "mode": self.mode,
            "root": self.root,
            "repo": self.repo,
            "notes_dir": self.notes_dir,
            "base": self.base,
            "base_commit": self.base_commit,
            "base_status": self.base_status,
            "baseline_manifest_path": self.baseline_manifest_path,
            "baseline_manifest_found": self.baseline_manifest_found,
            "baseline_entries_count": self.baseline_entries_count,
            "policy_source": self.policy_source,
            "classes": list(self.classes),
            "seal_requested": self.seal_requested,
            "sealed_written": self.sealed_written,
            "counts": {
                "notes_checked": self.notes_checked,
                "archived_files": self.archived_files_count,
                "manifest_entries": self.manifest_entries_count,
                "unsealed": self.unsealed_count,
                "newly_sealed": self.newly_sealed_count,
                "issues": len(self.issues),
                "warnings": len(self.warnings),
            },
            "unsealed_files": list(self.unsealed_files),
            "newly_sealed_files": list(self.newly_sealed_files),
            "warnings": list(self.warnings),
            "issues": [issue.to_dict() for issue in self.issues],
        }


class GuardError(Exception):
    """Typed failure carrying exact exit code and machine-readable code."""

    def __init__(
        self,
        exit_code: int,
        code: str,
        message: str,
        path: str | None = None,
    ) -> None:
        super().__init__(message)
        self.exit_code = exit_code
        self.code = code
        self.message = message
        self.path = path


class GuardArgumentParser(argparse.ArgumentParser):
    """ArgumentParser that raises GuardError(EXIT_USAGE_OR_DATA) instead of raw exit."""

    def error(self, message: str) -> NoReturn:
        raise GuardError(EXIT_USAGE_OR_DATA, "CLI_ARGUMENT_ERROR", f"参数错误：{message}")


# ---------------------------------------------------------------------------
# Pure helper functions
# ---------------------------------------------------------------------------


def is_os_junk(name: str) -> bool:
    """Return True for OS-generated metadata junk files."""
    return name.lower() in OS_JUNK_NAMES_LOWER or name.startswith("._")


def is_ignored_non_content_file(name: str) -> bool:
    """Return True for OS junk or empty-dir placeholder files."""
    return is_os_junk(name) or name in PLACEHOLDER_FILES


def has_forbidden_path_chars(rel_str: str) -> bool:
    """Return True if a relative POSIX path contains backslashes or control characters."""
    return "\\" in rel_str or any(ord(ch) < 32 or ord(ch) == 127 for ch in rel_str)


def valid_date(value: str) -> bool:
    """Strict ISO calendar date YYYY-MM-DD check."""
    if len(value) != 10:
        return False
    try:
        return dt.date.fromisoformat(value).isoformat() == value
    except ValueError:
        return False


def _json_loads_no_duplicate_keys(raw: str) -> Any:
    """Parse JSON while rejecting duplicate keys in any object."""

    def _reject_duplicates(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        obj: dict[str, Any] = {}
        for key, value in pairs:
            if key in obj:
                raise ValueError(f"JSON 包含重复键：{key!r}")
            obj[key] = value
        return obj

    return json.loads(raw, object_pairs_hook=_reject_duplicates)


def _read_bounded_utf8(path: Path, max_bytes: int = MAX_TEXT_FILE_BYTES) -> str:
    """Read UTF-8 text file up to max_bytes to prevent unbounded memory reads."""
    with path.open("rb") as fh:
        raw_bytes = fh.read(max_bytes + 1)
    if len(raw_bytes) > max_bytes:
        raise ValueError(f"文本文件超过安全读取上限（{max_bytes} 字节）")
    return raw_bytes.decode("utf-8")


def parse_relative_posix_file(raw: str, flag_name: str) -> str:
    """Validate a relative POSIX file path argument (e.g. for --expect-unsealed)."""
    if not raw or raw.strip() != raw or raw.endswith("/") or has_forbidden_path_chars(raw):
        raise GuardError(
            EXIT_USAGE_OR_DATA,
            "INVALID_RELPATH",
            f"{flag_name} 必须为合法相对 POSIX 文件路径：{raw!r}",
        )
    if raw.startswith("/") or re.match(r"^[A-Za-z]:", raw):
        raise GuardError(
            EXIT_USAGE_OR_DATA,
            "INVALID_RELPATH",
            f"{flag_name} 禁止使用绝对路径：{raw!r}",
        )
    path = PurePosixPath(raw)
    if ".." in path.parts or "." in path.parts or str(path) != raw or len(path.parts) < 2:
        raise GuardError(
            EXIT_USAGE_OR_DATA,
            "INVALID_RELPATH",
            f"{flag_name} 必须为规范的归档相对文件路径：{raw!r}",
        )
    return raw


def parse_relative_posix_dir(
    raw: str, flag_name: str, *, allow_dot: bool = False
) -> PurePosixPath:
    """Validate a relative directory argument (no absolute path, no backslash, no '..')."""
    if not raw or raw.strip() != raw:
        raise GuardError(
            EXIT_USAGE_OR_DATA,
            "INVALID_RELPATH",
            f"{flag_name} 不能为空或包含首尾空白：{raw!r}",
        )
    if "\\" in raw:
        raise GuardError(
            EXIT_USAGE_OR_DATA,
            "INVALID_RELPATH",
            f"{flag_name} 必须使用 POSIX 斜杠 '/'，禁止反斜杠：{raw!r}",
        )
    if raw.startswith("/") or re.match(r"^[A-Za-z]:", raw):
        raise GuardError(
            EXIT_USAGE_OR_DATA,
            "INVALID_RELPATH",
            f"{flag_name} 必须为相对路径，不能为绝对路径：{raw!r}",
        )
    path = PurePosixPath(raw)
    if ".." in path.parts:
        raise GuardError(
            EXIT_USAGE_OR_DATA,
            "INVALID_RELPATH",
            f"{flag_name} 禁止包含 '..' 路径穿越：{raw!r}",
        )
    if not allow_dot and (path == PurePosixPath(".") or not path.parts):
        raise GuardError(
            EXIT_USAGE_OR_DATA,
            "INVALID_RELPATH",
            f"{flag_name} 必须指向子目录：{raw!r}",
        )
    return path


def validate_class_names(raw_classes: list[str], source: str) -> tuple[str, ...]:
    """Validate class slug names (lowercase ASCII slug, no reserved state names)."""
    cleaned: list[str] = []
    seen: set[str] = set()
    for item in raw_classes:
        slug = item.strip()
        if (
            not slug
            or not CLASS_SLUG_RE.fullmatch(slug)
            or slug in LIFECYCLE_STATES
            or slug in {".", ".."}
        ):
            raise GuardError(
                EXIT_USAGE_OR_DATA,
                "INVALID_CLASS_NAME",
                f"{source} 包含非法分类名（仅允许小写字母/数字/._- 且不能与状态名冲突）：{item!r}",
            )
        if slug not in seen:
            seen.add(slug)
            cleaned.append(slug)
    return tuple(cleaned)


def parse_classes_csv(raw: str) -> tuple[str, ...]:
    parts = [p.strip() for p in raw.split(",")]
    if not raw.strip() or any(not p for p in parts):
        raise GuardError(
            EXIT_USAGE_OR_DATA,
            "INVALID_CLASSES_ARG",
            f"--classes 不能为空或包含空项：{raw!r}",
        )
    return validate_class_names(parts, "--classes")


def validate_base_ref(base: str) -> None:
    """Reject empty, leading-hyphen option injection, whitespace/control chars, or ':'."""
    if not base:
        raise GuardError(EXIT_USAGE_OR_DATA, "INVALID_BASE_REF", "--base 不能为空")
    if base.startswith("-"):
        raise GuardError(
            EXIT_USAGE_OR_DATA,
            "INVALID_BASE_REF",
            f"非法 --base 参数（禁止以 '-' 开头防止 Git 参数注入）：{base!r}",
        )
    if any(ord(ch) < 32 or ord(ch) == 127 or ch.isspace() for ch in base):
        raise GuardError(
            EXIT_USAGE_OR_DATA,
            "INVALID_BASE_REF",
            f"非法 --base 参数（禁止包含空白或控制字符）：{base!r}",
        )
    if ":" in base:
        raise GuardError(
            EXIT_USAGE_OR_DATA,
            "INVALID_BASE_REF",
            f"非法 --base 参数（禁止包含 ':'）：{base!r}",
        )


def check_symlink_chain(base: Path, rel: PurePosixPath) -> Path | None:
    """Check every component from base down through rel for symlinks (without following)."""
    cur = base
    for part in rel.parts:
        cur = cur / part
        if cur.is_symlink():
            return cur
    return None


def compute_sha256(path: Path) -> str:
    """Streaming SHA-256 hex digest."""
    hasher = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            hasher.update(chunk)
    return hasher.hexdigest()


def atomic_write_text(target: Path, content: str) -> None:
    """Atomically write UTF-8 LF text via sibling temp file + fsync + os.replace()."""
    if target.is_symlink():
        raise GuardError(
            EXIT_TAMPER_OR_SYMLINK,
            "SYMLINK_FORBIDDEN",
            f"拒绝写入软链目标：{target}",
            path=str(target),
        )
    if target.parent.is_symlink():
        raise GuardError(
            EXIT_TAMPER_OR_SYMLINK,
            "SYMLINK_FORBIDDEN",
            f"拒绝在软链目录中写入：{target.parent}",
            path=str(target.parent),
        )
    tmp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            newline="\n",
            dir=target.parent,
            prefix=f".{target.name}.",
            suffix=".tmp",
            delete=False,
        ) as handle:
            tmp_path = Path(handle.name)
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_path, target)
        tmp_path = None
    except OSError as exc:
        raise GuardError(
            EXIT_VALIDATION,
            "MANIFEST_WRITE_ERROR",
            f"原子写入封存清单失败：{exc}",
            path=str(target),
        ) from exc
    finally:
        if tmp_path is not None:
            try:
                tmp_path.unlink(missing_ok=True)
            except OSError:
                pass


# ---------------------------------------------------------------------------
# Auto-detection, policy & manifest loaders
# ---------------------------------------------------------------------------


def infer_mode_from_dir(notes_dir: Path, notes_dir_rel: PurePosixPath) -> str:
    """Infer 'lifecycle' vs 'adr' from directory structure without following symlinks."""
    for state in ACTIVE_LIFECYCLE_STATES:
        cand = notes_dir / state
        if not cand.is_symlink() and cand.is_dir():
            return "lifecycle"
    if notes_dir_rel.name.lower() in ADR_DIR_NAMES:
        return "adr"
    try:
        for entry in os.scandir(notes_dir):
            if entry.is_symlink():
                continue
            if entry.is_file(follow_symlinks=False):
                if (
                    entry.name not in META_FILE_NAMES
                    and entry.name not in ROOT_CONTROL_FILES
                    and not is_ignored_non_content_file(entry.name)
                    and ADR_NAME_RE.fullmatch(entry.name)
                ):
                    return "adr"
    except OSError:
        pass
    return "lifecycle"


def detect_notes_dir_and_mode(
    root_resolved: Path,
    notes_dir_raw: str | None,
    cli_mode: str,
    report: GuardReport,
) -> tuple[PurePosixPath, str | None] | None:
    """Resolve target notes_dir and inferred mode while enforcing pre-read symlink checks."""
    if notes_dir_raw is not None:
        notes_dir_rel = parse_relative_posix_dir(
            notes_dir_raw, "--notes-dir", allow_dot=True
        )
        if notes_dir_rel != PurePosixPath("."):
            hit = check_symlink_chain(root_resolved, notes_dir_rel)
            if hit is not None:
                report.add_issue(
                    EXIT_TAMPER_OR_SYMLINK,
                    "SYMLINK_FORBIDDEN",
                    f"记录目录或其父目录为软链（拒绝读取清单与扫描）：{hit}",
                    path=str(hit),
                )
                return None
        inferred = None if cli_mode == "auto" else cli_mode
        return notes_dir_rel, inferred

    if cli_mode == "lifecycle":
        notes_dir_rel = PurePosixPath(DEFAULT_NOTES_DIR)
        hit = check_symlink_chain(root_resolved, notes_dir_rel)
        if hit is not None:
            report.add_issue(
                EXIT_TAMPER_OR_SYMLINK,
                "SYMLINK_FORBIDDEN",
                f"记录目录或其父目录为软链（拒绝读取清单与扫描）：{hit}",
                path=str(hit),
            )
            return None
        return notes_dir_rel, "lifecycle"

    if cli_mode == "adr":
        for cand_str in ADR_CANDIDATE_DIRS:
            cand_rel = PurePosixPath(cand_str)
            hit = check_symlink_chain(root_resolved, cand_rel)
            if hit is not None:
                report.add_issue(
                    EXIT_TAMPER_OR_SYMLINK,
                    "SYMLINK_FORBIDDEN",
                    f"ADR 目录或其父目录为软链（拒绝读取清单与扫描）：{hit}",
                    path=str(hit),
                )
                return None
            cand_path = root_resolved / cand_rel
            if cand_path.exists() and cand_path.is_dir():
                return cand_rel, "adr"
        return PurePosixPath("docs/adr"), "adr"

    # cli_mode == "auto" and notes_dir_raw is None
    matches: list[tuple[PurePosixPath, str]] = []
    for cand_str, cand_mode in AUTO_CANDIDATES:
        cand_rel = PurePosixPath(cand_str)
        hit = check_symlink_chain(root_resolved, cand_rel)
        if hit is not None:
            report.add_issue(
                EXIT_TAMPER_OR_SYMLINK,
                "SYMLINK_FORBIDDEN",
                f"候选记录目录或其父目录为软链（拒绝读取清单与扫描）：{hit}",
                path=str(hit),
            )
            return None
        cand_path = root_resolved / cand_rel
        if cand_path.exists() and cand_path.is_dir():
            matches.append((cand_rel, cand_mode))

    if not matches:
        report.add_issue(
            EXIT_VALIDATION,
            "NOTES_DIR_MISSING",
            "未检测到决策记录目录（.agents/notes、docs/adr、docs/decisions 或 decisions），不能把空扫描报为通过",
            path=DEFAULT_NOTES_DIR,
        )
        return None

    selected_rel, selected_mode = matches[0]
    if len(matches) > 1:
        others = ", ".join(m[0].as_posix() for m in matches[1:])
        report.warnings.append(
            f"同时检测到其他决策目录（{others}），本次仅校验 {selected_rel.as_posix()}；"
            "如需分别校验请显式指定 --notes-dir 与 --mode。"
        )
    return selected_rel, selected_mode


def load_policy_file(path: Path) -> dict[str, Any]:
    """Load and strictly validate optional notes-policy.json."""
    if path.is_symlink():
        raise GuardError(
            EXIT_TAMPER_OR_SYMLINK,
            "SYMLINK_FORBIDDEN",
            f"策略文件不允许为软链：{path}",
            path=str(path),
        )
    try:
        raw = _read_bounded_utf8(path)
    except (OSError, UnicodeError, ValueError) as exc:
        raise GuardError(
            EXIT_USAGE_OR_DATA,
            "POLICY_READ_ERROR",
            f"无法读取策略文件 {path}：{exc}",
            path=str(path),
        ) from exc
    try:
        data = _json_loads_no_duplicate_keys(raw)
    except (json.JSONDecodeError, ValueError) as exc:
        raise GuardError(
            EXIT_USAGE_OR_DATA,
            "POLICY_INVALID_JSON",
            f"策略文件 JSON 解析失败（{path}）：{exc}",
            path=str(path),
        ) from exc
    if not isinstance(data, dict):
        raise GuardError(
            EXIT_USAGE_OR_DATA,
            "POLICY_SCHEMA_ERROR",
            "策略文件顶层必须为 JSON 对象",
            path=str(path),
        )
    allowed_keys = {"version", "mode", "classes", "title_prefixes"}
    unknown = set(data) - allowed_keys
    if unknown:
        raise GuardError(
            EXIT_USAGE_OR_DATA,
            "POLICY_SCHEMA_ERROR",
            f"策略文件包含未定义字段：{sorted(unknown)}",
            path=str(path),
        )
    version = data.get("version")
    if type(version) is not int or version != POLICY_VERSION:
        raise GuardError(
            EXIT_USAGE_OR_DATA,
            "POLICY_SCHEMA_ERROR",
            f"策略文件 version 必须为整数 {POLICY_VERSION}",
            path=str(path),
        )
    if "mode" in data:
        if not isinstance(data["mode"], str) or data["mode"] not in VALID_POLICY_MODES:
            raise GuardError(
                EXIT_USAGE_OR_DATA,
                "POLICY_SCHEMA_ERROR",
                f"策略文件 mode 必须为 {VALID_POLICY_MODES} 之一",
                path=str(path),
            )
    if "classes" in data:
        if not isinstance(data["classes"], list) or not all(
            isinstance(x, str) for x in data["classes"]
        ):
            raise GuardError(
                EXIT_USAGE_OR_DATA,
                "POLICY_SCHEMA_ERROR",
                "策略文件 classes 必须为字符串数组",
                path=str(path),
            )
    if "title_prefixes" in data:
        tp = data["title_prefixes"]
        if (
            not isinstance(tp, list)
            or not tp
            or not all(
                isinstance(x, str) and x.startswith("# ") and len(x) > 2 for x in tp
            )
        ):
            raise GuardError(
                EXIT_USAGE_OR_DATA,
                "POLICY_SCHEMA_ERROR",
                "策略文件 title_prefixes 必须为非空字符串数组且以 '# ' 开头",
                path=str(path),
            )
    return data


def resolve_policy(
    notes_dir: Path,
    notes_dir_rel: PurePosixPath,
    cli_mode: str,
    inferred_mode: str | None,
    cli_classes: str | None,
    cli_policy_path: Path | None,
) -> Policy:
    """Resolve effective policy: explicit CLI > --policy > <notes-dir>/notes-policy.json > auto/default."""
    file_data: dict[str, Any] = {}
    source = "default"

    if cli_policy_path is not None:
        if cli_policy_path.is_symlink():
            raise GuardError(
                EXIT_TAMPER_OR_SYMLINK,
                "SYMLINK_FORBIDDEN",
                f"策略文件不允许为软链：{cli_policy_path}",
                path=str(cli_policy_path),
            )
        if not cli_policy_path.is_file():
            raise GuardError(
                EXIT_USAGE_OR_DATA,
                "POLICY_NOT_FOUND",
                f"指定的策略文件不存在：{cli_policy_path}",
                path=str(cli_policy_path),
            )
        file_data = load_policy_file(cli_policy_path)
        source = str(cli_policy_path)
    else:
        auto_policy = notes_dir / POLICY_NAME
        if auto_policy.is_symlink():
            raise GuardError(
                EXIT_TAMPER_OR_SYMLINK,
                "SYMLINK_FORBIDDEN",
                f"自动发现的策略文件不允许为软链：{auto_policy}",
                path=str(auto_policy),
            )
        if auto_policy.is_file():
            file_data = load_policy_file(auto_policy)
            source = str(auto_policy)

    if cli_mode != "auto":
        mode = cli_mode
    elif "mode" in file_data:
        mode = file_data["mode"]
    elif inferred_mode is not None:
        mode = inferred_mode
    else:
        mode = infer_mode_from_dir(notes_dir, notes_dir_rel)

    if mode not in VALID_POLICY_MODES:
        raise GuardError(
            EXIT_USAGE_OR_DATA,
            "INVALID_MODE",
            f"不支持的模式：{mode!r}（仅支持 {VALID_POLICY_MODES}）",
        )

    if cli_classes is not None:
        classes = parse_classes_csv(cli_classes)
        source = "cli" if source == "default" else f"{source}+cli"
    elif "classes" in file_data:
        classes = validate_class_names(file_data["classes"], f"策略文件({source})")
    elif mode == "lifecycle":
        classes = DEFAULT_CLASSES
    else:
        classes = ()

    if mode == "lifecycle" and not classes:
        raise GuardError(
            EXIT_USAGE_OR_DATA,
            "POLICY_SCHEMA_ERROR",
            "lifecycle 模式下 classes 不能为空",
        )

    title_prefixes = tuple(file_data.get("title_prefixes", ("# Agent Note: ",)))
    return Policy(
        mode=mode, classes=classes, title_prefixes=title_prefixes, source=source
    )


def load_manifest(
    text: str,
    *,
    mode: str,
    allowed_classes: set[str] | None,
    source: str,
) -> dict[str, str]:
    """Parse and strictly validate archive-seals.json."""
    try:
        data = _json_loads_no_duplicate_keys(text)
    except (json.JSONDecodeError, ValueError) as exc:
        raise GuardError(
            EXIT_USAGE_OR_DATA,
            "MANIFEST_INVALID_JSON",
            f"归档清单 JSON 解析失败（{source}）：{exc}",
            path=source,
        ) from exc

    if not isinstance(data, dict) or set(data) != {"version", "files"}:
        raise GuardError(
            EXIT_USAGE_OR_DATA,
            "MANIFEST_SCHEMA_ERROR",
            f"归档清单格式错误（{source}）：顶层必须且仅包含 version 与 files",
            path=source,
        )
    version = data["version"]
    if type(version) is not int or version != MANIFEST_VERSION:
        raise GuardError(
            EXIT_USAGE_OR_DATA,
            "MANIFEST_SCHEMA_ERROR",
            f"归档清单版本错误（{source}）：version 必须为整数 {MANIFEST_VERSION}",
            path=source,
        )
    files = data["files"]
    if not isinstance(files, dict):
        raise GuardError(
            EXIT_USAGE_OR_DATA,
            "MANIFEST_SCHEMA_ERROR",
            f"归档清单 files 必须为路径到哈希的对象（{source}）",
            path=source,
        )

    validated: dict[str, str] = {}
    for name, digest in files.items():
        if not isinstance(name, str) or not isinstance(digest, str):
            raise GuardError(
                EXIT_USAGE_OR_DATA,
                "MANIFEST_SCHEMA_ERROR",
                f"归档清单项类型非法（{source}）：{name!r}",
                path=source,
            )
        if not name or name.endswith("/") or has_forbidden_path_chars(name):
            raise GuardError(
                EXIT_USAGE_OR_DATA,
                "MANIFEST_SCHEMA_ERROR",
                f"归档清单路径格式非法（{source}）：{name!r}",
                path=source,
            )
        p = PurePosixPath(name)
        if (
            p.is_absolute()
            or ".." in p.parts
            or "." in p.parts
            or str(p) != name
            or len(p.parts) < 2
            or p.parts[0] != ARCHIVED_STATE
            or p.name in META_FILE_NAMES
            or p.name in ROOT_CONTROL_FILES
            or is_ignored_non_content_file(p.name)
            or not DIGEST_RE.fullmatch(digest)
        ):
            raise GuardError(
                EXIT_USAGE_OR_DATA,
                "MANIFEST_SCHEMA_ERROR",
                f"归档清单包含非法封存路径或哈希（{source}）：{name}",
                path=source,
            )
        if allowed_classes is not None:
            if mode == "lifecycle":
                if len(p.parts) < 3 or p.parts[1] not in allowed_classes:
                    raise GuardError(
                        EXIT_USAGE_OR_DATA,
                        "MANIFEST_SCHEMA_ERROR",
                        f"归档清单路径分类不在允许集合内（{source}）：{name}",
                        path=source,
                    )
            elif mode == "adr" and allowed_classes:
                if len(p.parts) < 3 or p.parts[1] not in allowed_classes:
                    raise GuardError(
                        EXIT_USAGE_OR_DATA,
                        "MANIFEST_SCHEMA_ERROR",
                        f"归档清单 ADR 分类不在允许集合内（{source}）：{name}",
                        path=source,
                    )
        validated[name] = digest
    return validated


# ---------------------------------------------------------------------------
# Git baseline verification
# ---------------------------------------------------------------------------


def run_git(repo: Path, *args: str) -> str:
    """Execute git with explicit UTF-8 encoding and typed EXIT_GIT_ERROR failures."""
    try:
        result = subprocess.run(
            ["git", "-C", str(repo), *args],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
    except FileNotFoundError as exc:
        raise GuardError(
            EXIT_GIT_ERROR,
            "GIT_UNAVAILABLE",
            "未找到 git 可执行文件，无法校验 --base 基线",
        ) from exc
    except OSError as exc:
        raise GuardError(
            EXIT_GIT_ERROR,
            "GIT_EXEC_ERROR",
            f"执行 git 进程失败：{exc}",
        ) from exc

    if result.returncode != 0:
        detail = (
            result.stderr.strip() or result.stdout.strip() or f"exit={result.returncode}"
        )
        raise GuardError(EXIT_GIT_ERROR, "GIT_COMMAND_FAILED", f"Git 操作失败：{detail}")
    return result.stdout


def resolve_git_baseline_context(
    *,
    root_resolved: Path,
    repo_arg: Path | None,
    base: str,
) -> tuple[Path, str]:
    """Resolve trusted Git repo top-level and verified full commit hash for --base."""
    validate_base_ref(base)
    repo_candidate = repo_arg if repo_arg is not None else root_resolved
    if not repo_candidate.exists() or not repo_candidate.is_dir():
        raise GuardError(
            EXIT_GIT_ERROR,
            "GIT_REPO_INVALID",
            f"指定的 --repo 目录不存在或不是目录：{repo_candidate}",
            path=str(repo_candidate),
        )
    repo_top = Path(
        run_git(repo_candidate, "rev-parse", "--show-toplevel").strip()
    ).resolve()
    commit = run_git(
        repo_top, "rev-parse", "--verify", "--end-of-options", f"{base}^{{commit}}"
    ).strip()
    if not COMMIT_HASH_RE.fullmatch(commit):
        raise GuardError(
            EXIT_GIT_ERROR,
            "GIT_BASE_INVALID",
            f"--base 无法解析为合法提交哈希：{base!r}",
        )
    return repo_top, commit


def compute_git_manifest_rel(
    *,
    root_resolved: Path,
    repo_top: Path,
    repo_subdir: PurePosixPath | None,
    notes_dir_rel: PurePosixPath,
) -> str:
    """Compute manifest path inside repo_top for a given notes_dir_rel under --root."""
    manifest_rel_from_root = (
        PurePosixPath(MANIFEST_NAME)
        if notes_dir_rel == PurePosixPath(".")
        else notes_dir_rel / MANIFEST_NAME
    )
    if repo_subdir is not None and repo_subdir != PurePosixPath("."):
        return (repo_subdir / manifest_rel_from_root).as_posix()
    if root_resolved.is_relative_to(repo_top):
        rel_root = PurePosixPath(root_resolved.relative_to(repo_top).as_posix())
        return (
            manifest_rel_from_root.as_posix()
            if rel_root == PurePosixPath(".")
            else (rel_root / manifest_rel_from_root).as_posix()
        )
    # Exported snapshot outside repo_top: map snapshot root directly to repo_top.
    return manifest_rel_from_root.as_posix()


def load_manifest_at_commit(
    *,
    repo_top: Path,
    commit: str,
    base_label: str,
    git_manifest_rel: str,
    mode: str,
) -> dict[str, str] | None:
    """Load archive-seals.json at commit; return None if absent, raise exit 4 on 120000 symlink."""
    ls_output = run_git(repo_top, "ls-tree", commit, "--", git_manifest_rel).strip()
    if not ls_output:
        return None
    first_line = ls_output.splitlines()[0]
    mode_bits = first_line.split()[0]
    if mode_bits == "120000":
        raise GuardError(
            EXIT_TAMPER_OR_SYMLINK,
            "SYMLINK_FORBIDDEN",
            f"可信基线 {base_label} 中的归档清单为软链（mode 120000）：{git_manifest_rel}",
            path=git_manifest_rel,
        )
    raw_old = run_git(repo_top, "show", f"{commit}:{git_manifest_rel}")
    return load_manifest(
        raw_old,
        mode=mode,
        allowed_classes=None,  # Keep structural check so historical classes stay tamper-protected.
        source=f"{base_label}:{git_manifest_rel}",
    )


def discover_standard_baseline_manifests(
    *,
    root_resolved: Path,
    repo_top: Path,
    repo_subdir: PurePosixPath | None,
    commit: str,
    base_label: str,
    candidates: tuple[tuple[str, str], ...] = AUTO_CANDIDATES,
) -> list[tuple[PurePosixPath, str, dict[str, str]]]:
    """Enumerate all standard decision directories that have manifests at trusted commit."""
    discovered: list[tuple[PurePosixPath, str, dict[str, str]]] = []
    for cand_str, cand_mode in candidates:
        cand_rel = PurePosixPath(cand_str)
        git_rel = compute_git_manifest_rel(
            root_resolved=root_resolved,
            repo_top=repo_top,
            repo_subdir=repo_subdir,
            notes_dir_rel=cand_rel,
        )
        manifest = load_manifest_at_commit(
            repo_top=repo_top,
            commit=commit,
            base_label=base_label,
            git_manifest_rel=git_rel,
            mode=cand_mode,
        )
        if manifest is not None:
            discovered.append((cand_rel, cand_mode, manifest))
    return discovered


def check_uncovered_baseline_dirs(
    *,
    root_resolved: Path,
    baseline_standard: list[tuple[PurePosixPath, str, dict[str, str]]],
    covered_dir: PurePosixPath | None,
    report: GuardReport,
) -> None:
    """Fail with exit 4 when --base auto mode does not cover a baseline-sealed standard dir."""
    for cand_rel, cand_mode, manifest in baseline_standard:
        if not manifest:
            continue
        if covered_dir is not None and cand_rel == covered_dir:
            continue
        cand_path = root_resolved / cand_rel
        cand_posix = cand_rel.as_posix()
        if not cand_path.exists():
            report.add_issue(
                EXIT_TAMPER_OR_SYMLINK,
                "TAMPER_BASE_DELETED",
                (
                    f"可信基线中存在已封存目录 {cand_posix}（含 {len(manifest)} 项封存记录），"
                    f"但候选工作区中该目录已缺失；请显式校验 --notes-dir {cand_posix} --mode {cand_mode}"
                ),
                path=cand_posix,
            )
        else:
            report.add_issue(
                EXIT_TAMPER_OR_SYMLINK,
                "TAMPER_BASE_UNCOVERED_DIR",
                (
                    f"可信基线中存在已封存目录 {cand_posix}（含 {len(manifest)} 项封存记录），"
                    f"本次 --mode auto 未覆盖该目录；请在 CI 中逐一显式指定 --notes-dir {cand_posix} --mode {cand_mode}"
                ),
                path=cand_posix,
            )


# ---------------------------------------------------------------------------
# Note format validators
# ---------------------------------------------------------------------------


def read_utf8_lines(path: Path, rel_label: str, report: GuardReport) -> list[str] | None:
    """Read UTF-8 note text and reject decoding errors, oversized files, or UTF-8 BOM."""
    try:
        raw_text = _read_bounded_utf8(path)
    except UnicodeError as exc:
        report.add_issue(
            EXIT_VALIDATION,
            "NOTE_ENCODING_ERROR",
            f"记录不是合法 UTF-8 编码：{exc}",
            path=rel_label,
        )
        return None
    except (OSError, ValueError) as exc:
        report.add_issue(
            EXIT_VALIDATION,
            "NOTE_READ_ERROR",
            f"无法读取记录文件：{exc}",
            path=rel_label,
        )
        return None
    if raw_text.startswith("\ufeff"):
        report.add_issue(
            EXIT_VALIDATION,
            "NOTE_BOM_FORBIDDEN",
            "记录禁止包含 UTF-8 BOM",
            path=rel_label,
        )
        return None
    return raw_text.splitlines()


def check_lifecycle_note(
    path: Path,
    rel_label: str,
    state: str,
    title_prefixes: tuple[str, ...],
    report: GuardReport,
) -> None:
    """Validate standard lifecycle note metadata & non-empty body."""
    lines = read_utf8_lines(path, rel_label, report)
    if lines is None:
        return
    if len(lines) < 4:
        report.add_issue(
            EXIT_VALIDATION,
            "NOTE_FORMAT_ERROR",
            "记录行数不足，至少需要标题、空行、状态与后续行",
            path=rel_label,
        )
        return

    matched_prefix = next((p for p in title_prefixes if lines[0].startswith(p)), None)
    if (
        matched_prefix is None
        or not lines[0][len(matched_prefix) :].strip()
        or lines[1] != ""
    ):
        report.add_issue(
            EXIT_VALIDATION,
            "NOTE_FORMAT_ERROR",
            f"标题前缀（允许 {list(title_prefixes)}）、非空标题或第二行空行不符合格式",
            path=rel_label,
        )
        return

    expected = "implemented" if state == ARCHIVED_STATE else state
    status_line = lines[2]
    if expected == "rejected":
        if not REJECTED_STATUS_RE.fullmatch(status_line):
            report.add_issue(
                EXIT_VALIDATION,
                "NOTE_STATUS_ERROR",
                "rejected 记录须使用 'Status: rejected — <原因>' 格式",
                path=rel_label,
            )
    elif status_line != f"Status: {expected}":
        report.add_issue(
            EXIT_VALIDATION,
            "NOTE_STATUS_ERROR",
            f"状态与目录不一致，期望 'Status: {expected}'，实际为 {status_line!r}",
            path=rel_label,
        )

    if state == ARCHIVED_STATE:
        if not lines[3].startswith("Archived: ") or not valid_date(lines[3][10:]):
            report.add_issue(
                EXIT_VALIDATION,
                "NOTE_ARCHIVED_DATE_ERROR",
                "归档记录第 4 行必须为有效的 'Archived: YYYY-MM-DD'",
                path=rel_label,
            )
        if not _has_substantive_body(_classify_markdown_lines(lines, start_idx=4)):
            report.add_issue(
                EXIT_VALIDATION,
                "NOTE_EMPTY_BODY",
                "归档记录正文不能为空",
                path=rel_label,
            )
        return

    if lines[3] != "":
        report.add_issue(
            EXIT_VALIDATION,
            "NOTE_FORMAT_ERROR",
            "状态行之后（第 4 行）应为空行",
            path=rel_label,
        )
    if not _has_substantive_body(_classify_markdown_lines(lines, start_idx=4)):
        report.add_issue(
            EXIT_VALIDATION,
            "NOTE_EMPTY_BODY",
            "记录正文不能为空",
            path=rel_label,
        )


def _parse_simple_frontmatter_strict(
    lines: list[str],
) -> tuple[dict[str, str], list[str], list[str]] | None:
    """Parse flat YAML frontmatter (--- ... ---) and track duplicate keys; None if unclosed."""
    if not lines or lines[0].strip() != "---":
        return {}, lines, []
    meta: dict[str, str] = {}
    dup_keys: list[str] = []
    for idx in range(1, len(lines)):
        if lines[idx].strip() == "---":
            return meta, lines[idx + 1 :], dup_keys
        ln = lines[idx].strip()
        if not ln or ln.startswith("#"):
            continue
        m = FRONTMATTER_KV_RE.fullmatch(ln)
        if m:
            key = m.group(1).lower()
            val = m.group(2).strip()
            if len(val) >= 2 and val[0] == val[-1] and val[0] in {"'", '"'}:
                val = val[1:-1].strip()
            if key in meta and key not in dup_keys:
                dup_keys.append(key)
            meta[key] = val
    return None


def parse_simple_frontmatter(
    lines: list[str],
) -> tuple[dict[str, str], list[str]] | None:
    """Parse flat YAML frontmatter (--- ... ---) if present; return None if unclosed."""
    parsed = _parse_simple_frontmatter_strict(lines)
    if parsed is None:
        return None
    meta, body_lines, _ = parsed
    return meta, body_lines


def _strip_html_comments_line(line: str, in_comment: bool) -> tuple[str, bool]:
    """Strip HTML comment spans from one line while tracking multi-line comment state."""
    out: list[str] = []
    pos = 0
    n = len(line)
    while pos < n:
        if in_comment:
            end_idx = line.find("-->", pos)
            if end_idx == -1:
                return "".join(out), True
            in_comment = False
            pos = end_idx + 3
        else:
            start_idx = line.find("<!--", pos)
            if start_idx == -1:
                out.append(line[pos:])
                break
            out.append(line[pos:start_idx])
            in_comment = True
            pos = start_idx + 4
    return "".join(out), in_comment


def _classify_markdown_lines(
    lines: list[str],
    start_idx: int = 0,
) -> dict[int, tuple[str, str]]:
    """Classify markdown lines from start_idx into ('normal' | 'fence_delim' | 'fence_body').

    - 'normal': outside code fences, with HTML comments stripped.
    - 'fence_delim': opening/closing ``` or ~~~ delimiter line (not substantive body).
    - 'fence_body': line inside a fenced code block (substantive iff non-whitespace; ignored as metadata).
    """
    classified: dict[int, tuple[str, str]] = {}
    in_fence_char: str | None = None
    in_fence_len = 0
    in_comment = False

    for idx in range(start_idx, len(lines)):
        raw_ln = lines[idx]
        if in_fence_char is not None:
            stripped_close = raw_ln.lstrip(" ")
            if (
                len(raw_ln) - len(stripped_close) <= 3
                and stripped_close.startswith(in_fence_char * in_fence_len)
                and not stripped_close.rstrip().replace(in_fence_char, "")
            ):
                in_fence_char = None
                in_fence_len = 0
                classified[idx] = ("", "fence_delim")
            else:
                classified[idx] = (raw_ln, "fence_body")
            continue

        fence_m = FENCE_OPEN_RE.match(raw_ln)
        if fence_m and not in_comment:
            marker = fence_m.group(1)
            in_fence_char = marker[0]
            in_fence_len = len(marker)
            classified[idx] = ("", "fence_delim")
            continue

        visible, in_comment = _strip_html_comments_line(raw_ln, in_comment)
        classified[idx] = (visible, "normal")

    return classified


def _has_substantive_body(
    classified: dict[int, tuple[str, str]],
    skip_indices: set[int] | frozenset[int] = frozenset(),
) -> bool:
    """Return True iff there is non-whitespace prose or non-empty fenced content."""
    return any(
        kind != "fence_delim" and bool(visible.strip())
        for idx, (visible, kind) in classified.items()
        if idx not in skip_indices
    )


def check_adr_note(
    path: Path,
    rel_label: str,
    archived: bool,
    report: GuardReport,
) -> None:
    """Validate ADR note (minimal, Nygard ## Status, or MADR YAML frontmatter)."""
    lines = read_utf8_lines(path, rel_label, report)
    if lines is None:
        return
    parsed = _parse_simple_frontmatter_strict(lines)
    if parsed is None:
        report.add_issue(
            EXIT_VALIDATION,
            "NOTE_FORMAT_ERROR",
            "ADR YAML frontmatter 未闭合（缺少结束 '---'）",
            path=rel_label,
        )
        return
    frontmatter, body_lines, dup_keys = parsed

    if "status" in dup_keys:
        report.add_issue(
            EXIT_VALIDATION,
            "NOTE_STATUS_ERROR",
            "ADR frontmatter 包含重复的 status 字段",
            path=rel_label,
        )
    if "archived" in dup_keys:
        report.add_issue(
            EXIT_VALIDATION,
            "NOTE_ARCHIVED_DATE_ERROR",
            "ADR frontmatter 包含重复的 archived 字段",
            path=rel_label,
        )

    # Locate H1 heading (skipping blank lines / pure HTML comments before H1)
    h1_idx: int | None = None
    in_comment_pre = False
    for idx, ln in enumerate(body_lines):
        visible_pre, in_comment_pre = _strip_html_comments_line(ln, in_comment_pre)
        if visible_pre.strip():
            if H1_RE.match(visible_pre.lstrip()):
                h1_idx = idx
            break
    if h1_idx is None:
        report.add_issue(
            EXIT_VALIDATION,
            "NOTE_FORMAT_ERROR",
            "ADR 必须以非空一级标题 '# <标题>' 开头",
            path=rel_label,
        )
        return

    status_entries: list[str] = []
    archived_entries: list[str] = []
    has_empty_status = False
    has_empty_archived = False

    if "status" in frontmatter:
        if frontmatter["status"]:
            status_entries.append(frontmatter["status"])
        else:
            has_empty_status = True
    if "archived" in frontmatter:
        if frontmatter["archived"]:
            archived_entries.append(frontmatter["archived"])
        else:
            has_empty_archived = True

    # Single pass after H1: ignore metadata inside fenced code blocks or HTML comments,
    # scan entire document for explicit Status/Archived declarations, and track substantive body.
    consumed_indices: set[int] = {h1_idx}
    classified_after_h1 = _classify_markdown_lines(body_lines, start_idx=h1_idx + 1)

    idx = h1_idx + 1
    while idx < len(body_lines):
        visible, kind = classified_after_h1[idx]
        if kind != "normal":
            idx += 1
            continue
        stripped = visible.strip()
        if not stripped:
            idx += 1
            continue

        m_st = ADR_STATUS_ANY_RE.fullmatch(stripped)
        if m_st:
            consumed_indices.add(idx)
            val = m_st.group(1).strip()
            if val:
                status_entries.append(val)
            else:
                has_empty_status = True
            idx += 1
            continue

        m_ar = ADR_ARCHIVED_ANY_RE.fullmatch(stripped)
        if m_ar:
            consumed_indices.add(idx)
            val = m_ar.group(1).strip()
            if val:
                archived_entries.append(val)
            else:
                has_empty_archived = True
            idx += 1
            continue

        if ADR_STATUS_HEADING_RE.fullmatch(stripped):
            consumed_indices.add(idx)
            found_val = False
            for sub in range(idx + 1, min(len(body_lines), idx + 6)):
                sub_vis, sub_kind = classified_after_h1[sub]
                if sub_kind != "normal":
                    break
                cand = sub_vis.strip()
                if not cand:
                    continue
                if cand.startswith("#"):
                    break
                consumed_indices.add(sub)
                status_entries.append(cand)
                found_val = True
                break
            if not found_val:
                has_empty_status = True
            idx += 1
            continue

        idx += 1

    # Validate explicit status declarations
    if has_empty_status:
        report.add_issue(
            EXIT_VALIDATION,
            "NOTE_STATUS_ERROR",
            "ADR 状态声明不能为空",
            path=rel_label,
        )

    valid_tokens: list[str] = []
    for raw_st in status_entries:
        tok = re.split(r"[\s—\-:(]", raw_st, maxsplit=1)[0].lower()
        if tok not in ADR_STATUSES:
            report.add_issue(
                EXIT_VALIDATION,
                "NOTE_STATUS_ERROR",
                f"ADR 状态非法：{raw_st!r}（允许 {sorted(ADR_STATUSES)}）",
                path=rel_label,
            )
        else:
            valid_tokens.append(tok)

    distinct_tokens = sorted(set(valid_tokens))
    if len(distinct_tokens) > 1:
        report.add_issue(
            EXIT_VALIDATION,
            "NOTE_STATUS_ERROR",
            f"ADR 状态声明存在冲突：{distinct_tokens}",
            path=rel_label,
        )

    # Validate explicit archived declarations
    valid_archived_dates: list[str] = []
    if has_empty_archived:
        report.add_issue(
            EXIT_VALIDATION,
            "NOTE_ARCHIVED_DATE_ERROR",
            "ADR 归档日期声明不能为空",
            path=rel_label,
        )
    for raw_ar in archived_entries:
        if not valid_date(raw_ar):
            report.add_issue(
                EXIT_VALIDATION,
                "NOTE_ARCHIVED_DATE_ERROR",
                f"ADR 归档日期格式或日历日期无效：{raw_ar!r}",
                path=rel_label,
            )
        else:
            valid_archived_dates.append(raw_ar)

    if len(set(valid_archived_dates)) > 1:
        report.add_issue(
            EXIT_VALIDATION,
            "NOTE_ARCHIVED_DATE_ERROR",
            f"ADR 归档日期声明存在冲突：{sorted(set(valid_archived_dates))}",
            path=rel_label,
        )

    if archived:
        for tok in distinct_tokens:
            if tok in ADR_NON_ARCHIVABLE_STATUSES:
                report.add_issue(
                    EXIT_VALIDATION,
                    "NOTE_STATUS_ERROR",
                    f"{tok} 状态的 ADR 未曾实施，禁止归档封存",
                    path=rel_label,
                )
        if not valid_archived_dates and not has_empty_archived and not archived_entries:
            report.add_issue(
                EXIT_VALIDATION,
                "NOTE_ARCHIVED_DATE_ERROR",
                "已归档 ADR 必须包含有效的 Archived: YYYY-MM-DD（或 frontmatter archived）",
                path=rel_label,
            )

    # Both active and archived ADRs must have substantive body beyond H1, metadata, empty fences & comments
    if not _has_substantive_body(classified_after_h1, skip_indices=consumed_indices):
        report.add_issue(
            EXIT_VALIDATION,
            "NOTE_EMPTY_BODY",
            "归档 ADR 正文不能为空" if archived else "ADR 正文不能为空",
            path=rel_label,
        )


def validate_adr_markdown_entry(
    *,
    abs_path: Path,
    rel_str: str,
    name: str,
    parts_len: int,
    expected_depth: int,
    id_scope: str,
    archived: bool,
    seen_adr_ids: dict[tuple[str, str], str],
    report: GuardReport,
) -> bool:
    """Unified filename, date, numeric-ID dedup, and content check for active & archived ADRs."""
    match = ADR_NAME_RE.fullmatch(name)
    if parts_len != expected_depth or not match:
        code = "INVALID_ARCHIVE_NOTE_NAME" if archived else "INVALID_ACTIVE_NOTE_NAME"
        msg = (
            f"archived 下 ADR 命名或层级错误：{rel_str}"
            if archived
            else f"ADR 记录命名不符合规范（需 NNNN-slug.md、ADR-NNNN-slug.md 或 YYYY-MM-DD-slug.md）：{rel_str}"
        )
        report.add_issue(EXIT_VALIDATION, code, msg, path=rel_str)
        return False

    date_part = match.group("date")
    id_part = match.group("id")
    if date_part is not None:
        if not valid_date(date_part):
            report.add_issue(
                EXIT_VALIDATION,
                "INVALID_DATE",
                f"ADR 文件名日期无效：{rel_str}",
                path=rel_str,
            )
    elif id_part is not None:
        key = (id_scope, id_part)
        if key in seen_adr_ids:
            report.add_issue(
                EXIT_VALIDATION,
                "ADR_DUPLICATE_ID",
                f"重复的 ADR 编号 {id_part}（与 {seen_adr_ids[key]} 冲突）",
                path=rel_str,
            )
        else:
            seen_adr_ids[key] = rel_str

    check_adr_note(abs_path, rel_str, archived=archived, report=report)
    return True


# ---------------------------------------------------------------------------
# Safe recursive scanner (no symlink traversal)
# ---------------------------------------------------------------------------


def walk_files_safely(
    notes_dir: Path,
    notes_dir_resolved: Path,
    report: GuardReport,
) -> list[tuple[Path, PurePosixPath]]:
    """Recursively enumerate regular files without ever following symlinks."""
    collected: list[tuple[Path, PurePosixPath]] = []

    def _scan_dir(current_dir: Path, rel_dir: PurePosixPath) -> None:
        try:
            entries = sorted(os.scandir(current_dir), key=lambda e: e.name)
        except OSError as exc:
            report.add_issue(
                EXIT_VALIDATION,
                "DIR_READ_ERROR",
                f"无法扫描目录：{exc}",
                path=rel_dir.as_posix() if rel_dir.parts else ".",
            )
            return

        for entry in entries:
            rel_path = (
                PurePosixPath(entry.name)
                if not rel_dir.parts or rel_dir == PurePosixPath(".")
                else rel_dir / entry.name
            )
            rel_str = rel_path.as_posix()
            entry_path = Path(entry.path)

            # Check symlink BEFORE any junk/meta skip so symlinks can never hide behind junk names.
            if entry.is_symlink():
                report.add_issue(
                    EXIT_TAMPER_OR_SYMLINK,
                    "SYMLINK_FORBIDDEN",
                    f"记录目录内禁止存在软链：{rel_str}",
                    path=rel_str,
                )
                continue

            if entry.is_dir(follow_symlinks=False):
                _scan_dir(entry_path, rel_path)
                continue

            if entry.is_file(follow_symlinks=False):
                try:
                    resolved = entry_path.resolve()
                except OSError as exc:
                    report.add_issue(
                        EXIT_TAMPER_OR_SYMLINK,
                        "PATH_RESOLVE_ERROR",
                        f"无法解析文件路径：{exc}",
                        path=rel_str,
                    )
                    continue
                if not resolved.is_relative_to(notes_dir_resolved):
                    report.add_issue(
                        EXIT_TAMPER_OR_SYMLINK,
                        "PATH_ESCAPE",
                        f"文件路径逃逸出记录根目录：{rel_str}",
                        path=rel_str,
                    )
                    continue
                collected.append((entry_path, rel_path))
                continue

            # Reject FIFOs, sockets, device nodes
            report.add_issue(
                EXIT_VALIDATION,
                "INVALID_FILE_TYPE",
                f"记录目录内存在非常规文件（FIFO/socket/设备节点）：{rel_str}",
                path=rel_str,
            )

    _scan_dir(notes_dir, PurePosixPath("."))
    return collected


# ---------------------------------------------------------------------------
# Core execution engine
# ---------------------------------------------------------------------------


def execute_guard(
    *,
    root: Path,
    repo: Path | None,
    repo_subdir_raw: str | None,
    notes_dir_raw: str | None,
    base: str | None,
    seal: bool,
    cli_mode: str,
    cli_classes: str | None,
    cli_policy_path: Path | None,
    expect_unsealed: list[str] | None = None,
    report: GuardReport | None = None,
) -> GuardReport:
    if report is None:
        report = GuardReport(
            mode=cli_mode if cli_mode in VALID_POLICY_MODES else "auto",
            root=str(root),
            repo=str(repo) if repo is not None else None,
            notes_dir=notes_dir_raw,
            base=base,
            base_status="failed" if base is not None else "not_requested",
            seal_requested=seal,
        )

    # 1. Validate optional relative path arguments, --expect-unsealed & --base early
    repo_subdir: PurePosixPath | None = None
    if repo_subdir_raw:
        repo_subdir = parse_relative_posix_dir(
            repo_subdir_raw, "--repo-subdir", allow_dot=True
        )
    expected_unsealed_set: set[str] | None = None
    if expect_unsealed is not None:
        expected_unsealed_set = {
            parse_relative_posix_file(item, "--expect-unsealed")
            for item in expect_unsealed
        }
    if base is not None:
        report.base_status = "failed"
        validate_base_ref(base)

    # 2. Validate --root existence
    if not root.exists() or not root.is_dir():
        report.add_issue(
            EXIT_USAGE_OR_DATA,
            "INVALID_ROOT",
            f"--root 不存在或不是目录：{root}",
            path=str(root),
        )
        return report

    root_resolved = root.resolve()
    report.root = str(root_resolved)

    # 2b. Resolve trusted Git baseline context early so missing/replaced directories cannot evade --base
    baseline_ctx: tuple[Path, str] | None = None
    baseline_standard: list[tuple[PurePosixPath, str, dict[str, str]]] = []
    is_auto_dir_selection = notes_dir_raw is None and cli_mode in ("auto", "adr")
    if base is not None:
        repo_top, base_commit = resolve_git_baseline_context(
            root_resolved=root_resolved,
            repo_arg=repo,
            base=base,
        )
        baseline_ctx = (repo_top, base_commit)
        report.base_commit = base_commit
        report.base_status = "resolved"
        if is_auto_dir_selection:
            baseline_candidates = (
                AUTO_CANDIDATES
                if cli_mode == "auto"
                else tuple((d, "adr") for d in ADR_CANDIDATE_DIRS)
            )
            baseline_standard = discover_standard_baseline_manifests(
                root_resolved=root_resolved,
                repo_top=repo_top,
                repo_subdir=repo_subdir,
                commit=base_commit,
                base_label=base,
                candidates=baseline_candidates,
            )

    # 3. Detect or validate notes_dir with pre-read symlink chain gate
    detected = detect_notes_dir_and_mode(root_resolved, notes_dir_raw, cli_mode, report)
    if detected is None:
        if baseline_ctx is not None and is_auto_dir_selection:
            check_uncovered_baseline_dirs(
                root_resolved=root_resolved,
                baseline_standard=baseline_standard,
                covered_dir=None,
                report=report,
            )
        return report
    notes_dir_rel, inferred_mode = detected
    report.notes_dir = notes_dir_rel.as_posix()
    if inferred_mode in VALID_POLICY_MODES:
        report.mode = inferred_mode

    # 3b. In --mode auto with --base, fail closed if any baseline-sealed standard dir is uncovered
    if baseline_ctx is not None and is_auto_dir_selection:
        check_uncovered_baseline_dirs(
            root_resolved=root_resolved,
            baseline_standard=baseline_standard,
            covered_dir=notes_dir_rel,
            report=report,
        )

    notes_dir = (
        root_resolved
        if notes_dir_rel == PurePosixPath(".")
        else root_resolved / notes_dir_rel
    )
    if not notes_dir.exists() or not notes_dir.is_dir():
        # If trusted --base has sealed records under this missing directory, escalate to exit 4.
        if baseline_ctx is not None and base is not None:
            repo_top, base_commit = baseline_ctx
            git_manifest_rel = compute_git_manifest_rel(
                root_resolved=root_resolved,
                repo_top=repo_top,
                repo_subdir=repo_subdir,
                notes_dir_rel=notes_dir_rel,
            )
            old_manifest = load_manifest_at_commit(
                repo_top=repo_top,
                commit=base_commit,
                base_label=base,
                git_manifest_rel=git_manifest_rel,
                mode=report.mode,
            )
            if old_manifest:
                for name in sorted(old_manifest):
                    report.add_issue(
                        EXIT_TAMPER_OR_SYMLINK,
                        "TAMPER_BASE_DELETED",
                        f"可信基线中已封存目录及记录整体缺失：{notes_dir_rel.as_posix()}/{name}",
                        path=name,
                    )
        report.add_issue(
            EXIT_VALIDATION,
            "NOTES_DIR_MISSING",
            f"缺少记录目录 {notes_dir_rel.as_posix()}，不能把空扫描报为通过",
            path=notes_dir_rel.as_posix(),
        )
        return report

    notes_dir_resolved = notes_dir.resolve()
    if not notes_dir_resolved.is_relative_to(root_resolved):
        report.add_issue(
            EXIT_TAMPER_OR_SYMLINK,
            "PATH_ESCAPE",
            f"记录目录解析后越界逃逸出 --root：{notes_dir_resolved}",
            path=notes_dir_rel.as_posix(),
        )
        return report

    # 4. Symlink check on archive-seals.json BEFORE reading it
    manifest_path = notes_dir / MANIFEST_NAME
    if manifest_path.is_symlink():
        report.add_issue(
            EXIT_TAMPER_OR_SYMLINK,
            "SYMLINK_FORBIDDEN",
            f"归档清单不允许为软链：{manifest_path}",
            path=MANIFEST_NAME,
        )
        return report

    # 5. Resolve policy (checks policy symlink internally)
    policy = resolve_policy(
        notes_dir, notes_dir_rel, cli_mode, inferred_mode, cli_classes, cli_policy_path
    )
    report.mode = policy.mode
    report.classes = list(policy.classes)
    report.policy_source = policy.source
    allowed_classes = set(policy.classes)

    # 6. Load current manifest (if present)
    current_manifest: dict[str, str] = {}
    if manifest_path.exists():
        if not manifest_path.is_file():
            report.add_issue(
                EXIT_USAGE_OR_DATA,
                "MANIFEST_NOT_FILE",
                f"归档清单不是普通文件：{manifest_path}",
                path=MANIFEST_NAME,
            )
            return report
        try:
            manifest_text = _read_bounded_utf8(manifest_path)
        except (OSError, UnicodeError, ValueError) as exc:
            report.add_issue(
                EXIT_USAGE_OR_DATA,
                "MANIFEST_READ_ERROR",
                f"无法以 UTF-8 读取归档清单：{exc}",
                path=MANIFEST_NAME,
            )
            return report
        current_manifest = load_manifest(
            manifest_text,
            mode=policy.mode,
            allowed_classes=allowed_classes,
            source=str(manifest_path),
        )

    # 7. Compare against trusted --base baseline (if specified)
    if baseline_ctx is not None and base is not None:
        repo_top, base_commit = baseline_ctx
        git_manifest_rel = compute_git_manifest_rel(
            root_resolved=root_resolved,
            repo_top=repo_top,
            repo_subdir=repo_subdir,
            notes_dir_rel=notes_dir_rel,
        )
        old_manifest_raw = load_manifest_at_commit(
            repo_top=repo_top,
            commit=base_commit,
            base_label=base,
            git_manifest_rel=git_manifest_rel,
            mode=policy.mode,
        )
        report.baseline_manifest_path = git_manifest_rel
        report.baseline_manifest_found = old_manifest_raw is not None
        report.baseline_entries_count = (
            len(old_manifest_raw) if old_manifest_raw is not None else 0
        )
        old_manifest = old_manifest_raw or {}
        for name, digest in sorted(old_manifest.items()):
            if name not in current_manifest:
                report.add_issue(
                    EXIT_TAMPER_OR_SYMLINK,
                    "TAMPER_BASE_DELETED",
                    f"可信基线中的封存项被删除：{name}",
                    path=name,
                )
            elif current_manifest[name] != digest:
                report.add_issue(
                    EXIT_TAMPER_OR_SYMLINK,
                    "TAMPER_BASE_MODIFIED",
                    f"可信基线中的封存项哈希被修改：{name}",
                    path=name,
                )

    # 8. Walk notes_dir safely and validate files
    entries = walk_files_safely(notes_dir, notes_dir_resolved, report)
    found_archived: dict[str, str] = {}
    seen_adr_ids: dict[tuple[str, str], str] = {}
    note_count = 0

    for abs_path, rel_path in entries:
        parts = rel_path.parts
        rel_str = rel_path.as_posix()
        name = rel_path.name

        # Ignore OS junk & .gitkeep everywhere (symlinks already rejected above)
        if is_ignored_non_content_file(name):
            continue

        # Reject backslashes or control chars in any content path so --seal never emits unreadable manifests
        if has_forbidden_path_chars(rel_str):
            report.add_issue(
                EXIT_VALIDATION,
                "INVALID_PATH",
                f"文件路径禁止包含反斜杠或控制字符：{rel_str!r}",
                path=rel_str,
            )
            continue

        # Control files allowed ONLY at notes_dir root
        if len(parts) == 1 and name in ROOT_CONTROL_FILES:
            continue
        if name in ROOT_CONTROL_FILES:
            report.add_issue(
                EXIT_VALIDATION,
                "MISPLACED_CONTROL_FILE",
                f"控制文件只能位于记录根目录：{rel_str}",
                path=rel_str,
            )
            continue

        # Meta docs (AGENTS.md / README.md) allowed at directory boundaries
        if name in META_FILE_NAMES:
            continue

        is_markdown = abs_path.suffix.lower() == ".md"

        if policy.mode == "lifecycle":
            if (
                len(parts) < 3
                or parts[0] not in LIFECYCLE_STATES
                or parts[1] not in allowed_classes
            ):
                report.add_issue(
                    EXIT_VALIDATION,
                    "INVALID_PATH",
                    f"非法生命周期或分类路径：{rel_str}",
                    path=rel_str,
                )
                continue

            state = parts[0]
            if state == ARCHIVED_STATE:
                found_archived[rel_str] = compute_sha256(abs_path)
                if is_markdown:
                    match = LIFECYCLE_NAME_RE.fullmatch(name)
                    if len(parts) != 3 or not match:
                        report.add_issue(
                            EXIT_VALIDATION,
                            "INVALID_ARCHIVE_NOTE_NAME",
                            f"archived 下 Markdown 记录命名或层级错误（必须为 archived/<class>/YYYY-MM-DD-topic.md）：{rel_str}",
                            path=rel_str,
                        )
                        continue
                    if not valid_date(match.group(1)):
                        report.add_issue(
                            EXIT_VALIDATION,
                            "INVALID_DATE",
                            f"文件名日期无效：{rel_str}",
                            path=rel_str,
                        )
                    check_lifecycle_note(
                        abs_path, rel_str, ARCHIVED_STATE, policy.title_prefixes, report
                    )
                    note_count += 1
            else:
                match = LIFECYCLE_NAME_RE.fullmatch(name)
                if len(parts) != 3 or not match:
                    report.add_issue(
                        EXIT_VALIDATION,
                        "INVALID_ACTIVE_NOTE_NAME",
                        f"active 记录命名或层级错误（必须为 <state>/<class>/YYYY-MM-DD-topic.md）：{rel_str}",
                        path=rel_str,
                    )
                    continue
                if not valid_date(match.group(1)):
                    report.add_issue(
                        EXIT_VALIDATION,
                        "INVALID_DATE",
                        f"文件名日期无效：{rel_str}",
                        path=rel_str,
                    )
                check_lifecycle_note(
                    abs_path, rel_str, state, policy.title_prefixes, report
                )
                note_count += 1

        else:  # policy.mode == "adr"
            use_classes = bool(allowed_classes)
            is_archived_adr = parts[0] == ARCHIVED_STATE
            if is_archived_adr:
                if use_classes:
                    if len(parts) < 3 or parts[1] not in allowed_classes:
                        report.add_issue(
                            EXIT_VALIDATION,
                            "INVALID_PATH",
                            f"ADR 归档路径缺少有效分类：{rel_str}",
                            path=rel_str,
                        )
                        continue
                    expected_depth = 3
                    id_scope = parts[1]
                else:
                    if len(parts) < 2:
                        report.add_issue(
                            EXIT_VALIDATION,
                            "INVALID_PATH",
                            f"非法 ADR 归档路径：{rel_str}",
                            path=rel_str,
                        )
                        continue
                    expected_depth = 2
                    id_scope = "."
                found_archived[rel_str] = compute_sha256(abs_path)
                if not is_markdown:
                    continue
            else:
                if use_classes:
                    if len(parts) != 2 or parts[0] not in allowed_classes:
                        report.add_issue(
                            EXIT_VALIDATION,
                            "INVALID_PATH",
                            f"非法 ADR 分类或层级路径：{rel_str}",
                            path=rel_str,
                        )
                        continue
                    expected_depth = 2
                    id_scope = parts[0]
                else:
                    if len(parts) != 1:
                        report.add_issue(
                            EXIT_VALIDATION,
                            "INVALID_PATH",
                            f"扁平 ADR 模式下 active 记录必须位于记录根目录：{rel_str}",
                            path=rel_str,
                        )
                        continue
                    expected_depth = 1
                    id_scope = "."

            if validate_adr_markdown_entry(
                abs_path=abs_path,
                rel_str=rel_str,
                name=name,
                parts_len=len(parts),
                expected_depth=expected_depth,
                id_scope=id_scope,
                archived=is_archived_adr,
                seen_adr_ids=seen_adr_ids,
                report=report,
            ):
                note_count += 1

    # 9. Verify all existing manifest entries against disk (tamper/delete detection -> exit 4)
    for name, expected_digest in sorted(current_manifest.items()):
        actual_digest = found_archived.get(name)
        if actual_digest is None:
            report.add_issue(
                EXIT_TAMPER_OR_SYMLINK,
                "TAMPER_FILE_MISSING",
                f"已封存文件丢失：{name}",
                path=name,
            )
        elif actual_digest != expected_digest:
            report.add_issue(
                EXIT_TAMPER_OR_SYMLINK,
                "TAMPER_FILE_MODIFIED",
                f"已封存文件内容被篡改（SHA-256 不匹配）：{name}",
                path=name,
            )

    # 10. Compute unsealed vs newly_sealed strictly (with optional --expect-unsealed scope gate)
    new_names = sorted(found_archived.keys() - current_manifest.keys())
    report.notes_checked = note_count
    report.archived_files_count = len(found_archived)
    report.manifest_entries_count = len(current_manifest)

    if expected_unsealed_set is not None:
        actual_set = set(new_names)
        extra_unsealed = sorted(actual_set - expected_unsealed_set)
        missing_unsealed = sorted(expected_unsealed_set - actual_set)
        if extra_unsealed or missing_unsealed:
            parts_msg: list[str] = []
            if extra_unsealed:
                parts_msg.append(f"多出未核准待封存项：{extra_unsealed}")
            if missing_unsealed:
                parts_msg.append(f"缺少预期待封存项：{missing_unsealed}")
            report.add_issue(
                EXIT_VALIDATION,
                "SEAL_SCOPE_MISMATCH",
                "待封存集合与 --expect-unsealed 授权清单不一致（已停止写盘）："
                + "；".join(parts_msg),
                path=extra_unsealed[0] if extra_unsealed else missing_unsealed[0],
            )

    if new_names and not seal:
        report.unsealed_count = len(new_names)
        report.newly_sealed_count = 0
        report.unsealed_files = new_names
        for name in new_names:
            report.add_issue(
                EXIT_VALIDATION,
                "UNSEALED_FILE",
                f"归档文件尚未封存（只读检查未写盘；须逐项核对完整待封存清单、完整 diff 及封存授权后再显式执行 --seal）：{name}",
                path=name,
            )
    elif new_names and seal:
        if report.issues:
            # Never seal when ANY validation, Git, scope-mismatch, or security issue exists.
            report.unsealed_count = len(new_names)
            report.newly_sealed_count = 0
            report.unsealed_files = new_names
        else:
            # Append-only: never recalculate existing hashes; sort keys deterministically.
            merged = dict(current_manifest)
            for name in new_names:
                merged[name] = found_archived[name]
            payload = (
                json.dumps(
                    {"version": MANIFEST_VERSION, "files": dict(sorted(merged.items()))},
                    ensure_ascii=False,
                    indent=2,
                    sort_keys=True,
                )
                + "\n"
            )
            # Pre-write roundtrip validation guarantees --seal can never emit an unreadable manifest.
            load_manifest(
                payload,
                mode=policy.mode,
                allowed_classes=allowed_classes,
                source=f"<pending:{MANIFEST_NAME}>",
            )
            atomic_write_text(manifest_path, payload)
            report.sealed_written = True
            report.unsealed_count = 0
            report.newly_sealed_count = len(new_names)
            report.newly_sealed_files = new_names
            report.manifest_entries_count = len(merged)

    if found_archived and base is None:
        report.warnings.append("仅核对当前清单；完整冻结保护还需要可信 --base。")

    return report


# ---------------------------------------------------------------------------
# Output formatters & CLI entrypoint
# ---------------------------------------------------------------------------


def format_markdown(report: GuardReport) -> str:
    """Render concise, unambiguous Markdown summary."""
    status_label = (
        "PASS" if report.exit_code == EXIT_OK else f"FAIL (exit {report.exit_code})"
    )
    notes_dir_label = report.notes_dir if report.notes_dir is not None else "未选定"
    lines = [
        f"## Notes Guard v2 — {status_label}",
        "",
        (
            f"- 模式：`{report.mode}` ｜ 记录目录：`{notes_dir_label}` ｜ "
            f"已校验记录：{report.notes_checked} 个 ｜ 归档文件：{report.archived_files_count} 个 ｜ "
            f"清单已封存：{report.manifest_entries_count} 个 ｜ "
            f"待封存：{report.unsealed_count} 个 ｜ 本次新增封存：{report.newly_sealed_count} 个"
        ),
    ]
    if report.base:
        if report.base_commit and report.base_status == "resolved":
            base_line = f"- 基线提交（已解析）：`{report.base}` (`{report.base_commit[:12]}`)"
            if report.baseline_manifest_path is not None:
                found_label = (
                    f"已找到，{report.baseline_entries_count} 项"
                    if report.baseline_manifest_found
                    else "基线中不存在，0 项"
                )
                base_line += f" ｜ 基线清单：`{report.baseline_manifest_path}`（{found_label}）"
            lines.append(base_line)
        else:
            lines.append(f"- 请求基线：`{report.base}`（解析失败，未完成基线比较）")
    if report.unsealed_files:
        lines.append(
            f"- 完整待封存清单（共 {len(report.unsealed_files)} 项，未获封存授权严禁执行 --seal）："
            + ", ".join(f"`{p}`" for p in report.unsealed_files)
        )
    if report.newly_sealed_files:
        lines.append(
            "- 本次新增封存项：" + ", ".join(f"`{p}`" for p in report.newly_sealed_files)
        )
    for warn in report.warnings:
        lines.append(f"- 提示：{warn}")
    if report.issues:
        lines.append("")
        lines.append("### 问题列表")
        for issue in report.issues:
            loc = f" (`{issue.path}`)" if issue.path else ""
            lines.append(
                f"- [{issue.code}｜exit={issue.exit_code}]{loc} {issue.message}"
            )
    return "\n".join(lines) + "\n"


def format_json(report: GuardReport) -> str:
    return (
        json.dumps(report.to_dict(), ensure_ascii=False, indent=2, sort_keys=True)
        + "\n"
    )


def build_parser() -> GuardArgumentParser:
    parser = GuardArgumentParser(
        prog="notes_guard.py",
        description="检查决策记录目录结构、元数据与追加式防篡改归档清单（v2）。",
        allow_abbrev=False,
    )
    parser.add_argument("--root", type=Path, required=True, help="候选工作区根目录")
    parser.add_argument(
        "--repo",
        type=Path,
        default=None,
        help="用于 --base 基线校验的可信 Git 仓库目录（默认与 --root 相同）",
    )
    parser.add_argument(
        "--repo-subdir",
        default=None,
        help="当 --root 是仓库子目录的导出快照时，指定该快照在 --repo 中的相对子路径",
    )
    parser.add_argument(
        "--base",
        default=None,
        help="由可信 CI/工作流提供的目标历史提交（禁止以 '-' 开头）",
    )
    parser.add_argument(
        "--seal",
        action="store_true",
        help="审阅封存 diff 后，仅追加新增归档文件的 SHA-256 哈希（原子写，禁止缩写）",
    )
    parser.add_argument(
        "--expect-unsealed",
        action="append",
        default=None,
        metavar="REL_PATH",
        help="可选：显式声明本次获准封存的归档相对路径（可重复指定）；与实际待封存集不一致即拒绝写盘",
    )
    parser.add_argument(
        "--notes-dir",
        default=None,
        help=f"相对于 --root 的记录目录路径（省略时在 auto 模式下自动探测 {DEFAULT_NOTES_DIR} 或 docs/adr）",
    )
    parser.add_argument(
        "--classes",
        default=None,
        help="逗号分隔的允许分类列表（完整替换策略文件与内置分类，例如 theory,experiment,dataset）",
    )
    parser.add_argument(
        "--policy",
        type=Path,
        default=None,
        help=f"可选 JSON 策略文件路径（默认自动读取 <notes-dir>/{POLICY_NAME}）",
    )
    parser.add_argument(
        "--mode",
        choices=VALID_CLI_MODES,
        default="auto",
        help="校验模式：auto（自动探测，默认）、lifecycle（四态生命周期）或 adr（ADR 模式）",
    )
    parser.add_argument(
        "--format",
        choices=("md", "json"),
        default="md",
        help="输出格式：md 或 json（默认：md）",
    )
    return parser


def _detect_requested_format(argv: list[str]) -> str:
    for idx, tok in enumerate(argv):
        if tok == "--format" and idx + 1 < len(argv) and argv[idx + 1] in {"md", "json"}:
            return argv[idx + 1]
        if tok.startswith("--format="):
            val = tok.split("=", 1)[1]
            if val in {"md", "json"}:
                return val
    return "md"


def main(argv: list[str] | None = None) -> int:
    raw_argv = list(sys.argv[1:] if argv is None else argv)
    requested_format = _detect_requested_format(raw_argv)
    parser = build_parser()
    report = GuardReport()

    try:
        args = parser.parse_args(raw_argv)
        requested_format = args.format
        report = GuardReport(
            mode=args.mode if args.mode in VALID_POLICY_MODES else "auto",
            root=str(args.root),
            repo=str(args.repo) if args.repo is not None else None,
            notes_dir=args.notes_dir,
            base=args.base,
            base_status="failed" if args.base is not None else "not_requested",
            seal_requested=args.seal,
        )
        execute_guard(
            root=args.root,
            repo=args.repo,
            repo_subdir_raw=args.repo_subdir,
            notes_dir_raw=args.notes_dir,
            base=args.base,
            seal=args.seal,
            cli_mode=args.mode,
            cli_classes=args.classes,
            cli_policy_path=args.policy,
            expect_unsealed=args.expect_unsealed,
            report=report,
        )
    except GuardError as exc:
        report.add_issue(exc.exit_code, exc.code, exc.message, path=exc.path)
    except (OSError, UnicodeError, ValueError, KeyError, TypeError) as exc:
        report.add_issue(EXIT_USAGE_OR_DATA, "UNEXPECTED_ERROR", str(exc))

    if requested_format == "json":
        sys.stdout.write(format_json(report))
    else:
        sys.stdout.write(format_markdown(report))
        for issue in report.issues:
            loc = f"{issue.path}: " if issue.path else ""
            sys.stderr.write(f"[{issue.code}] {loc}{issue.message}\n")

    return report.exit_code


if __name__ == "__main__":
    raise SystemExit(main())
