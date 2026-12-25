#!/usr/bin/env python3
"""Read-only L0 static checker for agent instructions and standalone skill packages.

Zero external dependencies (Python 3.11+ standard library only).
Never modifies files, never creates caches, never accesses the network, and
never spawns subprocesses.
"""

from __future__ import annotations

import argparse
from collections import deque
from dataclasses import asdict, dataclass, field
import difflib
import errno
import html
import json
import os
from pathlib import Path
import re
import sys
from typing import Any, Sequence
import unicodedata
from urllib.parse import unquote

# =============================================================================
# 1. Constants & Models
# =============================================================================

TOOL_NAME = "check_instructions"
TOOL_VERSION = "1.2.0"
SCHEMA_VERSION = 1

EXIT_PASS = 0
EXIT_VIOLATION = 1
EXIT_USAGE_OR_SYNTAX = 2
EXIT_SECURITY = 4

EXIT_CODE_DESCRIPTIONS: dict[int, str] = {
    EXIT_PASS: "通过：无 security、syntax 或 error 发现项（未开 --strict 时允许 warning/info）",
    EXIT_VIOLATION: "违规：存在元数据契约、openai.yaml 同步、预算、死链/断锚或跨技能 ../ 等违规（--strict 下含 warning）",
    EXIT_USAGE_OR_SYNTAX: "参数或语法错误：CLI 参数无效、路径不存在或为空扫描、无效 UTF-8、YAML 语法错或重复键",
    EXIT_SECURITY: "安全或软链越界：软链逃逸或成环、路径穿越越界、明文凭据或宿主机私密路径泄露（最高优先级，不可忽略）",
}

KNOWN_RULE_PREFIXES: tuple[str, ...] = (
    "ENC-",
    "FM-",
    "OAI-",
    "SIZE-",
    "STRUCT-",
    "MD-",
    "LINK-",
    "GRAPH-",
    "SRC-",
    "SEC-",
    "PKG-",
)

SEVERITY_ORDER: dict[str, int] = {
    "security": 0,
    "syntax": 1,
    "error": 2,
    "warning": 3,
    "info": 4,
}

NOISE_DIRS: frozenset[str] = frozenset(
    {
        ".git",
        "node_modules",
        ".venv",
        "venv",
        "__pycache__",
        ".pytest_cache",
        "dist",
        "build",
        ".tox",
    }
)

STANDALONE_DOC_NAMES: frozenset[str] = frozenset(
    {"AGENTS.md", "AGENTS.override.md", "CLAUDE.md"}
)

MARKDOWN_EXTS: frozenset[str] = frozenset({".md", ".markdown", ".mdx", ".mdc"})
TEXT_SCAN_EXTS: frozenset[str] = frozenset(
    {
        ".md",
        ".markdown",
        ".mdx",
        ".mdc",
        ".yaml",
        ".yml",
        ".json",
        ".toml",
        ".txt",
        ".sh",
        ".py",
    }
)

ORPHAN_EXEMPT_NAMES: frozenset[str] = frozenset(
    {"LICENSE", "NOTICE", "README.md", "CHANGELOG.md"}
)

KNOWN_SKILL_FM_KEYS: frozenset[str] = frozenset(
    {
        "name",
        "description",
        "license",
        "compatibility",
        "metadata",
        "allowed-tools",
        "disable-model-invocation",
        "user-invocable",
        "disallowed-tools",
        "argument-hint",
        "arguments",
        "model",
        "effort",
        "context",
        "agent",
        "background",
        "paths",
        "when_to_use",
        "shell",
        "hooks",
    }
)

STR_FM_KEYS: frozenset[str] = frozenset(
    {
        "license",
        "compatibility",
        "argument-hint",
        "model",
        "effort",
        "context",
        "agent",
        "when_to_use",
        "shell",
    }
)

BOOL_FM_KEYS: frozenset[str] = frozenset(
    {"disable-model-invocation", "user-invocable", "background"}
)

SKILL_NAME_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
HEX_COLOR_RE = re.compile(r"^#[0-9A-Fa-f]{6}$")
PROMPT_SLUG_RE = re.compile(r"(?<![A-Za-z0-9_-])\$([a-z0-9]+(?:-[a-z0-9]+)*)(?![A-Za-z0-9_-])")
YAML11_BOOLS: frozenset[str] = frozenset({"yes", "no", "on", "off"})

EXTERNAL_SCHEMES: tuple[str, ...] = (
    "http://",
    "https://",
    "mailto:",
    "tel:",
    "data:",
    "javascript:",
)

PLACEHOLDER_USERNAMES: frozenset[str] = frozenset(
    {
        "user",
        "username",
        "yourname",
        "your-user",
        "your_user",
        "example",
        "alice",
        "bob",
        "runner",
        "ubuntu",
        "vscode",
        "coder",
        "dev",
        "admin",
        "test",
        "demo",
        "placeholder",
    }
)

PLACEHOLDER_SECRET_WORDS: frozenset[str] = frozenset(
    {
        "example",
        "placeholder",
        "redacted",
        "changeme",
        "replace_me",
        "your_api_key",
        "your-api-key",
        "dummy",
        "sample",
        "fake",
        "test",
        "xxxx",
    }
)

_YAML_SIMPLE_ESCAPES: dict[str, str] = {
    '"': '"',
    "\\": "\\",
    "/": "/",
    "0": "\x00",
    "a": "\x07",
    "b": "\x08",
    "t": "\t",
    "\t": "\t",
    "n": "\n",
    "v": "\x0b",
    "f": "\x0c",
    "r": "\r",
    "e": "\x1b",
    " ": " ",
    "N": "\x85",
    "_": "\xa0",
    "L": "\u2028",
    "P": "\u2029",
}


@dataclass(frozen=True)
class Finding:
    rule_id: str
    severity: str
    category: str
    file: str
    line: int
    col: int
    message: str
    evidence: str = ""
    remediation: str = ""


@dataclass(frozen=True)
class TextMetrics:
    lines: int
    utf8_bytes: int
    non_ws_chars: int


@dataclass
class UnitReport:
    unit_type: str  # "skill" | "file"
    root: str
    entry: str
    name: str | None = None
    metrics: dict[str, Any] = field(default_factory=dict)
    graph: dict[str, Any] | None = None


@dataclass
class LintReport:
    schema_version: int
    tool: str
    tool_version: str
    mode: str
    target: str
    exit_code: int
    status: str
    summary: dict[str, Any]
    units: list[dict[str, Any]]
    findings: list[dict[str, Any]]


@dataclass(frozen=True)
class CheckConfig:
    target: Path
    mode: str = "auto"
    output_format: str = "md"
    strict: bool = False
    require_openai_yaml: bool = False
    max_lines: int | None = None
    max_bytes: int | None = None
    max_non_ws_chars: int | None = None
    include_tests: bool = False
    ignore_rules: frozenset[str] = frozenset()


@dataclass
class TargetUnit:
    unit_type: str  # "skill" | "file"
    root: Path
    entry: Path
    boundary: Path


@dataclass
class ParsedDoc:
    path: Path
    relpath: str
    raw: str
    masked: str
    fm_text: str | None
    fm_start_line: int
    body: str
    headings_anchors: set[str]
    links: list[dict[str, Any]]
    imports: list[dict[str, Any]]
    metrics: TextMetrics


# =============================================================================
# 2. Safe FS, Full-Path Boundary Validation & Discovery
# =============================================================================


def posix_rel(path: Path, base: Path) -> str:
    try:
        rel = path.relative_to(base)
        return rel.as_posix() or "."
    except ValueError:
        return path.name


def is_within(path: Path, boundary: Path) -> bool:
    try:
        path.relative_to(boundary)
        return True
    except ValueError:
        return False


def inspect_symlink(
    link_path: Path,
    boundary: Path,
    relpath: str,
    *,
    in_skill: bool,
) -> tuple[bool, Path | None, list[Finding]]:
    """Inspect a symlink without ever following it outside boundary."""
    findings: list[Finding] = []
    seen: set[str] = set()
    cur = link_path
    for _ in range(40):
        key = os.path.normpath(str(cur))
        if key in seen:
            findings.append(
                Finding(
                    rule_id="SEC-SYMLINK-LOOP",
                    severity="security",
                    category="security",
                    file=relpath,
                    line=1,
                    col=1,
                    message="检测到符号链接循环",
                    evidence=relpath,
                    remediation="移除循环符号链接，改用实文件或单向相对路径。",
                )
            )
            return False, None, findings
        seen.add(key)
        if not os.path.islink(cur):
            break
        try:
            raw_target = os.readlink(cur)
        except OSError as exc:
            rule = "SEC-SYMLINK-LOOP" if exc.errno == errno.ELOOP else "SEC-SYMLINK-ESCAPE"
            msg = "符号链接解析触发循环 (ELOOP)" if exc.errno == errno.ELOOP else f"符号链接不可读：{exc}"
            findings.append(
                Finding(
                    rule_id=rule,
                    severity="security",
                    category="security",
                    file=relpath,
                    line=1,
                    col=1,
                    message=msg,
                    evidence=relpath,
                    remediation="移除无效或循环符号链接，替换为边界内实文件。",
                )
            )
            return False, None, findings
        if os.path.isabs(raw_target):
            cur = Path(raw_target)
        else:
            cur = Path(os.path.normpath(str(cur.parent / raw_target)))
    else:
        findings.append(
            Finding(
                rule_id="SEC-SYMLINK-LOOP",
                severity="security",
                category="security",
                file=relpath,
                line=1,
                col=1,
                message="符号链接跳转层数过多，疑似循环",
                evidence=relpath,
                remediation="移除循环符号链接。",
            )
        )
        return False, None, findings

    try:
        resolved_boundary = boundary.resolve(strict=True)
        resolved_target = cur.resolve(strict=False)
    except (OSError, RuntimeError):
        findings.append(
            Finding(
                rule_id="SEC-SYMLINK-LOOP",
                severity="security",
                category="security",
                file=relpath,
                line=1,
                col=1,
                message="符号链接无法解析（可能存在循环）",
                evidence=relpath,
                remediation="移除循环符号链接。",
            )
        )
        return False, None, findings

    if not is_within(resolved_target, resolved_boundary):
        findings.append(
            Finding(
                rule_id="SEC-SYMLINK-ESCAPE",
                severity="security",
                category="security",
                file=relpath,
                line=1,
                col=1,
                message="符号链接指向允许边界之外",
                evidence=relpath,
                remediation="禁止在包或扫描根内使用指向边界之外的符号链接，改用自包含实文件。",
            )
        )
        return False, None, findings

    if in_skill:
        findings.append(
            Finding(
                rule_id="SEC-SYMLINK-IN-SKILL",
                severity="warning",
                category="security",
                file=relpath,
                line=1,
                col=1,
                message="独立技能包内存在符号链接（跨平台打包易失效）",
                evidence=relpath,
                remediation="优先使用实文件替代技能包内符号链接。",
            )
        )
    else:
        findings.append(
            Finding(
                rule_id="SEC-SYMLINK-INTERNAL",
                severity="info",
                category="security",
                file=relpath,
                line=1,
                col=1,
                message="仓库内存在指向边界内部的符号链接",
                evidence=relpath,
                remediation="跨平台团队仓建议使用薄 @import 或同步脚本替代软链。",
            )
        )
    return True, resolved_target, findings


def validate_path_within_boundary(
    path: Path,
    boundary: Path,
    report_base: Path,
    *,
    in_skill: bool,
) -> tuple[bool, Path | None, list[Finding]]:
    """Validate EVERY path segment from boundary to path before any read/open/stat.

    Prevents directory symlink escape (e.g., demo/agents -> ../external) and
    lexical traversal escape from ever reaching external files.
    """
    findings: list[Finding] = []
    boundary_res = boundary.resolve(strict=True)
    report_base_res = report_base.resolve(strict=True)

    # Normalize lexical '..' without resolving symlinks yet
    norm_path = Path(os.path.normpath(str(path)))
    if not is_within(norm_path, boundary_res):
        rel = posix_rel(norm_path, report_base_res)
        findings.append(
            Finding(
                rule_id="SEC-PATH-ESCAPE",
                severity="security",
                category="security",
                file=rel,
                line=1,
                col=1,
                message="路径越出允许边界",
                evidence=rel,
                remediation="仅引用允许边界内部的文件。",
            )
        )
        return False, None, findings

    # Walk each segment from boundary_res down to norm_path checking symlinks at every hop
    rel_parts = norm_path.relative_to(boundary_res).parts
    cur = boundary_res
    for part in rel_parts:
        cur = cur / part
        if os.path.islink(cur):
            cur_rel = posix_rel(cur, report_base_res)
            safe, resolved_hop, sym_f = inspect_symlink(
                cur, boundary_res, cur_rel, in_skill=in_skill
            )
            findings.extend(sym_f)
            if not safe or resolved_hop is None:
                return False, None, findings
            cur = resolved_hop

    try:
        final_resolved = cur.resolve(strict=False)
    except (OSError, RuntimeError):
        rel = posix_rel(norm_path, report_base_res)
        findings.append(
            Finding(
                rule_id="SEC-SYMLINK-LOOP",
                severity="security",
                category="security",
                file=rel,
                line=1,
                col=1,
                message="路径解析触发符号链接循环",
                evidence=rel,
                remediation="移除循环符号链接。",
            )
        )
        return False, None, findings

    if not is_within(final_resolved, boundary_res):
        rel = posix_rel(norm_path, report_base_res)
        findings.append(
            Finding(
                rule_id="SEC-SYMLINK-ESCAPE",
                severity="security",
                category="security",
                file=rel,
                line=1,
                col=1,
                message="路径经符号链接解析后越出允许边界",
                evidence=rel,
                remediation="改用边界内部实文件。",
            )
        )
        return False, None, findings

    return True, final_resolved, findings


def read_utf8_file(path: Path, relpath: str) -> tuple[str | None, int, list[Finding]]:
    """Read a validated file strictly read-only, checking UTF-8, BOM, and CRLF."""
    findings: list[Finding] = []
    try:
        raw_bytes = path.read_bytes()
    except OSError as exc:
        findings.append(
            Finding(
                rule_id="ENC-UNREADABLE",
                severity="syntax",
                category="encoding",
                file=relpath,
                line=1,
                col=1,
                message=f"文件不可读取：{exc}",
                remediation="检查文件权限与路径完整性。",
            )
        )
        return None, 0, findings

    byte_len = len(raw_bytes)
    try:
        text = raw_bytes.decode("utf-8")
    except UnicodeDecodeError as exc:
        findings.append(
            Finding(
                rule_id="ENC-INVALID-UTF8",
                severity="syntax",
                category="encoding",
                file=relpath,
                line=1,
                col=1,
                message=f"文件不是合法 UTF-8 编码：{exc}",
                remediation="将文件转换为无 BOM 的 UTF-8 编码。",
            )
        )
        return None, byte_len, findings

    if text.startswith("\ufeff"):
        findings.append(
            Finding(
                rule_id="ENC-UTF8-BOM",
                severity="warning",
                category="encoding",
                file=relpath,
                line=1,
                col=1,
                message="文件包含 UTF-8 BOM，可能导致 frontmatter 分隔符识别失败",
                remediation="移除文件开头的 UTF-8 BOM。",
            )
        )
        text = text.lstrip("\ufeff")

    if "\r\n" in text:
        findings.append(
            Finding(
                rule_id="ENC-CRLF",
                severity="info",
                category="encoding",
                file=relpath,
                line=1,
                col=1,
                message="文件使用 CRLF 换行符",
                remediation="建议统一使用 LF 换行符。",
            )
        )

    return text, byte_len, findings


def discover_targets(
    target: Path,
    mode: str,
) -> tuple[str, Path, list[TargetUnit], list[Finding]]:
    """Resolve effective mode, scan_root, units, and discovery findings safely."""
    findings: list[Finding] = []

    # Anchor boundary BEFORE resolving a symlinked target entry (prevents symlink entry bypass)
    parent_res = target.parent.resolve(strict=True)
    anchored = parent_res / target.name
    if os.path.islink(anchored):
        safe, resolved_target, sym_f = inspect_symlink(
            anchored, parent_res, target.name, in_skill=(mode == "skill")
        )
        findings.extend(sym_f)
        if not safe or resolved_target is None:
            return mode, parent_res, [], findings
        resolved = resolved_target
    else:
        resolved = anchored.resolve(strict=True)

    if resolved.is_file():
        effective_mode = "file" if mode == "auto" else mode
        if effective_mode in ("skill", "repo"):
            raise ValueError(f"--mode {effective_mode} 需要目录路径，但收到文件：{target.name}")
        unit = TargetUnit(
            unit_type="file",
            root=parent_res,
            entry=resolved,
            boundary=parent_res,
        )
        return "file", parent_res, [unit], findings

    if not resolved.is_dir():
        raise ValueError(f"目标路径既不是文件也不是目录：{target.name}")

    if mode == "file":
        raise ValueError("--mode file 需要文件路径，但收到目录")

    has_skill_entry = (resolved / "SKILL.md").exists() or os.path.islink(
        resolved / "SKILL.md"
    )
    if mode == "skill" or (mode == "auto" and has_skill_entry):
        unit = TargetUnit(
            unit_type="skill",
            root=resolved,
            entry=resolved / "SKILL.md",
            boundary=resolved,
        )
        return "skill", resolved, [unit], findings

    # repo mode
    skill_roots: list[Path] = []
    standalone_files: list[Path] = []

    for dirpath, dirnames, filenames in os.walk(resolved, followlinks=False):
        cur_dir = Path(dirpath)
        kept_dirs: list[str] = []
        for dname in sorted(dirnames):
            if dname in NOISE_DIRS:
                continue
            dpath = cur_dir / dname
            if os.path.islink(dpath):
                _, _, sym_f = inspect_symlink(
                    dpath, resolved, posix_rel(dpath, resolved), in_skill=False
                )
                findings.extend(sym_f)
                continue
            kept_dirs.append(dname)
        dirnames[:] = kept_dirs

        if "SKILL.md" in filenames or "SKILL.md" in dirnames:
            skill_roots.append(cur_dir)
            dirnames[:] = []
            continue

        for fname in sorted(filenames):
            if fname in STANDALONE_DOC_NAMES:
                standalone_files.append(cur_dir / fname)

    units: list[TargetUnit] = [
        TargetUnit(
            unit_type="skill",
            root=sroot,
            entry=sroot / "SKILL.md",
            boundary=resolved,
        )
        for sroot in skill_roots
    ] + [
        TargetUnit(
            unit_type="file",
            root=fpath.parent,
            entry=fpath,
            boundary=resolved,
        )
        for fpath in standalone_files
    ]
    return "repo", resolved, units, findings


# =============================================================================
# 3. YAML 1.2 Safe Subset Parser
# =============================================================================


class _YamlError(Exception):
    def __init__(self, rule_id: str, line: int, col: int, message: str) -> None:
        super().__init__(message)
        self.rule_id = rule_id
        self.line = line
        self.col = col
        self.message = message


def _strip_inline_comment(value: str) -> str:
    in_single = False
    in_double = False
    escaped = False
    for idx, ch in enumerate(value):
        if in_double:
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == '"':
                in_double = False
        elif in_single:
            if ch == "'":
                in_single = False
        else:
            if ch == '"':
                in_double = True
            elif ch == "'":
                in_single = True
            elif ch == "#" and (idx == 0 or value[idx - 1].isspace()):
                return value[:idx].rstrip()
    return value.rstrip()


def _split_key_value(content: str) -> tuple[str, str] | None:
    in_single = False
    in_double = False
    escaped = False
    for idx, ch in enumerate(content):
        if in_double:
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == '"':
                in_double = False
        elif in_single:
            if ch == "'":
                in_single = False
        else:
            if ch == '"':
                in_double = True
            elif ch == "'":
                in_single = True
            elif ch == ":":
                nxt = content[idx + 1] if idx + 1 < len(content) else ""
                if nxt == "" or nxt.isspace():
                    return content[:idx].strip(), content[idx + 1 :].strip()
    return None


def _unescape_double_quoted(raw: str, line: int, col: int, prefix: str) -> str:
    out: list[str] = []
    i = 0
    n = len(raw)
    while i < n:
        ch = raw[i]
        if ch != "\\":
            out.append(ch)
            i += 1
            continue
        if i + 1 >= n:
            raise _YamlError(f"{prefix}-SYNTAX", line, col, "双引号字符串末尾存在孤立反斜杠")
        esc = raw[i + 1]
        if esc in _YAML_SIMPLE_ESCAPES:
            out.append(_YAML_SIMPLE_ESCAPES[esc])
            i += 2
        elif esc in ("x", "u", "U"):
            width = {"x": 2, "u": 4, "U": 8}[esc]
            hex_part = raw[i + 2 : i + 2 + width]
            if len(hex_part) != width or not re.fullmatch(r"[0-9A-Fa-f]+", hex_part):
                raise _YamlError(
                    f"{prefix}-SYNTAX", line, col, f"非法转义序列 \\{esc}{hex_part}"
                )
            codepoint = int(hex_part, 16)
            if codepoint > 0x10FFFF:
                raise _YamlError(
                    f"{prefix}-SYNTAX", line, col, f"超出 Unicode 范围的转义 \\{esc}{hex_part}"
                )
            out.append(chr(codepoint))
            i += 2 + width
        else:
            raise _YamlError(
                f"{prefix}-SYNTAX",
                line,
                col,
                f"双引号字符串包含非法 YAML 转义序列 '\\{esc}'",
            )
    return "".join(out)


def _split_flow_items(inner: str, line: int, col: int, prefix: str) -> list[str]:
    items: list[str] = []
    buf: list[str] = []
    depth = 0
    in_single = False
    in_double = False
    escaped = False
    for ch in inner:
        if in_double:
            buf.append(ch)
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == '"':
                in_double = False
        elif in_single:
            buf.append(ch)
            if ch == "'":
                in_single = False
        else:
            if ch == '"':
                in_double = True
                buf.append(ch)
            elif ch == "'":
                in_single = True
                buf.append(ch)
            elif ch in "[{":
                depth += 1
                buf.append(ch)
            elif ch in "]}":
                depth -= 1
                if depth < 0:
                    raise _YamlError(f"{prefix}-SYNTAX", line, col, "流式集合括号不匹配")
                buf.append(ch)
            elif ch == "," and depth == 0:
                items.append("".join(buf).strip())
                buf = []
            else:
                buf.append(ch)
    if in_single or in_double or depth != 0:
        raise _YamlError(f"{prefix}-SYNTAX", line, col, "流式集合或引号未闭合")
    tail = "".join(buf).strip()
    if tail:
        items.append(tail)
    return items


def _parse_scalar(
    raw: str,
    line: int,
    col: int,
    file: str,
    prefix: str,
    category: str,
    warnings: list[Finding],
) -> Any:
    val = _strip_inline_comment(raw).strip()
    if val == "":
        return None

    if val.startswith(("&", "*")) or val.startswith("!!"):
        raise _YamlError(
            f"{prefix}-SYNTAX-UNSUPPORTED",
            line,
            col,
            f"不支持的 YAML 特性（锚点/别名/显式标签）：{val[:24]}",
        )

    if val.startswith('"'):
        if len(val) < 2 or not val.endswith('"'):
            raise _YamlError(f"{prefix}-SYNTAX", line, col, "双引号字符串未闭合")
        return _unescape_double_quoted(val[1:-1], line, col, prefix)

    if val.startswith("'"):
        if len(val) < 2 or not val.endswith("'"):
            raise _YamlError(f"{prefix}-SYNTAX", line, col, "单引号字符串未闭合")
        return val[1:-1].replace("''", "'")

    if val.startswith("["):
        if not val.endswith("]"):
            raise _YamlError(f"{prefix}-SYNTAX", line, col, "流式序列未闭合")
        inner = val[1:-1].strip()
        if not inner:
            return []
        return [
            _parse_scalar(p, line, col, file, prefix, category, warnings)
            for p in _split_flow_items(inner, line, col, prefix)
        ]

    if val.startswith("{"):
        if not val.endswith("}"):
            raise _YamlError(f"{prefix}-SYNTAX", line, col, "流式映射未闭合")
        inner = val[1:-1].strip()
        if not inner:
            return {}
        result: dict[str, Any] = {}
        for part in _split_flow_items(inner, line, col, prefix):
            kv = _split_key_value(part)
            if kv is None:
                raise _YamlError(f"{prefix}-SYNTAX", line, col, f"流式映射项格式错误：{part}")
            k_raw, v_raw = kv
            k = str(_parse_scalar(k_raw, line, col, file, prefix, category, warnings))
            if k in result:
                raise _YamlError(f"{prefix}-DUP-KEY", line, col, f"流式映射存在重复键：{k}")
            result[k] = _parse_scalar(v_raw, line, col, file, prefix, category, warnings)
        return result

    if ": " in val:
        raise _YamlError(
            f"{prefix}-SYNTAX",
            line,
            col,
            "未加引号的标量中包含 ': '，请用引号包裹或改用块标量",
        )

    low = val.lower()
    if low == "true":
        return True
    if low == "false":
        return False
    if low in ("null", "~"):
        return None
    if low in YAML11_BOOLS:
        warnings.append(
            Finding(
                rule_id="FM-YAML11-BOOL",
                severity="warning",
                category=category,
                file=file,
                line=line,
                col=col,
                message=f"未加引号的 YAML 1.1 布尔词 '{val}' 已按字符串保留，建议加引号或改用 true/false",
                evidence=val,
                remediation="显式使用 true/false 表示布尔值，或用引号包裹字符串。",
            )
        )
        return val

    if re.fullmatch(r"[+-]?\d+", val):
        try:
            return int(val)
        except ValueError:
            pass
    if re.fullmatch(r"[+-]?(?:\d+\.\d*|\.\d+)(?:[eE][+-]?\d+)?", val):
        try:
            return float(val)
        except ValueError:
            pass
    return val


def _parse_block_scalar(
    lines: list[str],
    start_idx: int,
    parent_indent: int,
    header: str,
    line_offset: int,
    prefix: str,
) -> tuple[str, int]:
    m = re.fullmatch(r"([|>])([+-])?(\d)?", header)
    if not m:
        raise _YamlError(f"{prefix}-SYNTAX", line_offset + start_idx, 1, f"无效块标量指示符：{header}")
    style, chomp, explicit_indent = m.group(1), m.group(2) or "", m.group(3)
    block_indent: int | None = parent_indent + int(explicit_indent) if explicit_indent else None

    collected: list[tuple[bool, str]] = []
    i = start_idx + 1
    while i < len(lines):
        raw_line = lines[i]
        if raw_line.strip() == "":
            collected.append((True, ""))
            i += 1
            continue
        lead = len(raw_line) - len(raw_line.lstrip(" "))
        if "\t" in raw_line[:lead]:
            raise _YamlError(f"{prefix}-SYNTAX-TAB", line_offset + i, 1, "YAML 块标量缩进禁止使用 Tab")
        if block_indent is None:
            if lead <= parent_indent:
                break
            block_indent = lead
        elif lead < block_indent:
            break
        collected.append((False, raw_line[block_indent:]))
        i += 1

    trailing_blanks = 0
    while collected and collected[-1][0]:
        collected.pop()
        trailing_blanks += 1

    if not collected:
        return "", i

    if style == "|":
        text = "\n".join(item[1] for item in collected)
    else:
        out_parts: list[str] = []
        prev_more = False
        prev_blank = False
        for idx, (is_blank, content) in enumerate(collected):
            if is_blank:
                out_parts.append("\n")
                prev_blank = True
                continue
            more = content.startswith(" ")
            if idx > 0 and not prev_blank:
                out_parts.append("\n" if (more or prev_more) else " ")
            out_parts.append(content)
            prev_blank = False
            prev_more = more
        text = "".join(out_parts)

    if chomp == "-":
        return text, i
    if chomp == "+":
        return text + "\n" * (trailing_blanks + 1), i
    return text + "\n", i


def parse_yaml_subset(
    text: str,
    *,
    file: str,
    line_offset: int = 1,
    prefix: str = "FM",
    category: str = "frontmatter",
) -> tuple[Any, dict[str, tuple[int, int]], list[Finding]]:
    """Parse a safe subset of YAML 1.2 with line numbers and duplicate-key checks."""
    findings: list[Finding] = []
    key_locs: dict[str, tuple[int, int]] = {}
    raw_lines = text.splitlines()

    for idx, line in enumerate(raw_lines):
        if not line.strip() or line.lstrip(" ").startswith("#"):
            continue
        leading_ws = len(line) - len(line.lstrip(" \t"))
        if "\t" in line[:leading_ws]:
            findings.append(
                Finding(
                    rule_id=f"{prefix}-SYNTAX-TAB" if prefix == "FM" else f"{prefix}-SYNTAX",
                    severity="syntax",
                    category=category,
                    file=file,
                    line=line_offset + idx,
                    col=1,
                    message="YAML 缩进禁止使用 Tab 字符",
                    remediation="将缩进统一替换为空格。",
                )
            )
            return None, key_locs, findings

    def next_sig(idx: int) -> int:
        while idx < len(raw_lines):
            s = raw_lines[idx].strip()
            if s and not s.startswith("#"):
                return idx
            idx += 1
        return idx

    def indent_of(idx: int) -> int:
        line = raw_lines[idx]
        return len(line) - len(line.lstrip(" "))

    def parse_node(idx: int, min_indent: int, path_prefix: str) -> tuple[Any, int]:
        idx = next_sig(idx)
        if idx >= len(raw_lines):
            return None, idx
        cur_indent = indent_of(idx)
        if cur_indent < min_indent:
            return None, idx
        stripped = raw_lines[idx].strip()
        if stripped == "-" or stripped.startswith("- "):
            return parse_seq(idx, cur_indent, path_prefix)
        if _split_key_value(stripped) is not None:
            return parse_map(idx, cur_indent, path_prefix)
        val = _parse_scalar(stripped, line_offset + idx, cur_indent + 1, file, prefix, category, findings)
        return val, idx + 1

    def parse_seq(idx: int, seq_indent: int, path_prefix: str) -> tuple[list[Any], int]:
        items: list[Any] = []
        while True:
            idx = next_sig(idx)
            if idx >= len(raw_lines):
                break
            cur_indent = indent_of(idx)
            if cur_indent < seq_indent:
                break
            if cur_indent > seq_indent:
                raise _YamlError(f"{prefix}-SYNTAX", line_offset + idx, cur_indent + 1, "YAML 序列缩进不一致")
            stripped = raw_lines[idx].strip()
            if not (stripped == "-" or stripped.startswith("- ")):
                break
            item_prefix = f"{path_prefix}[{len(items)}]" if path_prefix else f"[{len(items)}]"
            rest = stripped[1:].strip()
            if rest == "":
                nxt = next_sig(idx + 1)
                if nxt < len(raw_lines) and indent_of(nxt) > seq_indent:
                    val, idx = parse_node(nxt, seq_indent + 1, item_prefix)
                    items.append(val)
                else:
                    items.append(None)
                    idx += 1
            elif rest[0] in ("|", ">") and re.fullmatch(r"[|>][+-]?\d?", _strip_inline_comment(rest)):
                val, idx = _parse_block_scalar(raw_lines, idx, seq_indent, _strip_inline_comment(rest), line_offset, prefix)
                items.append(val)
            else:
                kv = _split_key_value(rest)
                if kv is not None and not rest.startswith(("{", "[", '"', "'")):
                    k_raw, v_raw = kv
                    k = str(_parse_scalar(k_raw, line_offset + idx, seq_indent + 3, file, prefix, category, findings))
                    if k == "<<":
                        raise _YamlError(f"{prefix}-SYNTAX-UNSUPPORTED", line_offset + idx, seq_indent + 3, "不支持 YAML 合并键 '<<'")
                    sub_map: dict[str, Any] = {}
                    full_k = f"{item_prefix}.{k}"
                    key_locs[full_k] = (line_offset + idx, seq_indent + 3)
                    v_clean = _strip_inline_comment(v_raw)
                    if v_clean == "":
                        nxt = next_sig(idx + 1)
                        if nxt < len(raw_lines) and indent_of(nxt) > seq_indent + 2:
                            sub_map[k], idx = parse_node(nxt, seq_indent + 3, full_k)
                        else:
                            sub_map[k] = None
                            idx += 1
                    elif v_clean[0] in ("|", ">") and re.fullmatch(r"[|>][+-]?\d?", v_clean):
                        sub_map[k], idx = _parse_block_scalar(raw_lines, idx, seq_indent + 2, v_clean, line_offset, prefix)
                    else:
                        sub_map[k] = _parse_scalar(v_raw, line_offset + idx, seq_indent + 3, file, prefix, category, findings)
                        idx += 1
                    nxt = next_sig(idx)
                    if nxt < len(raw_lines) and indent_of(nxt) > seq_indent:
                        extra_map, idx = parse_map(nxt, indent_of(nxt), item_prefix)
                        for ek, ev in extra_map.items():
                            if ek in sub_map:
                                raise _YamlError(
                                    f"{prefix}-DUP-KEY",
                                    key_locs.get(f"{item_prefix}.{ek}", (line_offset + nxt, 1))[0],
                                    1,
                                    f"映射中存在重复键：{ek}",
                                )
                            sub_map[ek] = ev
                    items.append(sub_map)
                else:
                    items.append(_parse_scalar(rest, line_offset + idx, seq_indent + 3, file, prefix, category, findings))
                    idx += 1
        return items, idx

    def parse_map(idx: int, map_indent: int, path_prefix: str) -> tuple[dict[str, Any], int]:
        mapping: dict[str, Any] = {}
        seen_lines: dict[str, int] = {}
        while True:
            idx = next_sig(idx)
            if idx >= len(raw_lines):
                break
            cur_indent = indent_of(idx)
            if cur_indent < map_indent:
                break
            if cur_indent > map_indent:
                raise _YamlError(f"{prefix}-SYNTAX", line_offset + idx, cur_indent + 1, "YAML 映射缩进异常")
            stripped = raw_lines[idx].strip()
            kv = _split_key_value(stripped)
            if kv is None:
                raise _YamlError(f"{prefix}-SYNTAX", line_offset + idx, cur_indent + 1, f"预期键值对，实际为：{stripped[:40]}")
            k_raw, v_raw = kv
            if k_raw == "<<":
                raise _YamlError(f"{prefix}-SYNTAX-UNSUPPORTED", line_offset + idx, cur_indent + 1, "不支持 YAML 合并键 '<<'")
            k = str(_parse_scalar(k_raw, line_offset + idx, cur_indent + 1, file, prefix, category, findings))
            if k in mapping:
                raise _YamlError(f"{prefix}-DUP-KEY", line_offset + idx, cur_indent + 1, f"重复键 '{k}'（首次出现于第 {seen_lines[k]} 行）")
            seen_lines[k] = line_offset + idx
            full_k = f"{path_prefix}.{k}" if path_prefix else k
            key_locs[full_k] = (line_offset + idx, cur_indent + 1)

            v_clean = _strip_inline_comment(v_raw)
            if v_clean == "":
                nxt = next_sig(idx + 1)
                if nxt < len(raw_lines) and indent_of(nxt) > map_indent:
                    mapping[k], idx = parse_node(nxt, map_indent + 1, full_k)
                elif (
                    nxt < len(raw_lines)
                    and indent_of(nxt) == map_indent
                    and (raw_lines[nxt].strip() == "-" or raw_lines[nxt].strip().startswith("- "))
                ):
                    mapping[k], idx = parse_seq(nxt, map_indent, full_k)
                else:
                    mapping[k] = None
                    idx += 1
            elif v_clean[0] in ("|", ">") and re.fullmatch(r"[|>][+-]?\d?", v_clean):
                mapping[k], idx = _parse_block_scalar(raw_lines, idx, map_indent, v_clean, line_offset, prefix)
            else:
                mapping[k] = _parse_scalar(v_raw, line_offset + idx, cur_indent + len(k_raw) + 2, file, prefix, category, findings)
                idx += 1
        return mapping, idx

    try:
        start = next_sig(0)
        if start >= len(raw_lines):
            return None, key_locs, findings
        data, end_idx = parse_node(start, indent_of(start), "")
        rem = next_sig(end_idx)
        if rem < len(raw_lines):
            raise _YamlError(f"{prefix}-SYNTAX", line_offset + rem, indent_of(rem) + 1, f"YAML 解析未覆盖全部内容：{raw_lines[rem].strip()[:40]}")
        return data, key_locs, findings
    except _YamlError as err:
        rule_id = "OAI-SYNTAX" if (prefix == "OAI" and err.rule_id.startswith("OAI-SYNTAX")) else err.rule_id
        findings.append(
            Finding(
                rule_id=rule_id,
                severity="syntax",
                category=category,
                file=file,
                line=err.line,
                col=err.col,
                message=err.message,
                remediation="修正 YAML 语法并确保无重复键、非法转义或不支持的锚点/标签。",
            )
        )
        return None, key_locs, findings


def extract_frontmatter(
    text: str, relpath: str
) -> tuple[str | None, int, str, int, list[Finding]]:
    findings: list[Finding] = []
    lines = text.splitlines(keepends=True)
    if not lines or lines[0].lstrip("\ufeff").rstrip("\r\n") != "---":
        return None, 1, text, 0, findings

    pos = len(lines[0])
    fm_lines: list[str] = []
    for idx in range(1, len(lines)):
        stripped = lines[idx].rstrip("\r\n")
        pos += len(lines[idx])
        if stripped in ("---", "..."):
            return "".join(fm_lines), 2, text[pos:], pos, findings
        fm_lines.append(lines[idx])

    findings.append(
        Finding(
            rule_id="FM-UNCLOSED",
            severity="syntax",
            category="frontmatter",
            file=relpath,
            line=1,
            col=1,
            message="YAML frontmatter 以 '---' 开头但缺少闭合分隔线",
            remediation="在 frontmatter 末尾添加独立的 '---' 闭合行。",
        )
    )
    return None, 2, "", len(text), findings


# =============================================================================
# 4. Frontmatter & OpenAI YAML Checker
# =============================================================================


def check_skill_frontmatter(
    fm_data: Any,
    key_locs: dict[str, tuple[int, int]],
    relpath: str,
    expected_dir_name: str | None,
) -> tuple[dict[str, Any] | None, list[Finding]]:
    findings: list[Finding] = []
    if not isinstance(fm_data, dict):
        findings.append(
            Finding(
                rule_id="FM-ROOT-NOT-MAP",
                severity="syntax",
                category="frontmatter",
                file=relpath,
                line=2,
                col=1,
                message="SKILL.md frontmatter 顶层必须是键值对映射",
                remediation="使用标准 key: value 映射格式。",
            )
        )
        return None, findings

    name_val = fm_data.get("name")
    name_line, name_col = key_locs.get("name", (2, 1))
    if not isinstance(name_val, str) or not name_val.strip():
        findings.append(
            Finding(
                rule_id="FM-NAME-MISSING",
                severity="error",
                category="frontmatter",
                file=relpath,
                line=name_line,
                col=name_col,
                message="SKILL.md 缺少必填字段 name 或其值非非空字符串",
                remediation="添加小写连字符格式的 name（如 name: my-skill）。",
            )
        )
    else:
        clean_name = name_val.strip()
        if not (1 <= len(clean_name) <= 64) or not SKILL_NAME_RE.fullmatch(clean_name):
            findings.append(
                Finding(
                    rule_id="FM-NAME-FORMAT",
                    severity="error",
                    category="frontmatter",
                    file=relpath,
                    line=name_line,
                    col=name_col,
                    message=f"name '{clean_name}' 不符合 1–64 字符小写连字符规范",
                    evidence=clean_name,
                    remediation="仅使用小写 ASCII 字母、数字和单个内部连字符。",
                )
            )
        elif expected_dir_name is not None and clean_name != expected_dir_name:
            findings.append(
                Finding(
                    rule_id="FM-NAME-MISMATCH",
                    severity="error",
                    category="frontmatter",
                    file=relpath,
                    line=name_line,
                    col=name_col,
                    message=f"frontmatter name ('{clean_name}') 与技能目录名 ('{expected_dir_name}') 不一致",
                    evidence=f"name: {clean_name}",
                    remediation="保持 SKILL.md 的 name 与父目录名逐字符一致。",
                )
            )

    desc_val = fm_data.get("description")
    desc_line, desc_col = key_locs.get("description", (2, 1))
    if not isinstance(desc_val, str) or not desc_val.strip():
        findings.append(
            Finding(
                rule_id="FM-DESC-MISSING",
                severity="error",
                category="frontmatter",
                file=relpath,
                line=desc_line,
                col=desc_col,
                message="SKILL.md 缺少必填字段 description 或其值非非空字符串",
                remediation="补充清晰描述能力、触发场景与最小边界的 description。",
            )
        )
    else:
        desc_len = len(desc_val.strip())
        if desc_len > 1024:
            findings.append(
                Finding(
                    rule_id="FM-DESC-TOO-LONG",
                    severity="error",
                    category="frontmatter",
                    file=relpath,
                    line=desc_line,
                    col=desc_col,
                    message=f"description 长度为 {desc_len} 字符，超过 1024 字符硬上限",
                    remediation="精简 description 至 1024 字符以内（推荐 ≤450 字符）。",
                )
            )
        elif desc_len < 20:
            findings.append(
                Finding(
                    rule_id="FM-DESC-BRIEF",
                    severity="warning",
                    category="frontmatter",
                    file=relpath,
                    line=desc_line,
                    col=desc_col,
                    message=f"description 仅 {desc_len} 字符，可能缺少足够触发线索",
                    remediation="补充核心动作、操作对象与近邻跳过条件。",
                )
            )
        elif desc_len > 600:
            findings.append(
                Finding(
                    rule_id="FM-DESC-VERBOSE",
                    severity="info",
                    category="frontmatter",
                    file=relpath,
                    line=desc_line,
                    col=desc_col,
                    message=f"description 为 {desc_len} 字符，常驻索引开销偏高（建议 ≤600 字符）",
                    remediation="将非触发细节下沉至正文或 references/。",
                )
            )

    for key, val in fm_data.items():
        kline, kcol = key_locs.get(key, (2, 1))
        if key in ("name", "description"):
            continue
        if key not in KNOWN_SKILL_FM_KEYS:
            close = difflib.get_close_matches(key, sorted(KNOWN_SKILL_FM_KEYS), n=1)
            hint = f"（是否想写 '{close[0]}'？）" if close else ""
            findings.append(
                Finding(
                    rule_id="FM-UNKNOWN-KEY",
                    severity="warning",
                    category="frontmatter",
                    file=relpath,
                    line=kline,
                    col=kcol,
                    message=f"未识别的 frontmatter 字段 '{key}'{hint}",
                    evidence=key,
                    remediation="核对字段拼写；跨宿主技能建议收敛在开放标准 6 字段内。",
                )
            )
            continue
        if key in STR_FM_KEYS:
            if not isinstance(val, str):
                findings.append(
                    Finding(
                        rule_id="FM-FIELD-TYPE",
                        severity="error",
                        category="frontmatter",
                        file=relpath,
                        line=kline,
                        col=kcol,
                        message=f"字段 '{key}' 必须为字符串，当前为 {type(val).__name__}",
                        remediation=f"将 {key} 改为字符串值。",
                    )
                )
            elif key == "compatibility" and len(val.strip()) > 500:
                findings.append(
                    Finding(
                        rule_id="FM-COMPAT-TOO-LONG",
                        severity="error",
                        category="frontmatter",
                        file=relpath,
                        line=kline,
                        col=kcol,
                        message=f"compatibility 长度为 {len(val.strip())} 字符，超过 500 字符上限",
                        remediation="精简 compatibility 说明至 500 字符以内。",
                    )
                )
        elif key in BOOL_FM_KEYS:
            if not isinstance(val, bool):
                findings.append(
                    Finding(
                        rule_id="FM-FIELD-TYPE",
                        severity="error",
                        category="frontmatter",
                        file=relpath,
                        line=kline,
                        col=kcol,
                        message=f"字段 '{key}' 必须为布尔值 true/false，不能是 {type(val).__name__}",
                        evidence=f"{key}: {val!r}",
                        remediation="移除引号，使用原生 YAML 布尔值 true 或 false。",
                    )
                )
        elif key == "metadata" and not isinstance(val, dict):
            findings.append(
                Finding(
                    rule_id="FM-FIELD-TYPE",
                    severity="error",
                    category="frontmatter",
                    file=relpath,
                    line=kline,
                    col=kcol,
                    message="字段 'metadata' 必须为键值映射",
                    remediation="将 metadata 改为 YAML 映射结构。",
                )
            )
        elif key in ("allowed-tools", "disallowed-tools"):
            valid_list = isinstance(val, list) and all(isinstance(x, str) for x in val)
            if not (isinstance(val, str) or valid_list):
                findings.append(
                    Finding(
                        rule_id="FM-FIELD-TYPE",
                        severity="error",
                        category="frontmatter",
                        file=relpath,
                        line=kline,
                        col=kcol,
                        message=f"字段 '{key}' 必须为字符串或字符串列表",
                        remediation="改为逗号/空格分隔字符串或字符串列表。",
                    )
                )

    return fm_data, findings


def check_openai_yaml(
    skill_root: Path,
    scan_root: Path,
    skill_fm: dict[str, Any] | None,
    config: CheckConfig,
) -> list[Finding]:
    findings: list[Finding] = []
    skill_root_res = skill_root.resolve(strict=True)
    scan_root_res = scan_root.resolve(strict=True)
    oai_path = skill_root_res / "agents" / "openai.yaml"
    rel_oai = posix_rel(oai_path, scan_root_res)
    rel_skill = posix_rel(skill_root_res / "SKILL.md", scan_root_res)
    disable_model = bool(
        isinstance(skill_fm, dict) and skill_fm.get("disable-model-invocation") is True
    )

    # Validate EVERY segment (including agents/ directory!) before any stat/read
    safe, resolved_oai, path_f = validate_path_within_boundary(
        oai_path, skill_root_res, scan_root_res, in_skill=True
    )
    findings.extend(path_f)
    if not safe or resolved_oai is None:
        return findings

    if not resolved_oai.exists():
        if disable_model:
            findings.append(
                Finding(
                    rule_id="OAI-MISSING-SYNC",
                    severity="error",
                    category="openai_sync",
                    file=rel_skill,
                    line=1,
                    col=1,
                    message="SKILL.md 设置了 disable-model-invocation: true，但缺少 agents/openai.yaml（Codex 侧将默认允许隐式调用）",
                    remediation="新增 agents/openai.yaml 并显式设置 policy.allow_implicit_invocation: false。",
                )
            )
        else:
            findings.append(
                Finding(
                    rule_id="OAI-MISSING",
                    severity="error" if config.require_openai_yaml else "warning",
                    category="openai_sync",
                    file=rel_oai,
                    line=1,
                    col=1,
                    message="技能包缺少 agents/openai.yaml",
                    remediation="补充包含 interface 与 policy 的 agents/openai.yaml。",
                )
            )
        return findings

    if not resolved_oai.is_file():
        findings.append(
            Finding(
                rule_id="OAI-SYNTAX",
                severity="syntax",
                category="openai_sync",
                file=rel_oai,
                line=1,
                col=1,
                message="agents/openai.yaml 必须是普通文件",
                remediation="将其替换为合法的 YAML 普通文件。",
            )
        )
        return findings

    text, _, enc_f = read_utf8_file(resolved_oai, rel_oai)
    findings.extend(enc_f)
    if text is None:
        return findings

    data, key_locs, yaml_f = parse_yaml_subset(
        text, file=rel_oai, line_offset=1, prefix="OAI", category="openai_sync"
    )
    findings.extend(yaml_f)
    if any(f.severity == "syntax" for f in yaml_f):
        return findings

    if not isinstance(data, dict):
        findings.append(
            Finding(
                rule_id="OAI-SYNTAX",
                severity="syntax",
                category="openai_sync",
                file=rel_oai,
                line=1,
                col=1,
                message="agents/openai.yaml 顶层必须是非空键值对映射（不能为 null、空文件或列表）",
                remediation="使用包含 interface / policy 的顶层映射结构。",
            )
        )
        return findings

    iface = data.get("interface")
    if not isinstance(iface, dict):
        findings.append(
            Finding(
                rule_id="OAI-INTERFACE-INVALID",
                severity="error",
                category="openai_sync",
                file=rel_oai,
                line=1,
                col=1,
                message="agents/openai.yaml 缺少有效的 interface 映射",
                remediation="添加包含 display_name 与 short_description 的 interface 块。",
            )
        )
    else:
        for req_key in ("display_name", "short_description"):
            val = iface.get(req_key)
            kline, kcol = key_locs.get(f"interface.{req_key}", (1, 1))
            if not isinstance(val, str) or not val.strip():
                findings.append(
                    Finding(
                        rule_id="OAI-INTERFACE-INVALID",
                        severity="error",
                        category="openai_sync",
                        file=rel_oai,
                        line=kline,
                        col=kcol,
                        message=f"interface.{req_key} 缺失或非非空字符串",
                        remediation=f"为 interface.{req_key} 提供清晰的非空说明。",
                    )
                )

        short_desc = iface.get("short_description")
        if isinstance(short_desc, str) and short_desc.strip():
            sd_len = len(short_desc.strip())
            kline, kcol = key_locs.get("interface.short_description", (1, 1))
            if sd_len > 160:
                findings.append(
                    Finding(
                        rule_id="OAI-SHORT-DESC-LEN",
                        severity="warning",
                        category="openai_sync",
                        file=rel_oai,
                        line=kline,
                        col=kcol,
                        message=f"interface.short_description 长度为 {sd_len} 字符（超过 160 字符）",
                        remediation="精简界面短说明，建议 25–64 字符。",
                    )
                )
            elif sd_len > 64:
                findings.append(
                    Finding(
                        rule_id="OAI-SHORT-DESC-LEN",
                        severity="info",
                        category="openai_sync",
                        file=rel_oai,
                        line=kline,
                        col=kcol,
                        message=f"interface.short_description 长度为 {sd_len} 字符（略高于 64 字符紧凑建议）",
                        remediation="可按需精简至 64 字符以内。",
                    )
                )

        default_prompt = iface.get("default_prompt")
        skill_name = (
            skill_fm.get("name").strip()
            if isinstance(skill_fm, dict) and isinstance(skill_fm.get("name"), str)
            else None
        )
        if isinstance(default_prompt, str) and skill_name:
            kline, kcol = key_locs.get("interface.default_prompt", (1, 1))
            for slug in PROMPT_SLUG_RE.findall(default_prompt):
                if slug != skill_name:
                    findings.append(
                        Finding(
                            rule_id="OAI-PROMPT-NAME-MISMATCH",
                            severity="warning",
                            category="openai_sync",
                            file=rel_oai,
                            line=kline,
                            col=kcol,
                            message=f"default_prompt 引用了 '${slug}'，与 SKILL.md 的 name '{skill_name}' 不一致",
                            evidence=f"${slug}",
                            remediation=f"将 default_prompt 中的 '${slug}' 更新为 '${skill_name}'。",
                        )
                    )

        brand_color = iface.get("brand_color")
        if brand_color is not None:
            kline, kcol = key_locs.get("interface.brand_color", (1, 1))
            if not isinstance(brand_color, str) or not HEX_COLOR_RE.fullmatch(brand_color.strip()):
                findings.append(
                    Finding(
                        rule_id="OAI-COLOR-FORMAT",
                        severity="warning",
                        category="openai_sync",
                        file=rel_oai,
                        line=kline,
                        col=kcol,
                        message=f"interface.brand_color '{brand_color}' 不符合 #RRGGBB 十六进制颜色格式",
                        remediation="使用 6 位十六进制颜色，如 '#2563EB'。",
                    )
                )

        for icon_key in ("icon_small", "icon_large"):
            icon_val = iface.get(icon_key)
            if icon_val is None:
                continue
            kline, kcol = key_locs.get(f"interface.{icon_key}", (1, 1))
            if not isinstance(icon_val, str) or not icon_val.strip():
                findings.append(
                    Finding(
                        rule_id="OAI-ASSET-BROKEN",
                        severity="error",
                        category="openai_sync",
                        file=rel_oai,
                        line=kline,
                        col=kcol,
                        message=f"interface.{icon_key} 必须为非空相对路径",
                        remediation="指向技能包内的有效图标路径或删除该字段。",
                    )
                )
                continue
            raw_icon = icon_val.strip()
            candidate = Path(raw_icon) if os.path.isabs(raw_icon) else (skill_root_res / raw_icon)
            icon_safe, icon_res, icon_f = validate_path_within_boundary(
                candidate, skill_root_res, scan_root_res, in_skill=True
            )
            if not icon_safe or icon_res is None:
                findings.extend(icon_f)
            elif not icon_res.is_file():
                findings.append(
                    Finding(
                        rule_id="OAI-ASSET-BROKEN",
                        severity="error",
                        category="openai_sync",
                        file=rel_oai,
                        line=kline,
                        col=kcol,
                        message=f"interface.{icon_key} 指向的图标文件不存在：{raw_icon}",
                        evidence=raw_icon,
                        remediation="补齐图标文件或修正路径。",
                    )
                )

    policy = data.get("policy")
    allow_implicit: bool | None = None
    policy_line, policy_col = key_locs.get("policy", (1, 1))
    if policy is not None:
        if not isinstance(policy, dict):
            findings.append(
                Finding(
                    rule_id="OAI-POLICY-TYPE",
                    severity="error",
                    category="openai_sync",
                    file=rel_oai,
                    line=policy_line,
                    col=policy_col,
                    message="policy 必须是键值对映射",
                    remediation="使用 policy: { allow_implicit_invocation: true|false }。",
                )
            )
            return findings
        if "allow_implicit_invocation" in policy:
            raw_allow = policy["allow_implicit_invocation"]
            aline, acol = key_locs.get("policy.allow_implicit_invocation", (policy_line, policy_col))
            if not isinstance(raw_allow, bool):
                findings.append(
                    Finding(
                        rule_id="OAI-POLICY-TYPE",
                        severity="error",
                        category="openai_sync",
                        file=rel_oai,
                        line=aline,
                        col=acol,
                        message=f"policy.allow_implicit_invocation 必须为布尔值，不能是 {type(raw_allow).__name__}",
                        evidence=f"allow_implicit_invocation: {raw_allow!r}",
                        remediation="移除引号，使用原生布尔值 true 或 false。",
                    )
                )
                return findings
            allow_implicit = raw_allow
            policy_line, policy_col = aline, acol

    if disable_model and allow_implicit is not False:
        findings.append(
            Finding(
                rule_id="OAI-INVOCATION-CONFLICT",
                severity="error",
                category="openai_sync",
                file=rel_oai,
                line=policy_line,
                col=policy_col,
                message="SKILL.md 禁用了模型自动调用，但 agents/openai.yaml 允许或默认允许隐式调用",
                evidence=f"allow_implicit_invocation: {allow_implicit}",
                remediation="核对预期调用策略并保留已有限制；若要求仅显式调用，请在 agents/openai.yaml 设置 policy.allow_implicit_invocation: false，未经授权勿放开自动触发。",
            )
        )
    elif not disable_model and allow_implicit is False:
        findings.append(
            Finding(
                rule_id="OAI-INVOCATION-CONFLICT",
                severity="error",
                category="openai_sync",
                file=rel_oai,
                line=policy_line,
                col=policy_col,
                message="agents/openai.yaml 禁用了隐式调用，但 SKILL.md 未设置 disable-model-invocation: true",
                evidence="allow_implicit_invocation: false",
                remediation="核对预期调用策略并保留已有限制；若要求仅显式调用，请在 SKILL.md 补充 disable-model-invocation: true，未经授权勿放开隐式触发。",
            )
        )

    return findings


# =============================================================================
# 5. Markdown Protection Mask & Anchor/Link Engine
# =============================================================================


def _mask_span(chars: list[str], start: int, end: int) -> None:
    for idx in range(start, end):
        if chars[idx] not in ("\n", "\r"):
            chars[idx] = " "


def mask_protected_spans(
    raw: str,
    relpath: str,
    fm_end_idx: int = 0,
) -> tuple[str, list[Finding]]:
    findings: list[Finding] = []
    chars = list(raw)
    n = len(chars)

    if fm_end_idx > 0:
        _mask_span(chars, 0, min(fm_end_idx, n))

    lines = raw.splitlines(keepends=True)
    in_fence = False
    fence_char = ""
    fence_len = 0
    fence_open_line = 0
    offset = 0
    for lineno, line in enumerate(lines, start=1):
        line_end = offset + len(line)
        if offset < fm_end_idx:
            offset = line_end
            continue
        stripped_nl = line.rstrip("\r\n")
        if not in_fence:
            m_open = re.match(r"^[ ]{0,3}(`{3,}|~{3,})(.*)$", stripped_nl)
            if m_open:
                marker, info = m_open.group(1), m_open.group(2)
                if not (marker[0] == "`" and "`" in info):
                    in_fence = True
                    fence_char = marker[0]
                    fence_len = len(marker)
                    fence_open_line = lineno
                    _mask_span(chars, offset, line_end)
        else:
            _mask_span(chars, offset, line_end)
            if re.match(rf"^[ ]{{0,3}}{re.escape(fence_char)}{{{fence_len},}}[ \t]*$", stripped_nl):
                in_fence = False
                fence_char = ""
                fence_len = 0
        offset = line_end

    if in_fence:
        findings.append(
            Finding(
                rule_id="MD-UNCLOSED-FENCE",
                severity="warning",
                category="markdown",
                file=relpath,
                line=fence_open_line,
                col=1,
                message=f"第 {fence_open_line} 行开启的围栏代码块未闭合",
                remediation="补齐匹配的闭合围栏分隔线。",
            )
        )

    masked_so_far = "".join(chars)
    for m in re.finditer(r"<!--.*?-->", masked_so_far, flags=re.DOTALL):
        _mask_span(chars, m.start(), m.end())

    i = 0
    while i < n:
        if chars[i] == "`":
            run_start = i
            while i < n and chars[i] == "`":
                i += 1
            tick_len = i - run_start
            search = i
            found_end = -1
            while search < n:
                if chars[search] == "`":
                    cand_start = search
                    while search < n and chars[search] == "`":
                        search += 1
                    if search - cand_start == tick_len:
                        found_end = search
                        break
                else:
                    search += 1
            if found_end != -1:
                _mask_span(chars, run_start, found_end)
                i = found_end
        else:
            i += 1

    return "".join(chars), findings


def strip_inline_markdown(heading: str) -> str:
    s = heading.strip()
    s = re.sub(r"!\[([^\]]*)\]\([^)]*\)", r"\1", s)
    s = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", s)
    s = re.sub(r"\[([^\]]+)\]\[[^\]]*\]", r"\1", s)
    s = re.sub(r"(`+)(.*?)\1", r"\2", s)
    s = re.sub(r"<[^>]+>", "", s)
    s = html.unescape(s)
    s = re.sub(r"(\*\*|__|~~)(.*?)\1", r"\2", s)
    s = re.sub(r"(?<!\w)(\*|_)(.*?)\1(?!\w)", r"\2", s)
    s = re.sub(r"\\([\\`*_{}\[\]()#+\-.!~|<>])", r"\1", s)
    return s


def gfm_slugify(raw_heading: str) -> str:
    s = unicodedata.normalize("NFC", strip_inline_markdown(raw_heading).strip()).lower()
    kept: list[str] = []
    for ch in s.replace("\t", " "):
        if ch in (" ", "-", "_"):
            kept.append(ch)
        else:
            cat = unicodedata.category(ch)
            if cat and cat[0] in ("L", "M", "N"):
                kept.append(ch)
    return "".join(kept).replace(" ", "-")


def extract_headings_and_anchors(
    raw: str,
    masked: str,
    relpath: str,
) -> tuple[set[str], list[Finding]]:
    findings: list[Finding] = []
    raw_lines = raw.splitlines()
    masked_lines = masked.splitlines()
    headings: list[tuple[int, int, str]] = []

    n = len(masked_lines)
    idx = 0
    while idx < n:
        mline = masked_lines[idx]
        rline = raw_lines[idx] if idx < len(raw_lines) else ""
        m_atx = re.match(r"^[ \t]{0,3}(#{1,6})(?:[ \t]+|$)(.*?)(?:[ \t]+#+[ \t]*)?$", mline)
        if m_atx:
            level = len(m_atx.group(1))
            m_raw = re.match(r"^[ \t]{0,3}#{1,6}(?:[ \t]+|$)(.*?)(?:[ \t]+#+[ \t]*)?$", rline)
            title = m_raw.group(1) if m_raw else m_atx.group(2)
            headings.append((idx + 1, level, title))
            idx += 1
            continue

        if (
            idx + 1 < n
            and mline.strip()
            and not mline.lstrip().startswith(("|", ">", "-", "*", "+"))
            and re.match(r"^[ \t]{0,3}(=+|-+)[ \t]*$", masked_lines[idx + 1])
            and not re.match(r"^[ \t]{0,3}---[ \t]*$", masked_lines[idx + 1])
        ):
            level = 1 if masked_lines[idx + 1].strip()[0] == "=" else 2
            headings.append((idx + 1, level, rline.strip()))
            idx += 2
            continue
        idx += 1

    for h_idx, (lineno, level, title) in enumerate(headings):
        if level < 2:
            continue
        next_line = headings[h_idx + 1][0] if h_idx + 1 < len(headings) else n + 1
        next_level = headings[h_idx + 1][1] if h_idx + 1 < len(headings) else 0
        if next_level <= level:
            between = masked_lines[lineno : next_line - 1]
            between_raw = raw_lines[lineno : next_line - 1]
            if not any(b.strip() for b in between) and not any(b.strip() for b in between_raw):
                findings.append(
                    Finding(
                        rule_id="STRUCT-EMPTY-SECTION",
                        severity="warning",
                        category="structure",
                        file=relpath,
                        line=lineno,
                        col=1,
                        message=f"标题 '{title.strip()}' 下缺少正文内容",
                        evidence=title.strip(),
                        remediation="补充该节内容或删除空标题。",
                    )
                )

    used: set[str] = set()
    counts: dict[str, int] = {}
    anchors: set[str] = set()
    for _, _, title in headings:
        base = gfm_slugify(title)
        if not base:
            continue
        if base not in used:
            slug = base
            counts[base] = 0
        else:
            num = counts.get(base, 0) + 1
            while f"{base}-{num}" in used:
                num += 1
            counts[base] = num
            slug = f"{base}-{num}"
        used.add(slug)
        anchors.add(slug)

    for m in re.finditer(
        r"""<(?:a|h[1-6])\b[^>]*\b(?:id|name)=["']([^"']+)["']""",
        masked,
        flags=re.IGNORECASE,
    ):
        anchors.add(unicodedata.normalize("NFC", m.group(1).strip()))

    return anchors, findings


def _parse_link_destination(text: str, start: int) -> tuple[str | None, int]:
    n = len(text)
    i = start
    while i < n and text[i] in (" ", "\t", "\n", "\r"):
        i += 1
    if i >= n:
        return None, start

    if text[i] == "<":
        end_angle = text.find(">", i + 1)
        if end_angle == -1:
            return None, start
        target = text[i + 1 : end_angle].strip()
        j = end_angle + 1
        while j < n and text[j] != ")":
            if text[j] == "\n":
                return None, start
            j += 1
        return (target, j + 1) if j < n else (None, start)

    buf: list[str] = []
    paren_depth = 0
    while i < n:
        ch = text[i]
        if ch == "\\" and i + 1 < n:
            buf.append(text[i + 1])
            i += 2
            continue
        if ch == "(":
            paren_depth += 1
            buf.append(ch)
            i += 1
        elif ch == ")":
            if paren_depth == 0:
                return "".join(buf).strip(), i + 1
            paren_depth -= 1
            buf.append(ch)
            i += 1
        elif ch in (" ", "\t", "\n", "\r"):
            j = i
            while j < n and text[j] in (" ", "\t"):
                j += 1
            if j < n and text[j] == ")":
                return "".join(buf).strip(), j + 1
            if j < n and text[j] in ('"', "'"):
                quote = text[j]
                j += 1
                while j < n and text[j] != quote:
                    j += 2 if text[j] == "\\" else 1
                j += 1
                while j < n and text[j] in (" ", "\t"):
                    j += 1
                if j < n and text[j] == ")":
                    return "".join(buf).strip(), j + 1
            return None, start
        else:
            buf.append(ch)
            i += 1
    return None, start


def _line_col_at(text: str, pos: int) -> tuple[int, int]:
    line = text.count("\n", 0, pos) + 1
    col = pos - text.rfind("\n", 0, pos)
    return line, col


def extract_links_and_imports(
    masked: str,
    filename: str,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    links: list[dict[str, Any]] = []
    imports: list[dict[str, Any]] = []

    ref_defs: dict[str, str] = {}
    for m in re.finditer(
        r"^[ \t]{0,3}\[([^\]]+)\]:[ \t]*(?:<([^>\n]+)>|(\S+))",
        masked,
        flags=re.MULTILINE,
    ):
        ref_id = re.sub(r"\s+", " ", m.group(1).strip()).lower()
        dest = (m.group(2) or m.group(3) or "").strip()
        if ref_id and dest:
            ref_defs[ref_id] = dest

    n = len(masked)
    i = 0
    while i < n:
        if masked[i] == "[" and (i == 0 or masked[i - 1] != "\\"):
            is_image = i > 0 and masked[i - 1] == "!"
            depth = 1
            j = i + 1
            while j < n and depth > 0:
                if masked[j] == "\\" and j + 1 < n:
                    j += 2
                    continue
                if masked[j] == "[":
                    depth += 1
                elif masked[j] == "]":
                    depth -= 1
                elif masked[j] == "\n":
                    break
                j += 1
            if depth != 0:
                i += 1
                continue
            label = masked[i + 1 : j - 1]
            if j < n and masked[j] == "(":
                dest, end_pos = _parse_link_destination(masked, j + 1)
                if dest is not None:
                    line, col = _line_col_at(masked, i)
                    links.append(
                        {"target": dest, "label": label, "line": line, "col": col, "is_image": is_image, "kind": "inline"}
                    )
                    i = end_pos
                    continue
            if j < n and masked[j] == "[":
                end_ref = masked.find("]", j + 1)
                if end_ref != -1 and "\n" not in masked[j + 1 : end_ref]:
                    ref_raw = masked[j + 1 : end_ref].strip() or label.strip()
                    ref_key = re.sub(r"\s+", " ", ref_raw).lower()
                    if ref_key in ref_defs:
                        line, col = _line_col_at(masked, i)
                        links.append(
                            {"target": ref_defs[ref_key], "label": label, "line": line, "col": col, "is_image": is_image, "kind": "reference"}
                        )
                        i = end_ref + 1
                        continue
            if not (j < n and masked[j] in (":", "(")):
                ref_key = re.sub(r"\s+", " ", label.strip()).lower()
                if ref_key in ref_defs:
                    line, col = _line_col_at(masked, i)
                    links.append(
                        {"target": ref_defs[ref_key], "label": label, "line": line, "col": col, "is_image": is_image, "kind": "shortcut"}
                    )
                    i = j
                    continue
        i += 1

    if filename in STANDALONE_DOC_NAMES:
        for m in re.finditer(
            r"(?:^|(?<=\s))@((?:\.\.?/)?[A-Za-z0-9._-]+(?:/[A-Za-z0-9._-]+)*\.(?:md|markdown|txt|yaml|yml|json))\b",
            masked,
            flags=re.MULTILINE,
        ):
            line, col = _line_col_at(masked, m.start(1))
            imports.append({"target": m.group(1), "line": line, "col": col})

    return links, imports


def load_markdown_doc(
    fpath: Path,
    relpath: str,
) -> tuple[ParsedDoc | None, list[Finding]]:
    """Shared read + frontmatter + mask + heading + link loader for Markdown files."""
    findings: list[Finding] = []
    raw, byte_len, enc_f = read_utf8_file(fpath, relpath)
    findings.extend(enc_f)
    if raw is None:
        return None, findings

    fm_text, fm_start, body, fm_end, fm_extract_f = extract_frontmatter(raw, relpath)
    findings.extend(fm_extract_f)
    masked, mask_f = mask_protected_spans(raw, relpath, fm_end)
    findings.extend(mask_f)
    anchors, h_f = extract_headings_and_anchors(raw, masked, relpath)
    findings.extend(h_f)
    links, imports = extract_links_and_imports(masked, fpath.name)
    doc = ParsedDoc(
        path=fpath.resolve(),
        relpath=relpath,
        raw=raw,
        masked=masked,
        fm_text=fm_text,
        fm_start_line=fm_start,
        body=body,
        headings_anchors=anchors,
        links=links,
        imports=imports,
        metrics=measure_text(raw, byte_len),
    )
    return doc, findings


# =============================================================================
# 6. Metrics, Security Scanner, Global Sanitizer & Link/Graph Auditor
# =============================================================================


def measure_text(text: str, utf8_bytes: int | None = None) -> TextMetrics:
    lines = len(text.splitlines()) if text else 0
    bcount = utf8_bytes if utf8_bytes is not None else len(text.encode("utf-8"))
    non_ws = sum(1 for ch in text if not ch.isspace())
    return TextMetrics(lines=lines, utf8_bytes=bcount, non_ws_chars=non_ws)


_PEM_RE = re.compile(
    r"-----BEGIN " + r"(?:RSA |EC |DSA |OPENSSH |PGP )?PRIVATE KEY-----"
)
_SECRET_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("PEM private key", _PEM_RE),
    (
        "OpenAI/Anthropic API key",
        re.compile(r"(?<![A-Za-z0-9_-])(sk-(?:proj-|ant-api\d{2}-)?[A-Za-z0-9_-]{20,})(?![A-Za-z0-9_-])"),
    ),
    (
        "GitHub token",
        re.compile(r"\b(gh[pousr]_[A-Za-z0-9]{36,}|github_pat_[A-Za-z0-9_]{22,})\b"),
    ),
    ("AWS access key", re.compile(r"\b((?:AKIA|ASIA)[0-9A-Z]{16})\b")),
    ("Google API key", re.compile(r"\b(AIza[0-9A-Za-z_-]{35})\b")),
    ("Slack token", re.compile(r"\b(xox[baprs]-[0-9A-Za-z-]{10,})\b")),
    ("Hugging Face token", re.compile(r"\b(hf_[A-Za-z0-9]{20,})\b")),
    ("Credentialed URL", re.compile(r"(https?://[^/\s:@]+:[^/\s@]+@[^/\s]+)")),
)

_GENERIC_SECRET_RE = re.compile(
    r"""(?i)(\b(?:api[_-]?key|client_secret|access_token|auth_token|password)\s*[:=]\s*["']?)([A-Za-z0-9/+_-]{20,})(["']?)"""
)

_PRIV_PATH_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"""(?<![A-Za-z0-9_])/Users/([A-Za-z0-9._-]+)(?:/[^\s"'`<>)]*)?"""),
    re.compile(r"""(?<![A-Za-z0-9_])/home/([A-Za-z0-9._-]+)(?:/[^\s"'`<>)]*)?"""),
    re.compile(r"""[A-Za-z]:\\Users\\([A-Za-z0-9._-]+)(?:\\[^\s"'`<>)]*)?"""),
)


def _has_two_char_classes(val: str) -> bool:
    classes = sum(
        (
            any(c.islower() for c in val),
            any(c.isupper() for c in val),
            any(c.isdigit() for c in val),
            any(not c.isalnum() for c in val),
        )
    )
    return classes >= 2


def _is_generic_secret(val: str) -> bool:
    low = val.lower()
    if any(w in low for w in PLACEHOLDER_SECRET_WORDS):
        return False
    return _has_two_char_classes(val)


def _is_private_path(user: str, full: str) -> bool:
    if user.lower() in PLACEHOLDER_USERNAMES:
        return False
    if any(ch in full for ch in ("<", ">", "{", "}", "$")):
        return False
    return True


def sanitize_text(text: str) -> str:
    """Redact all recognized secrets and private host paths from any output string."""
    if not text:
        return text
    out = text
    for _, pat in _SECRET_PATTERNS:
        out = pat.sub("[REDACTED]", out)

    def _repl_generic(m: re.Match[str]) -> str:
        val = m.group(2)
        if not _is_generic_secret(val):
            return m.group(0)
        return f"{m.group(1)}[REDACTED]{m.group(3)}"

    out = _GENERIC_SECRET_RE.sub(_repl_generic, out)

    def _repl_priv_path(m: re.Match[str]) -> str:
        if not _is_private_path(m.group(1), m.group(0)):
            return m.group(0)
        return "[REDACTED_PATH]"

    for pat in _PRIV_PATH_PATTERNS:
        out = pat.sub(_repl_priv_path, out)
    return out


def sanitize_value(obj: Any) -> Any:
    """Recursively sanitize all strings in structured report payloads."""
    if isinstance(obj, str):
        return sanitize_text(obj)
    if isinstance(obj, list):
        return [sanitize_value(item) for item in obj]
    if isinstance(obj, dict):
        return {k: sanitize_value(v) for k, v in obj.items()}
    return obj


def _spans_overlap(a: tuple[int, int], b: tuple[int, int]) -> bool:
    return a[0] < b[1] and b[0] < a[1]


def scan_secrets_and_private_paths(raw: str, relpath: str) -> list[Finding]:
    findings: list[Finding] = []
    for lineno, line in enumerate(raw.splitlines(), start=1):
        covered_spans: list[tuple[int, int]] = []
        for label, pat in _SECRET_PATTERNS:
            for m in pat.finditer(line):
                span = m.span(1) if m.lastindex else m.span(0)
                if any(_spans_overlap(span, prev) for prev in covered_spans):
                    continue
                covered_spans.append(span)
                findings.append(
                    Finding(
                        rule_id="SEC-SECRET-KEY",
                        severity="security",
                        category="security",
                        file=relpath,
                        line=lineno,
                        col=span[0] + 1,
                        message=f"疑似明文凭据泄露（{label}）",
                        evidence="[REDACTED]",
                        remediation="立即撤销或轮换凭据，并替换为占位符（如 <TOKEN>）。",
                    )
                )

        for m in _GENERIC_SECRET_RE.finditer(line):
            val = m.group(2)
            span = m.span(2)
            if any(_spans_overlap(span, prev) for prev in covered_spans):
                continue
            if not _is_generic_secret(val):
                continue
            covered_spans.append(span)
            findings.append(
                Finding(
                    rule_id="SEC-SECRET-KEY",
                    severity="security",
                    category="security",
                    file=relpath,
                    line=lineno,
                    col=span[0] + 1,
                    message="疑似明文密钥/密码赋值",
                    evidence="[REDACTED]",
                    remediation="使用环境变量或占位符替代明文凭据。",
                )
            )

        for pat in _PRIV_PATH_PATTERNS:
            for m in pat.finditer(line):
                if not _is_private_path(m.group(1), m.group(0)):
                    continue
                findings.append(
                    Finding(
                        rule_id="SEC-PRIV-PATH",
                        severity="security",
                        category="security",
                        file=relpath,
                        line=lineno,
                        col=m.start() + 1,
                        message="检出宿主机个人绝对路径",
                        evidence="[REDACTED_PATH]",
                        remediation="改用相对路径或 <SKILL_DIR> / <PROJECT_ROOT> 占位符。",
                    )
                )
    return findings


def _check_link_target(
    source_doc: ParsedDoc,
    raw_target: str,
    line: int,
    col: int,
    *,
    is_skill_unit: bool,
    unit_root: Path,
    scan_root: Path,
    mode: str,
    docs_by_path: dict[Path, ParsedDoc],
    is_import: bool = False,
) -> tuple[Path | None, list[Finding]]:
    """Resolve and validate a local link or @import strictly inside authorized boundary."""
    findings: list[Finding] = []
    target = raw_target.strip()
    if not target:
        return None, findings

    if target.lower().startswith(EXTERNAL_SCHEMES):
        return None, findings

    path_part, has_hash, frag_raw = target.partition("#")
    path_decoded = unquote(path_part)
    fragment = unicodedata.normalize("NFC", unquote(frag_raw)) if has_hash else ""

    # Pure same-file anchor
    if not path_decoded and has_hash:
        if fragment and fragment not in source_doc.headings_anchors:
            close = difflib.get_close_matches(fragment.lower(), sorted(source_doc.headings_anchors), n=1)
            hint = f"（是否想写 #{close[0]}？）" if close else ""
            findings.append(
                Finding(
                    rule_id="LINK-ANCHOR-MISSING",
                    severity="error",
                    category="links",
                    file=source_doc.relpath,
                    line=line,
                    col=col,
                    message=f"页内锚点 '#{fragment}' 不存在{hint}",
                    evidence=f"#{fragment}",
                    remediation="修正锚点名称以匹配目标标题的 GFM slug。",
                )
            )
        return source_doc.path, findings

    if os.path.isabs(path_decoded) or re.match(r"^[A-Za-z]:\\", path_decoded):
        findings.append(
            Finding(
                rule_id="LINK-ABS-PATH",
                severity="error",
                category="links",
                file=source_doc.relpath,
                line=line,
                col=col,
                message=f"禁止在指令文档中使用绝对路径链接：{path_decoded}",
                evidence=path_decoded,
                remediation="改为相对路径（如 ./references/...）。",
            )
        )
        return None, findings

    unit_root_res = unit_root.resolve(strict=True)
    scan_root_res = scan_root.resolve(strict=True)
    raw_joined = source_doc.path.parent / path_decoded
    lexical_target = Path(os.path.normpath(str(raw_joined)))

    # Redundant bounce out and back into skill dir (../my-skill/...)
    if is_skill_unit and ".." in Path(path_decoded).parts:
        cur = source_doc.path.parent.resolve(strict=True)
        left_root = False
        for part in Path(path_decoded).parts:
            cur = Path(os.path.normpath(str(cur / part)))
            if not is_within(cur, unit_root_res):
                left_root = True
                break
        if left_root and is_within(lexical_target, unit_root_res):
            findings.append(
                Finding(
                    rule_id="LINK-REDUNDANT-PARENT",
                    severity="warning",
                    category="links",
                    file=source_doc.relpath,
                    line=line,
                    col=col,
                    message=f"相对路径先跳出再回到本技能目录，目录重命名后将失效：{path_decoded}",
                    evidence=path_decoded,
                    remediation="改为不离开本技能根目录的包内相对路径。",
                )
            )

    # Enforce strict lexical boundary BEFORE touching filesystem
    if is_skill_unit:
        if not is_within(lexical_target, unit_root_res):
            if (mode == "repo" and not is_within(lexical_target, scan_root_res)) or (
                mode != "repo" and not is_within(lexical_target, unit_root_res.parent)
            ):
                findings.append(
                    Finding(
                        rule_id="SEC-PATH-ESCAPE",
                        severity="security",
                        category="security",
                        file=source_doc.relpath,
                        line=line,
                        col=col,
                        message=f"链接路径穿越越出允许边界：{path_decoded}",
                        evidence=path_decoded,
                        remediation="移除越界路径，保持所有引用在技能包内部。",
                    )
                )
                return None, findings
            findings.append(
                Finding(
                    rule_id="LINK-CROSS-SKILL",
                    severity="error",
                    category="links",
                    file=source_doc.relpath,
                    line=line,
                    col=col,
                    message=f"禁止跨技能或越出技能包根目录的相对路径：{path_decoded}",
                    evidence=path_decoded,
                    remediation="保持单技能完全独立，仅引用本技能包内资源（./references/...）。",
                )
            )
            return None, findings
    else:
        # Standalone file (default boundary = parent dir) or repo mode (boundary = scan_root)
        if not is_within(lexical_target, scan_root_res):
            findings.append(
                Finding(
                    rule_id="SEC-PATH-ESCAPE",
                    severity="security",
                    category="security",
                    file=source_doc.relpath,
                    line=line,
                    col=col,
                    message=f"链接或导入路径越出允许扫描边界：{path_decoded}",
                    evidence=path_decoded,
                    remediation="仅引用授权边界内路径；如需跨目录校验，请以仓库根目录作为检查目标。",
                )
            )
            return None, findings

    # Full-path segment-by-segment symlink validation BEFORE any exists/open/read
    boundary_for_check = unit_root_res if is_skill_unit else scan_root_res
    safe, resolved_target, sym_f = validate_path_within_boundary(
        lexical_target, boundary_for_check, scan_root_res, in_skill=is_skill_unit
    )
    findings.extend(sym_f)
    if not safe or resolved_target is None:
        return None, findings

    if not resolved_target.exists() or resolved_target.is_dir():
        findings.append(
            Finding(
                rule_id="LINK-BROKEN",
                severity="error",
                category="links",
                file=source_doc.relpath,
                line=line,
                col=col,
                message=f"链接目标不存在或为目录：{path_decoded}",
                evidence=path_decoded,
                remediation="修正相对路径或补齐目标文件。",
            )
        )
        return None, findings

    # Verify anchor only after target has passed full boundary validation
    if has_hash and fragment and resolved_target.suffix.lower() in MARKDOWN_EXTS:
        target_doc = docs_by_path.get(resolved_target)
        if target_doc is None:
            t_rel = posix_rel(resolved_target, scan_root_res)
            loaded, _ = load_markdown_doc(resolved_target, t_rel)
            t_anchors = loaded.headings_anchors if loaded is not None else set()
        else:
            t_anchors = target_doc.headings_anchors

        if fragment not in t_anchors:
            close = difflib.get_close_matches(fragment.lower(), sorted(t_anchors), n=1)
            hint = f"（是否想写 #{close[0]}？）" if close else ""
            findings.append(
                Finding(
                    rule_id="LINK-ANCHOR-MISSING",
                    severity="error",
                    category="links",
                    file=source_doc.relpath,
                    line=line,
                    col=col,
                    message=f"目标文件 '{path_decoded}' 中不存在锚点 '#{fragment}'{hint}",
                    evidence=f"{path_decoded}#{fragment}",
                    remediation="核对目标文件标题并修正锚点 slug。",
                )
            )

    return resolved_target, findings


def _find_cycles(
    adj: dict[str, set[str]],
    *,
    allow_self_loop: bool = False,
) -> list[list[str]]:
    visited: set[str] = set()
    on_stack: list[str] = []
    in_stack: set[str] = set()
    cycles: list[list[str]] = []
    seen_sigs: set[tuple[str, ...]] = set()

    def dfs(node: str) -> None:
        visited.add(node)
        on_stack.append(node)
        in_stack.add(node)
        for nxt in sorted(adj.get(node, ())):
            if nxt == node:
                if not allow_self_loop:
                    sig = (node,)
                    if sig not in seen_sigs:
                        seen_sigs.add(sig)
                        cycles.append([node, node])
                continue
            if nxt in in_stack:
                start_i = on_stack.index(nxt)
                cyc = on_stack[start_i:] + [nxt]
                core = cyc[:-1]
                min_i = core.index(min(core))
                sig = tuple(core[min_i:] + core[:min_i])
                if sig not in seen_sigs:
                    seen_sigs.add(sig)
                    cycles.append(cyc)
            elif nxt not in visited:
                dfs(nxt)
        on_stack.pop()
        in_stack.remove(node)

    for node in sorted(adj.keys()):
        if node not in visited:
            dfs(node)
    return cycles


# =============================================================================
# 7. Unit Auditing Pipelines
# =============================================================================


def _check_entry_budgets(
    entry_rel: str,
    entry_name: str,
    total_m: TextMetrics,
    body_m: TextMetrics,
    config: CheckConfig,
) -> list[Finding]:
    findings: list[Finding] = []
    if body_m.non_ws_chars == 0:
        findings.append(
            Finding(
                rule_id="SIZE-EMPTY-BODY",
                severity="error",
                category="metrics",
                file=entry_rel,
                line=1,
                col=1,
                message="入口指令文件去除 frontmatter 后正文为空",
                remediation="补充可执行的指令正文。",
            )
        )

    if config.max_lines is not None:
        if total_m.lines > config.max_lines:
            findings.append(
                Finding(
                    rule_id="SIZE-BUDGET-LINES",
                    severity="error",
                    category="metrics",
                    file=entry_rel,
                    line=1,
                    col=1,
                    message=f"文件共 {total_m.lines} 行，超过硬预算 --max-lines {config.max_lines}",
                    remediation="将分支细节下沉至 references/ 或精简冗余规则。",
                )
            )
    elif entry_name == "SKILL.md" and total_m.lines > 500:
        findings.append(
            Finding(
                rule_id="SIZE-SKILL-LINES-SOFT",
                severity="warning",
                category="metrics",
                file=entry_rel,
                line=1,
                col=1,
                message=f"SKILL.md 共 {total_m.lines} 行，超过 500 行推荐上限",
                remediation="将长细则按需拆分到 references/。",
            )
        )

    if config.max_bytes is not None:
        if total_m.utf8_bytes > config.max_bytes:
            findings.append(
                Finding(
                    rule_id="SIZE-BUDGET-BYTES",
                    severity="error",
                    category="metrics",
                    file=entry_rel,
                    line=1,
                    col=1,
                    message=f"文件为 {total_m.utf8_bytes} 字节，超过硬预算 --max-bytes {config.max_bytes}",
                    remediation="压缩入口文本或移出低频内容。",
                )
            )
    elif entry_name in STANDALONE_DOC_NAMES and total_m.utf8_bytes > 32768:
        findings.append(
            Finding(
                rule_id="SIZE-REPO-DOC-BYTES-SOFT",
                severity="warning",
                category="metrics",
                file=entry_rel,
                line=1,
                col=1,
                message=f"{entry_name} 为 {total_m.utf8_bytes} 字节，超过 Codex 默认 32 KiB (32768 B) 预算线",
                remediation="精简常驻入口并将细节外移至按需文档。",
            )
        )

    if config.max_non_ws_chars is not None and total_m.non_ws_chars > config.max_non_ws_chars:
        findings.append(
            Finding(
                rule_id="SIZE-BUDGET-CHARS",
                severity="error",
                category="metrics",
                file=entry_rel,
                line=1,
                col=1,
                message=f"文件含 {total_m.non_ws_chars} 个非空白字符，超过硬预算 --max-non-ws-chars {config.max_non_ws_chars}",
                remediation="精简文字密度或将细节移入 references/。",
            )
        )
    return findings


def _parse_doc_frontmatter(
    doc: ParsedDoc,
    *,
    is_skill_entry: bool,
    expected_dir_name: str | None,
) -> tuple[dict[str, Any] | None, list[Finding]]:
    findings: list[Finding] = []
    if is_skill_entry:
        if doc.fm_text is None:
            # FM-UNCLOSED already recorded by extract_frontmatter when leading '---' line was unclosed
            raw_no_bom = doc.raw.lstrip("\ufeff")
            first_line = raw_no_bom.splitlines()[0].rstrip("\r\n") if raw_no_bom else ""
            if first_line != "---":
                findings.append(
                    Finding(
                        rule_id="FM-MISSING",
                        severity="error",
                        category="frontmatter",
                        file=doc.relpath,
                        line=1,
                        col=1,
                        message="SKILL.md 缺少 YAML frontmatter",
                        remediation="在文件顶部添加含 name 与 description 的 YAML frontmatter。",
                    )
                )
            return None, findings
        fm_data, key_locs, yaml_f = parse_yaml_subset(
            doc.fm_text, file=doc.relpath, line_offset=doc.fm_start_line, prefix="FM", category="frontmatter"
        )
        findings.extend(yaml_f)
        if any(f.severity == "syntax" for f in yaml_f):
            return None, findings
        skill_fm, contract_f = check_skill_frontmatter(
            fm_data, key_locs, doc.relpath, expected_dir_name=expected_dir_name
        )
        findings.extend(contract_f)
        return skill_fm, findings

    if doc.fm_text is not None:
        _, _, yaml_f = parse_yaml_subset(
            doc.fm_text, file=doc.relpath, line_offset=doc.fm_start_line, prefix="FM", category="frontmatter"
        )
        findings.extend(yaml_f)
    return None, findings


_SRC_DEF_LIST_RE = re.compile(
    r"^[ \t]*[-*+][ \t]+`?(SRC-(\d+))`?(?=[ \t\[—\-|:(]|$)"
)
_SRC_DEF_TABLE_RE = re.compile(r"^[ \t]*\|[ \t]*`?(SRC-(\d+))`?[ \t]*\|")
_SRC_REF_RE = re.compile(r"(?<![A-Za-z0-9_-])(SRC-\d{3})(?![A-Za-z0-9_-])")
_SRC_URL_RE = re.compile(r"https?://[^\s)>\]\"'`]+")


def _strip_fences_and_comments(text: str, fm_end_offset: int = 0) -> str:
    """Mask YAML frontmatter, fenced code blocks, and HTML comments while preserving newlines."""
    chars = list(text)
    n = len(chars)
    _mask_span(chars, 0, min(fm_end_offset, n))

    # Mask fenced code blocks
    pos = 0
    in_fence = False
    fence_char = ""
    fence_len = 0
    for line in text.splitlines(keepends=True):
        line_start = pos
        line_end = pos + len(line)
        pos = line_end
        if line_end <= fm_end_offset:
            continue
        stripped = line.rstrip("\r\n")
        if not in_fence:
            m_open = re.match(r"^[ ]{0,3}(`{3,}|~{3,})", stripped)
            if m_open:
                in_fence = True
                fence_char = m_open.group(1)[0]
                fence_len = len(m_open.group(1))
                _mask_span(chars, line_start, line_end)
        else:
            _mask_span(chars, line_start, line_end)
            m_close = re.match(r"^[ ]{0,3}(`{3,}|~{3,})[ \t]*$", stripped)
            if m_close and m_close.group(1)[0] == fence_char and len(m_close.group(1)) >= fence_len:
                in_fence = False

    # Mask HTML comments outside fenced regions
    masked_so_far = "".join(chars)
    for m_cmt in re.finditer(r"<!--.*?-->", masked_so_far, flags=re.DOTALL):
        _mask_span(chars, m_cmt.start(), m_cmt.end())

    return "".join(chars)


def check_sources_catalog(
    sources_doc: ParsedDoc,
    other_ref_docs: Sequence[ParsedDoc],
) -> list[Finding]:
    """Validate references/sources.md catalog integrity when present in a skill package."""
    findings: list[Finding] = []
    cleaned = _strip_fences_and_comments(
        sources_doc.raw, max(0, len(sources_doc.raw) - len(sources_doc.body))
    )
    definitions: list[tuple[int, str, str, str]] = []

    for lineno, line in enumerate(cleaned.splitlines(), start=1):
        m = _SRC_DEF_LIST_RE.match(line) or _SRC_DEF_TABLE_RE.match(line)
        if m:
            definitions.append((lineno, m.group(1), m.group(2), line))

    seen_ids: set[str] = set()
    seen_urls: dict[str, str] = {}
    ordered_valid: list[tuple[int, str, int]] = []

    if not definitions:
        findings.append(
            Finding(
                rule_id="SRC-EMPTY",
                severity="error",
                category="sources",
                file=sources_doc.relpath,
                line=1,
                col=1,
                message="references/sources.md 未包含任何 SRC-NNN 来源条目定义",
                remediation="使用 '- SRC-001 [标题](URL) — ...' 格式从 SRC-001 起连续编目。",
            )
        )
    else:
        for lineno, raw_id, digits, line_text in definitions:
            num = int(digits)
            if len(digits) != 3 or num < 1:
                findings.append(
                    Finding(
                        rule_id="SRC-ID-FORMAT",
                        severity="error",
                        category="sources",
                        file=sources_doc.relpath,
                        line=lineno,
                        col=1,
                        message=f"来源编号 '{raw_id}' 格式不合法（须为三位零填充且从 SRC-001 开始）",
                        evidence=raw_id,
                        remediation="改为三位零填充正整数编号（如 SRC-001）。",
                    )
                )
            elif raw_id in seen_ids:
                findings.append(
                    Finding(
                        rule_id="SRC-DUPLICATE",
                        severity="error",
                        category="sources",
                        file=sources_doc.relpath,
                        line=lineno,
                        col=1,
                        message=f"来源编号 '{raw_id}' 重复定义",
                        evidence=raw_id,
                        remediation="确保每条来源拥有唯一且连续的 SRC-NNN 编号。",
                    )
                )
            else:
                seen_ids.add(raw_id)
                ordered_valid.append((lineno, raw_id, num))

            m_url = _SRC_URL_RE.search(line_text)
            if m_url:
                url = m_url.group(0).rstrip(".,;。，；）)")
                if url in seen_urls:
                    findings.append(
                        Finding(
                            rule_id="SRC-URL-DUPLICATE",
                            severity="warning",
                            category="sources",
                            file=sources_doc.relpath,
                            line=lineno,
                            col=1,
                            message=f"来源主链接与 {seen_urls[url]} 重复：{url}",
                            evidence=url,
                            remediation="合并重复来源条目，保持一号一源。",
                        )
                    )
                else:
                    seen_urls[url] = raw_id

        expected = 1
        for lineno, raw_id, num in ordered_valid:
            if num != expected:
                findings.append(
                    Finding(
                        rule_id="SRC-SEQUENCE",
                        severity="error",
                        category="sources",
                        file=sources_doc.relpath,
                        line=lineno,
                        col=1,
                        message=f"来源编号不连续或乱序：期望 SRC-{expected:03d}，实际为 {raw_id}",
                        evidence=raw_id,
                        remediation="从 SRC-001 起按顺序严格连续编号，禁止跳号或跨包保留号段。",
                    )
                )
                expected = num + 1 if num > expected else expected
            else:
                expected += 1

    # Enforce zero '../' and zero local relative links inside references/sources.md
    for link in sources_doc.links:
        raw_target = link["target"].strip()
        if not raw_target or raw_target.lower().startswith(EXTERNAL_SCHEMES):
            continue
        path_part, has_hash, _ = raw_target.partition("#")
        path_decoded = unquote(path_part.strip())
        if not path_decoded and has_hash:
            continue
        if ".." in Path(path_decoded).parts:
            findings.append(
                Finding(
                    rule_id="SRC-PARENT-LINK",
                    severity="error",
                    category="sources",
                    file=sources_doc.relpath,
                    line=link["line"],
                    col=link["col"],
                    message=f"references/sources.md 禁止含 '..' 的相对链接：{path_decoded}",
                    evidence=path_decoded,
                    remediation="改用反引号纯文本指代根目录 LICENSE 或 NOTICE，严禁使用 '../' 链接。",
                )
            )
        else:
            findings.append(
                Finding(
                    rule_id="SRC-LOCAL-LINK",
                    severity="error",
                    category="sources",
                    file=sources_doc.relpath,
                    line=link["line"],
                    col=link["col"],
                    message=f"references/sources.md 作为单跳叶子文档禁止链向包内文件：{path_decoded}",
                    evidence=path_decoded,
                    remediation="移除包内相对链接，改用行内代码指代文件名以维持单跳零互链。",
                )
            )

    # Verify all SRC-NNN references in sibling references/*.md resolve to defined IDs
    if seen_ids:
        for ref_doc in other_ref_docs:
            ref_cleaned = _strip_fences_and_comments(
                ref_doc.raw, max(0, len(ref_doc.raw) - len(ref_doc.body))
            )
            for lineno, line in enumerate(ref_cleaned.splitlines(), start=1):
                for m_ref in _SRC_REF_RE.finditer(line):
                    ref_id = m_ref.group(1)
                    if ref_id not in seen_ids:
                        findings.append(
                            Finding(
                                rule_id="SRC-DANGLING-REF",
                                severity="error",
                                category="sources",
                                file=ref_doc.relpath,
                                line=lineno,
                                col=m_ref.start() + 1,
                                message=f"引用了未在 references/sources.md 定义的来源编号：{ref_id}",
                                evidence=ref_id,
                                remediation="将编号对齐至 references/sources.md 中已定义的 SRC-NNN。",
                            )
                        )

    return findings


def audit_skill_unit(
    unit: TargetUnit,
    scan_root: Path,
    mode: str,
    config: CheckConfig,
) -> tuple[UnitReport, list[Finding], int, int]:
    """Audit a single standalone skill directory.

    Returns (unit_report, findings, files_discovered, files_scanned).
    """
    findings: list[Finding] = []
    skill_root = unit.root.resolve(strict=True)
    scan_root_res = scan_root.resolve(strict=True)
    entry_path = skill_root / "SKILL.md"
    entry_rel = posix_rel(entry_path, scan_root_res)

    all_files: list[Path] = []
    md_files: list[Path] = []
    content_nodes: set[str] = set()

    for dirpath, dirnames, filenames in os.walk(skill_root, followlinks=False):
        cur_dir = Path(dirpath)
        kept_dirs: list[str] = []
        for dname in sorted(dirnames):
            if dname in NOISE_DIRS:
                continue
            dpath = cur_dir / dname
            drel = posix_rel(dpath, scan_root_res)
            if os.path.islink(dpath):
                _, _, sym_f = inspect_symlink(dpath, skill_root, drel, in_skill=True)
                findings.extend(sym_f)
                continue
            kept_dirs.append(dname)
        dirnames[:] = kept_dirs

        for fname in sorted(filenames):
            fpath = cur_dir / fname
            frel = posix_rel(fpath, scan_root_res)
            pkg_rel = posix_rel(fpath, skill_root)

            if fname == ".DS_Store":
                findings.append(
                    Finding(
                        rule_id="PKG-JUNK-FILE",
                        severity="info",
                        category="package",
                        file=frel,
                        line=1,
                        col=1,
                        message="包内存在系统隐藏文件 .DS_Store",
                        remediation="移除 .DS_Store 等无关文件。",
                    )
                )
                continue

            if os.path.islink(fpath):
                safe, _, sym_f = inspect_symlink(fpath, skill_root, frel, in_skill=True)
                findings.extend(sym_f)
                if not safe:
                    continue

            all_files.append(fpath)
            if fpath.suffix.lower() in MARKDOWN_EXTS:
                md_files.append(fpath)

            parts = Path(pkg_rel).parts
            in_tests = len(parts) > 0 and parts[0] == "tests"
            is_hidden = any(p.startswith(".") for p in parts)
            if (
                not in_tests
                and not is_hidden
                and pkg_rel != "SKILL.md"
                and pkg_rel != "agents/openai.yaml"
                and fname not in ORPHAN_EXEMPT_NAMES
                and not fname.endswith(".pyc")
            ):
                content_nodes.add(pkg_rel)

    # Enforce SKILL.md must be a regular file (not missing and not a directory!)
    entry_safe, entry_res, entry_path_f = validate_path_within_boundary(
        entry_path, skill_root, scan_root_res, in_skill=True
    )
    findings.extend(entry_path_f)
    if entry_safe and (entry_res is None or not entry_res.is_file()):
        findings.append(
            Finding(
                rule_id="FM-MISSING",
                severity="error",
                category="frontmatter",
                file=entry_rel,
                line=1,
                col=1,
                message="技能根目录缺少普通文件 SKILL.md（缺失或为目录）",
                remediation="在技能根目录创建普通文件 SKILL.md 并包含有效 frontmatter。",
            )
        )

    docs_by_path: dict[Path, ParsedDoc] = {}
    skill_fm_dict: dict[str, Any] | None = None
    entry_total_m = TextMetrics(0, 0, 0)
    entry_fm_m = TextMetrics(0, 0, 0)
    entry_body_m = TextMetrics(0, 0, 0)

    for mpath in sorted(md_files):
        mrel = posix_rel(mpath, scan_root_res)
        pkg_rel = posix_rel(mpath, skill_root)
        doc, load_f = load_markdown_doc(mpath, mrel)
        findings.extend(load_f)
        if doc is None:
            continue
        docs_by_path[doc.path] = doc

        if pkg_rel == "SKILL.md":
            entry_total_m = doc.metrics
            entry_fm_m = measure_text(doc.fm_text or "")
            entry_body_m = measure_text(doc.body)
            skill_fm_dict, fm_f = _parse_doc_frontmatter(
                doc, is_skill_entry=True, expected_dir_name=skill_root.name
            )
            findings.extend(fm_f)
            findings.extend(_check_entry_budgets(mrel, "SKILL.md", entry_total_m, entry_body_m, config))
        else:
            _, fm_f = _parse_doc_frontmatter(doc, is_skill_entry=False, expected_dir_name=None)
            findings.extend(fm_f)

    # Sync check for agents/openai.yaml (with full directory-segment boundary check)
    findings.extend(check_openai_yaml(skill_root, scan_root_res, skill_fm_dict, config))

    # Validate references/sources.md catalog integrity when present
    sources_doc = docs_by_path.get((skill_root / "references" / "sources.md").resolve())
    if sources_doc is not None:
        other_ref_docs = [
            d
            for p, d in sorted(docs_by_path.items())
            if p != sources_doc.path and posix_rel(p, skill_root).startswith("references/")
        ]
        findings.extend(check_sources_catalog(sources_doc, other_ref_docs))

    # Security & UTF-8 encoding scan on all candidate text files
    files_discovered = 0
    files_scanned = 0
    for fpath in sorted(all_files):
        pkg_rel = posix_rel(fpath, skill_root)
        frel = posix_rel(fpath, scan_root_res)
        parts = Path(pkg_rel).parts
        in_tests = len(parts) > 0 and parts[0] == "tests"
        if fpath.suffix.lower() not in TEXT_SCAN_EXTS and fpath.name not in ORPHAN_EXEMPT_NAMES:
            continue
        files_discovered += 1
        if in_tests and not config.include_tests:
            continue
        files_scanned += 1
        resolved_fp = fpath.resolve()
        if resolved_fp in docs_by_path:
            raw_text = docs_by_path[resolved_fp].raw
        else:
            raw_text, _, enc_f = read_utf8_file(fpath, frel)
            findings.extend(enc_f)
            if raw_text is None:
                continue
        findings.extend(scan_secrets_and_private_paths(raw_text, frel))

    # Audit links & build navigation graph
    md_adj: dict[str, set[str]] = {}
    reach_adj: dict[str, set[str]] = {}
    for doc_path, doc in sorted(docs_by_path.items()):
        src_pkg = posix_rel(doc_path, skill_root)
        if src_pkg.startswith("tests/"):
            continue
        md_adj.setdefault(src_pkg, set())
        reach_adj.setdefault(src_pkg, set())

        for link in doc.links:
            path_part, has_hash, _ = link["target"].strip().partition("#")
            is_pure_same_anchor = (not path_part.strip()) and bool(has_hash)
            resolved_t, link_f = _check_link_target(
                doc,
                link["target"],
                link["line"],
                link["col"],
                is_skill_unit=True,
                unit_root=skill_root,
                scan_root=scan_root_res,
                mode=mode,
                docs_by_path=docs_by_path,
            )
            findings.extend(link_f)
            if resolved_t is not None and is_within(resolved_t, skill_root):
                dst_pkg = posix_rel(resolved_t, skill_root)
                if dst_pkg != src_pkg:
                    reach_adj[src_pkg].add(dst_pkg)
                    if not link["is_image"] and resolved_t.suffix.lower() in MARKDOWN_EXTS:
                        md_adj[src_pkg].add(dst_pkg)
                elif not is_pure_same_anchor and not link["is_image"] and resolved_t.suffix.lower() in MARKDOWN_EXTS:
                    # Explicit self-file link e.g. [x](SKILL.md) -> self-loop cycle
                    md_adj[src_pkg].add(dst_pkg)

        for node in sorted(content_nodes):
            if node.startswith(("scripts/", "assets/", "rules/")):
                if node in doc.raw or f"./{node}" in doc.raw:
                    reach_adj[src_pkg].add(node)

    # BFS reachability & depth from SKILL.md
    reachable: set[str] = set()
    depths: dict[str, int] = {}
    if "SKILL.md" in reach_adj:
        q: deque[tuple[str, int]] = deque([("SKILL.md", 0)])
        reachable.add("SKILL.md")
        depths["SKILL.md"] = 0
        while q:
            cur_node, d = q.popleft()
            for nxt in sorted(reach_adj.get(cur_node, ())):
                if nxt not in reachable:
                    reachable.add(nxt)
                    depths[nxt] = d + 1
                    q.append((nxt, d + 1))

    orphans = sorted(node for node in content_nodes if node not in reachable)
    for orphan in orphans:
        findings.append(
            Finding(
                rule_id="GRAPH-ORPHAN",
                severity="warning",
                category="graph",
                file=posix_rel(skill_root / orphan, scan_root_res),
                line=1,
                col=1,
                message=f"孤立文件：从 SKILL.md 无法到达 '{orphan}'",
                evidence=orphan,
                remediation="在 SKILL.md 的路由表或步骤中建立引用，或删除无用文件。",
            )
        )

    cycles = _find_cycles(md_adj, allow_self_loop=False)
    for cyc in cycles:
        cyc_str = " -> ".join(cyc)
        findings.append(
            Finding(
                rule_id="GRAPH-CYCLE",
                severity="warning",
                category="graph",
                file=posix_rel(skill_root / cyc[0], scan_root_res),
                line=1,
                col=1,
                message=f"包内 Markdown 导航图存在有向环：{cyc_str}",
                evidence=cyc_str,
                remediation="消除自环、回边或互链，保持 SKILL.md 单跳指向各参考文件。",
            )
        )

    deep_nodes = sorted(node for node in content_nodes if depths.get(node, 0) > 1)
    for dnode in deep_nodes:
        findings.append(
            Finding(
                rule_id="GRAPH-DEPTH",
                severity="info",
                category="graph",
                file=posix_rel(skill_root / dnode, scan_root_res),
                line=1,
                col=1,
                message=f"包内资源 '{dnode}' 距 SKILL.md 最短路径为 {depths[dnode]} 跳（建议 1 跳直达）",
                evidence=dnode,
                remediation="由 SKILL.md 直接引用该文件，避免链式多跳。",
            )
        )

    pkg_md_files = [
        doc for p, doc in sorted(docs_by_path.items()) if not posix_rel(p, skill_root).startswith("tests/")
    ]
    pkg_md_total = {
        "files": len(pkg_md_files),
        "lines": sum(d.metrics.lines for d in pkg_md_files),
        "utf8_bytes": sum(d.metrics.utf8_bytes for d in pkg_md_files),
        "non_ws_chars": sum(d.metrics.non_ws_chars for d in pkg_md_files),
    }

    unit_report = UnitReport(
        unit_type="skill",
        root=posix_rel(skill_root, scan_root_res),
        entry=entry_rel,
        name=skill_fm_dict.get("name") if isinstance(skill_fm_dict, dict) else None,
        metrics={
            "entry_total": asdict(entry_total_m),
            "entry_frontmatter": asdict(entry_fm_m),
            "entry_body": asdict(entry_body_m),
            "package_markdown_total": pkg_md_total,
            "files": [{"path": posix_rel(d.path, skill_root), **asdict(d.metrics)} for d in pkg_md_files],
        },
        graph={
            "entry": "SKILL.md",
            "reachable": sorted(reachable),
            "orphans": orphans,
            "cycles": cycles,
            "max_depth": max(depths.values()) if depths else 0,
            "deep_nodes": deep_nodes,
        },
    )
    return unit_report, findings, files_discovered, files_scanned


def audit_standalone_files(
    units: list[TargetUnit],
    scan_root: Path,
    mode: str,
    config: CheckConfig,
) -> tuple[list[UnitReport], list[Finding], int, int]:
    """Audit standalone instruction files with full boundary checks and transitive @import graph."""
    findings: list[Finding] = []
    reports: list[UnitReport] = []
    scan_root_res = scan_root.resolve(strict=True)

    docs_by_path: dict[Path, ParsedDoc] = {}
    files_discovered = 0
    files_scanned = 0

    for unit in units:
        files_discovered += 1
        safe, resolved_f, path_f = validate_path_within_boundary(
            unit.entry, scan_root_res, scan_root_res, in_skill=False
        )
        findings.extend(path_f)
        if not safe or resolved_f is None:
            continue

        frel = posix_rel(resolved_f, scan_root_res)
        files_scanned += 1
        doc, load_f = load_markdown_doc(resolved_f, frel)
        findings.extend(load_f)
        if doc is None:
            continue
        docs_by_path[doc.path] = doc

        is_skill_file = resolved_f.name == "SKILL.md"
        expected_dir = (
            resolved_f.parent.name
            if is_skill_file
            and (
                (resolved_f.parent / "references").is_dir()
                or (resolved_f.parent / "agents").is_dir()
                or os.path.islink(resolved_f.parent / "agents")
            )
            else None
        )
        skill_fm_dict, fm_f = _parse_doc_frontmatter(
            doc, is_skill_entry=is_skill_file, expected_dir_name=expected_dir
        )
        findings.extend(fm_f)

        # In file mode on SKILL.md, enforce openai.yaml sync when requested or applicable
        if is_skill_file:
            disable_model = bool(
                isinstance(skill_fm_dict, dict)
                and skill_fm_dict.get("disable-model-invocation") is True
            )
            has_agents = (resolved_f.parent / "agents").exists() or os.path.islink(
                resolved_f.parent / "agents"
            )
            if config.require_openai_yaml or disable_model or has_agents:
                findings.extend(
                    check_openai_yaml(resolved_f.parent, scan_root_res, skill_fm_dict, config)
                )

        body_m = measure_text(doc.body)
        fm_m = measure_text(doc.fm_text or "")
        findings.extend(_check_entry_budgets(frel, resolved_f.name, doc.metrics, body_m, config))
        findings.extend(scan_secrets_and_private_paths(doc.raw, frel))

        reports.append(
            UnitReport(
                unit_type="file",
                root=posix_rel(resolved_f.parent, scan_root_res),
                entry=frel,
                name=skill_fm_dict.get("name") if isinstance(skill_fm_dict, dict) else None,
                metrics={
                    "entry_total": asdict(doc.metrics),
                    "entry_frontmatter": asdict(fm_m),
                    "entry_body": asdict(body_m),
                    "files": [{"path": frel, **asdict(doc.metrics)}],
                },
                graph=None,
            )
        )

    # Validate Markdown links on initial docs
    for doc_path, doc in sorted(docs_by_path.items()):
        is_skill_file = doc_path.name == "SKILL.md"
        for link in doc.links:
            _, link_f = _check_link_target(
                doc,
                link["target"],
                link["line"],
                link["col"],
                is_skill_unit=is_skill_file,
                unit_root=doc_path.parent,
                scan_root=scan_root_res,
                mode=mode,
                docs_by_path=docs_by_path,
            )
            findings.extend(link_f)

    # Full transitive BFS traversal of @import graph (catches self-imports & N-hop cycles)
    import_adj: dict[str, set[str]] = {}
    visited_import_paths: set[Path] = set()
    queue: deque[ParsedDoc] = deque(sorted(docs_by_path.values(), key=lambda d: d.relpath))
    for d in queue:
        visited_import_paths.add(d.path)

    while queue:
        cur_doc = queue.popleft()
        src_rel = cur_doc.relpath
        import_adj.setdefault(src_rel, set())
        for imp in cur_doc.imports:
            resolved_imp, imp_f = _check_link_target(
                cur_doc,
                imp["target"],
                imp["line"],
                imp["col"],
                is_skill_unit=False,
                unit_root=cur_doc.path.parent,
                scan_root=scan_root_res,
                mode=mode,
                docs_by_path=docs_by_path,
                is_import=True,
            )
            findings.extend(imp_f)
            if resolved_imp is None or not is_within(resolved_imp, scan_root_res):
                continue
            dst_rel = posix_rel(resolved_imp, scan_root_res)
            import_adj[src_rel].add(dst_rel)
            if resolved_imp not in visited_import_paths and resolved_imp.suffix.lower() in MARKDOWN_EXTS:
                visited_import_paths.add(resolved_imp)
                next_doc, next_f = load_markdown_doc(resolved_imp, dst_rel)
                findings.extend(next_f)
                if next_doc is not None:
                    docs_by_path[resolved_imp] = next_doc
                    queue.append(next_doc)

    for cyc in _find_cycles(import_adj, allow_self_loop=False):
        cyc_str = " -> ".join(cyc)
        findings.append(
            Finding(
                rule_id="GRAPH-IMPORT-CYCLE",
                severity="error",
                category="graph",
                file=cyc[0],
                line=1,
                col=1,
                message=f"@import 指令导入链存在有向环：{cyc_str}",
                evidence=cyc_str,
                remediation="消除自导入或相互 @import，保留单一方向正本引用。",
            )
        )

    return reports, findings, files_discovered, files_scanned


# =============================================================================
# 8. CLI & Renderer
# =============================================================================


def compute_exit_code(findings: Sequence[Finding], *, strict: bool) -> int:
    if any(f.severity == "security" for f in findings):
        return EXIT_SECURITY
    if any(f.severity == "syntax" for f in findings):
        return EXIT_USAGE_OR_SYNTAX
    if any(f.severity == "error" for f in findings):
        return EXIT_VIOLATION
    if strict and any(f.severity == "warning" for f in findings):
        return EXIT_VIOLATION
    return EXIT_PASS


def _dedupe_findings(findings: list[Finding]) -> list[Finding]:
    seen: set[tuple[str, str, str, int, int, str]] = set()
    out: list[Finding] = []
    for f in findings:
        key = (f.rule_id, f.severity, f.file, f.line, f.col, f.message)
        if key not in seen:
            seen.add(key)
            out.append(f)
    return out


def run_check(config: CheckConfig) -> LintReport:
    mode, scan_root, units, disc_findings = discover_targets(config.target, config.mode)
    all_findings: list[Finding] = list(disc_findings)
    unit_reports: list[UnitReport] = []
    files_discovered = 0
    files_scanned = 0

    if not units and not any(f.severity == "security" for f in all_findings):
        raise ValueError("TARGET-EMPTY: 未在目标目录中发现任何技能包（SKILL.md）或指令文件（AGENTS.md / CLAUDE.md）")

    skill_units = [u for u in units if u.unit_type == "skill"]
    file_units = [u for u in units if u.unit_type == "file"]

    for su in skill_units:
        urep, uf, fdisc, fscan = audit_skill_unit(su, scan_root, mode, config)
        unit_reports.append(urep)
        all_findings.extend(uf)
        files_discovered += fdisc
        files_scanned += fscan

    if file_units:
        freps, ff, fdisc, fscan = audit_standalone_files(file_units, scan_root, mode, config)
        unit_reports.extend(freps)
        all_findings.extend(ff)
        files_discovered += fdisc
        files_scanned += fscan

    if config.ignore_rules:
        all_findings = [
            f
            for f in all_findings
            if f.rule_id.startswith("SEC-") or f.rule_id not in config.ignore_rules
        ]

    # Globally sanitize every Finding field BEFORE deduplication and rendering
    sanitized_findings = [
        Finding(
            rule_id=f.rule_id,
            severity=f.severity,
            category=f.category,
            file=sanitize_text(f.file),
            line=f.line,
            col=f.col,
            message=sanitize_text(f.message),
            evidence=sanitize_text(f.evidence),
            remediation=sanitize_text(f.remediation),
        )
        for f in all_findings
    ]
    sanitized_findings = _dedupe_findings(sanitized_findings)
    sanitized_findings.sort(
        key=lambda f: (SEVERITY_ORDER.get(f.severity, 99), f.file, f.line, f.col, f.rule_id)
    )

    counts = {sev: 0 for sev in ("security", "syntax", "error", "warning", "info")}
    for f in sanitized_findings:
        if f.severity in counts:
            counts[f.severity] += 1

    exit_code = compute_exit_code(sanitized_findings, strict=config.strict)
    status = "PASS" if exit_code == EXIT_PASS else "FAIL"
    display_target = sanitize_text(
        config.target.name if config.target.is_absolute() else config.target.as_posix()
    )

    coverage_note: str | None = None
    if mode == "file":
        if any(Path(u.entry).name == "SKILL.md" for u in unit_reports):
            coverage_note = "单文件模式：仅核验目标 SKILL.md，未验证技能包导航图与孤立文件（审整包请传技能目录）。"
        else:
            coverage_note = "单文件模式：仅核验目标文件及同边界导入链，未扫描全仓其他指令。"

    summary_payload: dict[str, Any] = {
        "targets_scanned": len(unit_reports),
        "files_discovered": files_discovered,
        "files_scanned": files_scanned,
        "strict": config.strict,
        "include_tests": config.include_tests,
        "ignored_rules": sorted(config.ignore_rules),
        "counts": counts,
    }
    if coverage_note is not None:
        summary_payload["coverage_note"] = coverage_note

    return LintReport(
        schema_version=SCHEMA_VERSION,
        tool=TOOL_NAME,
        tool_version=TOOL_VERSION,
        mode=mode,
        target=display_target,
        exit_code=exit_code,
        status=status,
        summary=summary_payload,
        units=sanitize_value([asdict(u) for u in unit_reports]),
        findings=sanitize_value([asdict(f) for f in sanitized_findings]),
    )


def render_json(report: LintReport) -> str:
    return json.dumps(asdict(report), ensure_ascii=False, indent=2)


def render_markdown(report: LintReport) -> str:
    counts = report.summary["counts"]
    f_disc = report.summary.get("files_discovered", report.summary["files_scanned"])
    f_scan = report.summary["files_scanned"]
    ignored = report.summary.get("ignored_rules") or []
    coverage_note = report.summary.get("coverage_note")
    lines: list[str] = [
        f"# L0 静态校验报告（{report.status} · Exit {report.exit_code}）",
        "",
        f"- **目标**：`{report.target}`（模式：`{report.mode}`）",
        f"- **覆盖**：{report.summary['targets_scanned']} 个单元 / 发现 {f_disc} 个文件 / 扫描 {f_scan} 个文件",
        (
            f"- **统计**：security={counts['security']} · syntax={counts['syntax']} · "
            f"error={counts['error']} · warning={counts['warning']} · info={counts['info']}"
        ),
    ]
    if ignored:
        lines.append(
            f"- **已忽略规则**：`{', '.join(ignored)}`（存在豁免规则，不可宣称全项无豁免通过）"
        )
    if coverage_note:
        lines.append(f"- **范围说明**：{coverage_note}")
    lines.append("")

    if report.findings:
        lines.append("## 发现项")
        lines.append("")
        for f in report.findings:
            ev = f" · 证据：`{f['evidence']}`" if f.get("evidence") else ""
            rem = f" · 建议：{f['remediation']}" if f.get("remediation") else ""
            lines.append(
                f"- **[{f['severity'].upper()}] `{f['rule_id']}`** `{f['file']}:{f['line']}:{f['col']}` — "
                f"{f['message']}{ev}{rem}"
            )
        lines.append("")

    if report.units:
        lines.append("## 体量与导航摘要")
        lines.append("")
        lines.append("| 单元 | 入口 | 行数 | UTF-8 字节 | 非空白字符 | 孤立/环/最大深度 |")
        lines.append("|---|---|---:|---:|---:|---|")
        for u in report.units:
            et = u["metrics"].get("entry_total", {})
            g = u.get("graph")
            g_str = (
                f"{len(g['orphans'])} / {len(g['cycles'])} / {g['max_depth']}"
                if g is not None
                else "—"
            )
            lines.append(
                f"| `{u['root']}` ({u['unit_type']}) | `{u['entry']}` | "
                f"{et.get('lines', 0)} | {et.get('utf8_bytes', 0)} | "
                f"{et.get('non_ws_chars', 0)} | {g_str} |"
            )
        lines.append("")

    if not report.findings:
        if ignored:
            lines.append("已覆盖且未忽略的静态检查项均未发现问题（存在已忽略规则，且 PASS 不替代宿主加载与人工语义核查）。")
        else:
            lines.append("已覆盖的静态检查项均未发现问题（PASS 不替代宿主加载与人工语义核查）。")
        lines.append("")
    else:
        lines.append("> 边界说明：本报告仅覆盖已扫描文件的静态规则，不替代宿主实际加载、触发精度与人工语义核查。")
        lines.append("")

    return "\n".join(lines)


class _SafeArgumentParser(argparse.ArgumentParser):
    """ArgumentParser with allow_abbrev=False and globally sanitized error messages."""

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        kwargs.setdefault("allow_abbrev", False)
        super().__init__(*args, **kwargs)
        self.last_error_message: str | None = None

    def error(self, message: str) -> None:
        clean_msg = sanitize_text(message)
        self.last_error_message = clean_msg
        self.print_usage(sys.stderr)
        sys.stderr.write(f"{self.prog}: error: {clean_msg}\n")
        raise SystemExit(EXIT_USAGE_OR_SYNTAX)


def build_parser() -> argparse.ArgumentParser:
    parser = _SafeArgumentParser(
        prog="check_instructions.py",
        description="Read-only L0 static checker for AGENTS.md, CLAUDE.md, and SKILL.md packages.",
        allow_abbrev=False,
    )
    parser.add_argument(
        "target",
        nargs="?",
        help="目标路径（技能目录、单个指令文件或仓库根目录）；也可使用 --path 指定。",
    )
    parser.add_argument("--path", dest="path_opt", help="目标路径（与位置参数二选一）。")
    parser.add_argument(
        "--mode",
        choices=("auto", "skill", "file", "repo"),
        default="auto",
        help="扫描模式（默认 auto）。",
    )
    parser.add_argument(
        "--format",
        dest="output_format",
        choices=("md", "json"),
        default="md",
        help="输出格式：md 或 json（默认 md）。",
    )
    parser.add_argument("--strict", action="store_true", help="将 warning 级别问题提升为失败（返回退出码 1）。")
    parser.add_argument("--require-openai-yaml", action="store_true", help="将缺失 agents/openai.yaml 提升为 error。")
    parser.add_argument("--max-lines", type=int, default=None, help="入口指令文件硬行数上限（正整数）。")
    parser.add_argument("--max-bytes", type=int, default=None, help="入口指令文件硬 UTF-8 字节上限（正整数）。")
    parser.add_argument("--max-non-ws-chars", type=int, default=None, help="入口指令文件硬非空白字符上限（正整数）。")
    parser.add_argument("--include-tests", action="store_true", help="将技能包内 tests/ 目录一并纳入凭据与私密路径扫描。")
    parser.add_argument(
        "--ignore-rule",
        action="append",
        default=[],
        help="静默指定规则 ID（可重复；安全硬锁：禁止忽略 SEC-* 规则）。",
    )
    return parser


def _detect_requested_format(argv: Sequence[str] | None) -> str:
    tokens = list(sys.argv[1:] if argv is None else argv)
    for idx, tok in enumerate(tokens):
        if tok == "--format" and idx + 1 < len(tokens):
            if tokens[idx + 1] == "json":
                return "json"
        elif tok == "--format=json":
            return "json"
    return "md"


def _build_error_json(
    msg: str,
    *,
    error_code: str = "CLI-ERROR",
    mode: str = "auto",
    target: str = "",
) -> str:
    clean_msg = sanitize_text(msg)
    clean_target = sanitize_text(target)
    payload = {
        "schema_version": SCHEMA_VERSION,
        "tool": TOOL_NAME,
        "tool_version": TOOL_VERSION,
        "mode": mode,
        "target": clean_target,
        "exit_code": EXIT_USAGE_OR_SYNTAX,
        "status": "FAIL",
        "error": {
            "code": error_code,
            "message": clean_msg,
        },
        "summary": {
            "targets_scanned": 0,
            "files_discovered": 0,
            "files_scanned": 0,
            "strict": False,
            "include_tests": False,
            "ignored_rules": [],
            "counts": {sev: 0 for sev in ("security", "syntax", "error", "warning", "info")},
        },
        "units": [],
        "findings": [],
    }
    return json.dumps(payload, ensure_ascii=False, indent=2)


def _err(
    msg: str,
    *,
    output_format: str = "md",
    error_code: str = "CLI-ERROR",
    mode: str = "auto",
    target: str = "",
    write_stderr: bool = True,
) -> int:
    clean_msg = sanitize_text(msg)
    if write_stderr:
        print(clean_msg, file=sys.stderr)
    if output_format == "json":
        print(_build_error_json(clean_msg, error_code=error_code, mode=mode, target=target))
    return EXIT_USAGE_OR_SYNTAX


def main(argv: Sequence[str] | None = None) -> int:
    requested_format = _detect_requested_format(argv)
    parser = build_parser()
    try:
        ns = parser.parse_args(argv)
    except SystemExit as exc:
        code = exc.code if isinstance(exc.code, int) else EXIT_USAGE_OR_SYNTAX
        if code == 0:
            return EXIT_PASS
        err_msg = getattr(parser, "last_error_message", None) or "CLI 参数解析失败。"
        return _err(
            err_msg,
            output_format=requested_format,
            error_code="CLI-ARGUMENT-ERROR",
            write_stderr=False,
        )

    out_fmt = ns.output_format

    if ns.target and ns.path_opt:
        return _err("错误：位置参数 target 与 --path 不能同时指定。", output_format=out_fmt, mode=ns.mode)
    raw_target = ns.path_opt or ns.target
    if not raw_target:
        return _err("错误：必须提供目标路径（位置参数或 --path）。", output_format=out_fmt, mode=ns.mode)

    display_target = Path(raw_target).name if Path(raw_target).is_absolute() else raw_target

    for flag, val in (
        ("--max-lines", ns.max_lines),
        ("--max-bytes", ns.max_bytes),
        ("--max-non-ws-chars", ns.max_non_ws_chars),
    ):
        if val is not None and val <= 0:
            return _err(
                f"错误：{flag} 必须为正整数。",
                output_format=out_fmt,
                mode=ns.mode,
                target=display_target,
            )

    ignore_rules: set[str] = set()
    for rid in ns.ignore_rule:
        clean_rid = rid.strip().upper()
        if clean_rid.startswith("SEC-"):
            return _err(
                f"错误：安全规则 '{clean_rid}' 不可通过 --ignore-rule 忽略。",
                output_format=out_fmt,
                error_code="CLI-FORBIDDEN-IGNORE",
                mode=ns.mode,
                target=display_target,
            )
        if clean_rid:
            ignore_rules.add(clean_rid)

    target_path = Path(raw_target)
    if not target_path.exists() and not os.path.islink(target_path):
        return _err(
            f"错误：目标路径不存在：{raw_target}",
            output_format=out_fmt,
            error_code="TARGET-NOT-FOUND",
            mode=ns.mode,
            target=display_target,
        )

    config = CheckConfig(
        target=target_path,
        mode=ns.mode,
        output_format=out_fmt,
        strict=ns.strict,
        require_openai_yaml=ns.require_openai_yaml,
        max_lines=ns.max_lines,
        max_bytes=ns.max_bytes,
        max_non_ws_chars=ns.max_non_ws_chars,
        include_tests=ns.include_tests,
        ignore_rules=frozenset(ignore_rules),
    )

    try:
        report = run_check(config)
    except ValueError as exc:
        err_code = "TARGET-EMPTY" if str(exc).startswith("TARGET-EMPTY") else "CLI-VALUE-ERROR"
        return _err(
            f"错误：{exc}",
            output_format=out_fmt,
            error_code=err_code,
            mode=ns.mode,
            target=display_target,
        )
    except OSError as exc:
        return _err(
            f"错误：读取目标失败：{exc}",
            output_format=out_fmt,
            error_code="TARGET-READ-ERROR",
            mode=ns.mode,
            target=display_target,
        )

    if config.output_format == "json":
        print(render_json(report))
    else:
        print(render_markdown(report))
    return report.exit_code


if __name__ == "__main__":
    raise SystemExit(main())
