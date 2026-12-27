#!/usr/bin/env python3
"""Offline, read-only L0 delivery gate and package catalog checker for skills/research.

Zero third-party dependencies (Python 3.11+ standard library only).
No network modules, no subprocess calls, and strictly zero disk writes.
"""

from __future__ import annotations

import argparse
from dataclasses import asdict, dataclass
import datetime
import json
import os
from pathlib import Path
import re
import sys
from typing import Any
from urllib.parse import SplitResult, parse_qsl, urlencode, urlsplit, urlunsplit

TOOL_NAME = "report_guard"
TOOL_VERSION = "1.1.0"
SCHEMA_VERSION = 1
MAX_FILE_BYTES = 16 * 1024 * 1024
MAX_SYMLINK_HOPS = 40
MAX_RANGE_EXPANSION = 50

COMMANDS = ("report", "catalog")

# Safe placeholder tokens exempted from credential detection.
PLACEHOLDER_SECRET_WORDS = frozenset(
    {
        "placeholder",
        "redacted",
        "example",
        "sample",
        "dummy",
        "fake",
        "test",
        "testing",
        "changeme",
        "your_api_key",
        "your-api-key",
        "your_token",
        "your-token",
        "your_secret",
        "your-secret",
        "hidden",
        "none",
        "null",
        "empty",
        "tbd",
        "todo",
        "xxxx",
        "xxxxxxxx",
    }
)

PLACEHOLDER_USERNAMES = frozenset(
    {
        "user",
        "username",
        "yourname",
        "your-user",
        "your_user",
        "alice",
        "bob",
        "example",
        "runner",
        "ubuntu",
        "dev",
        "admin",
        "root",
        "ci",
        "test",
        "guest",
        "me",
        "name",
        "real",
    }
)

# Security regex patterns (applied on raw full text, including code blocks).
RE_PRIVATE_KEY = re.compile(
    r"-----BEGIN (?:RSA |EC |DSA |OPENSSH |PGP )?PRIVATE KEY-----"
)
RE_KNOWN_TOKEN = re.compile(
    r"(?<![A-Za-z0-9_])(?:"
    r"ghp_[A-Za-z0-9]{20,}"
    r"|github_pat_[A-Za-z0-9_]{20,}"
    r"|sk-(?:proj-|live-|test-)?[A-Za-z0-9_-]{20,}"
    r"|hf_[A-Za-z0-9]{20,}"
    r"|AKIA[0-9A-Z]{16}"
    r"|xox[baprs]-[A-Za-z0-9-]{12,}"
    r"|AIza[0-9A-Za-z_-]{35}"
    r")(?![A-Za-z0-9_])"
)
RE_BEARER_TOKEN = re.compile(
    r"(?<![A-Za-z0-9_])Bearer\s+([A-Za-z0-9._~+/=-]{16,})(?![A-Za-z0-9_])",
    re.IGNORECASE,
)
RE_CRED_URL = re.compile(
    r"(?<![A-Za-z0-9_])https?://([^/\s:@]{1,64}):([^/\s@]{3,128})@([A-Za-z0-9.-]+)"
)
# Supports both unquoted (`password=val`) and JSON/quoted (`"password": "val"`) keys.
# RHS env lookups are captured cleanly so trailing comments (`# os.getenv`) never exempt secrets.
RE_SECRET_ASSIGN = re.compile(
    r"""(?<![A-Za-z0-9_])(?P<key>["']?(?:api[_-]?key|access[_-]?token|auth[_-]?token|"""
    r"""secret[_-]?key|client[_-]?secret|password|passwd)["']?)\s*[:=]\s*"""
    r"""(?P<rhs>(?:os\.getenv\([^)]*\)|os\.environ(?:\.get)?\([^)]*\)|"""
    r"""process\.env\.[A-Za-z0-9_]+|ENV\[[^\]]+\]|"""
    r"""["'][^"'\n]{6,}["']|[^\s'",;)`#{}|\[\]]{6,}))""",
    re.IGNORECASE,
)
RE_RHS_ENV_LOOKUP = re.compile(
    r"^(?:os\.getenv\(|os\.environ(?:\.get)?\(|process\.env\.|ENV\[|\$)",
    re.IGNORECASE,
)
# Supports ASCII and Unicode user directory segments, including inside file:// URLs or {{...}}.
RE_UNIX_HOME_PATH = re.compile(
    r"(?<![A-Za-z0-9_])/(Users|home)/([^/\s'\"`<>()\[\]{}|;,\\]+)/"
)
RE_WIN_HOME_PATH = re.compile(
    r"(?<![A-Za-z0-9_])[A-Za-z]:\\Users\\([^\\\s'\"`<>()\[\]{}|;,/]+)\\"
)

# Markdown link, autolink, and citation patterns (applied on masked text).
RE_AUTOLINK = re.compile(
    r"<((?:https?|file|javascript|data):[^<>\s]+)>", re.IGNORECASE
)
RE_BARE_URL = re.compile(r"(?<![(\[<])https?://[^\s<>)\]]+")
RE_REF_DEF = re.compile(r"^\s*\[(S\d+|SRC-\d+)\]:\s*(\S+)(.*)$")
RE_LIST_DEF = re.compile(
    r"^\s*[-*+]\s+(?:\[(S\d+|SRC-\d+)\]|(S\d+|SRC-\d+))(?=\s|$|[:：])"
)
_CITE_ATOM = r"(?:S\d+(?:\s*[-–]\s*S\d+)?|SRC-\d+(?:\s*[-–]\s*SRC-\d+)?)"
RE_BRACKET_CITE = re.compile(
    rf"\[({_CITE_ATOM}(?:\s*[,;]\s*{_CITE_ATOM})*)\](?!\s*[\(:])"
)
RE_CITE_ATOM_PARSE = re.compile(
    r"(S)(\d+)(?:\s*[-–]\s*S(\d+))?|(SRC-)(\d+)(?:\s*[-–]\s*SRC-(\d+))?"
)
# ASCII boundaries so Chinese-adjacent tokens like "参见SRC-999条" are detected.
RE_SRC_ID = re.compile(r"(?<![A-Za-z0-9_])SRC-(\d+)(?![A-Za-z0-9_])")
RE_TIER_ASCII = re.compile(r"(?<![A-Za-z0-9_])(T[1-4])(?![A-Za-z0-9_])", re.IGNORECASE)

PLACEHOLDER_HOSTS = frozenset(
    {
        "example.com",
        "example.org",
        "example.net",
        "example.invalid",
        "localhost",
        "127.0.0.1",
        "0.0.0.0",
    }
)
RE_TEMPLATE_RESIDUE = re.compile(
    r"\[(?:TBD|TODO|INSERT(?:\s+[^\]]+)?)\]"
    r"|\{\{[^{}\n]{1,64}\}\}"
    r"|<<[^<>\n]{1,64}>>"
    r"|〈[^〉\n]{1,120}〉"
)
RE_UNSAFE_SCHEME = re.compile(r"^(?:file|javascript|data):", re.IGNORECASE)
RE_FAKE_DOI = re.compile(r"(?:^|/)10\.1234/", re.IGNORECASE)
RE_PLACEHOLDER_URL_TEXT = re.compile(
    r"^(?:https?://\.\.\.|tbd|todo|url_here|<url>)$", re.IGNORECASE
)

VALID_HEALTH_STATES = frozenset(
    {
        "ok",
        "not-found",
        "skipped",
        "unavailable",
        "cached",
        "partial",
        "正常",
        "已应答",
        "未命中",
        "跳过",
        "不可用",
        "缓存",
        "部分",
    }
)

RE_VERIFIED_WORD = re.compile(r"^(?:verified|已验证)$", re.IGNORECASE)
RE_CONFLICT_TAG = re.compile(r"\[unverified\]|待证|推断", re.IGNORECASE)
RE_PREPRINT_DOMAIN = re.compile(
    r"(?<![A-Za-z0-9_])(?:arxiv\.org|biorxiv\.org|medrxiv\.org)(?![A-Za-z0-9_])",
    re.IGNORECASE,
)
RE_PREPRINT_STATUS = re.compile(
    r"preprint|vor|正式版|已发表|预印本|未核出版态", re.IGNORECASE
)
RE_UNCITED_EXEMPT = re.compile(
    r"(?<![A-Za-z0-9_])(?:excluded|background|skipped)(?![A-Za-z0-9_])|排除|背景|跳过|未读全文",
    re.IGNORECASE,
)
RE_EXPLICIT_MANY_TO_ONE = re.compile(
    r"(?<![A-Za-z0-9_])\*?many[_-]?to[_-]?one(?:[_-]?mapping)?\*?\s*[:=：]\s*(?:true|yes|1)\b",
    re.IGNORECASE,
)
RE_CLITE_DECL = re.compile(r"C-Lite|快速范围调研", re.IGNORECASE)


class _CliUsageError(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


class _GuardArgumentParser(argparse.ArgumentParser):
    def __init__(self, *args: Any, **kwargs: Any) -> None:
        kwargs.setdefault("allow_abbrev", False)
        super().__init__(*args, **kwargs)

    def error(self, message: str) -> None:
        raise _CliUsageError("CLI_ARGUMENT_ERROR", sanitize_text(message))


@dataclass
class Finding:
    rule_id: str
    severity: str  # security | syntax | error | warning | info
    category: str
    file: str
    line: int
    col: int
    message: str
    evidence: str
    remediation: str


def _is_placeholder_secret(val: str) -> bool:
    low = val.strip().lower().strip("<>\"'()[]{}")
    if not low or len(low) < 6:
        return True
    if low in PLACEHOLDER_SECRET_WORDS:
        return True
    if any(
        w in low
        for w in (
            "placeholder",
            "redacted",
            "example",
            "your_",
            "your-",
            "dummy",
            "fake",
            "sample",
            "hidden",
        )
    ):
        return True
    if set(low) <= {"*", "x", ".", "-", "_"}:
        return True
    return False


def _is_placeholder_username(uname: str) -> bool:
    u = uname.strip()
    if not u:
        return True
    if u.startswith("<") and u.endswith(">"):
        return True
    if u.lower() in PLACEHOLDER_USERNAMES:
        return True
    if u == "[redacted]":
        return True
    return False


def sanitize_text(text: str) -> str:
    """Globally redact credentials and private user paths before any output or truncation."""
    out = RE_PRIVATE_KEY.sub("[redacted-key]", text)
    out = RE_KNOWN_TOKEN.sub("[redacted]", out)
    out = RE_BEARER_TOKEN.sub(
        lambda m: m.group(0)
        if _is_placeholder_secret(m.group(1))
        else "Bearer [redacted]",
        out,
    )
    out = RE_CRED_URL.sub(
        lambda m: m.group(0)
        if _is_placeholder_secret(m.group(2))
        else f"https://[redacted]@{m.group(3)}",
        out,
    )

    def _redact_assign(m: re.Match[str]) -> str:
        rhs = m.group("rhs").strip()
        if RE_RHS_ENV_LOOKUP.match(rhs):
            return m.group(0)
        val = rhs.strip("\"'")
        if len(val) < 8 or _is_placeholder_secret(val):
            return m.group(0)
        return f"{m.group('key')}=[redacted]"

    out = RE_SECRET_ASSIGN.sub(_redact_assign, out)
    out = RE_UNIX_HOME_PATH.sub(
        lambda m: m.group(0)
        if _is_placeholder_username(m.group(2))
        else f"/{m.group(1)}/[redacted]/",
        out,
    )
    out = RE_WIN_HOME_PATH.sub(
        lambda m: m.group(0)
        if _is_placeholder_username(m.group(1))
        else r"C:\Users\[redacted]" + "\\",
        out,
    )
    return out


def _safe_urlsplit(url: str) -> SplitResult | None:
    try:
        return urlsplit(url.strip())
    except ValueError:
        return None


def _iter_md_links(line: str) -> list[tuple[int, str, str]]:
    """Extract Markdown links `[text](url)` supporting balanced nested `[...]` in text."""
    results: list[tuple[int, str, str]] = []
    n = len(line)
    i = 0
    while i < n:
        if line[i] == "[":
            depth = 1
            j = i + 1
            while j < n and depth > 0:
                if line[j] == "\\" and j + 1 < n:
                    j += 2
                    continue
                if line[j] == "[":
                    depth += 1
                elif line[j] == "]":
                    depth -= 1
                j += 1
            if depth == 0 and j < n and line[j] == "(":
                # Parse destination until matching ')'
                k = j + 1
                pdepth = 1
                while k < n and pdepth > 0:
                    if line[k] == "\\" and k + 1 < n:
                        k += 2
                        continue
                    if line[k] == "(":
                        pdepth += 1
                    elif line[k] == ")":
                        pdepth -= 1
                    k += 1
                if pdepth == 0:
                    link_text = line[i + 1 : j - 1]
                    raw_dest = line[j + 1 : k - 1].strip()
                    # Strip optional title after whitespace if destination is not angle-bracketed
                    if raw_dest.startswith("<") and ">" in raw_dest:
                        dest = raw_dest[1 : raw_dest.index(">")].strip()
                    else:
                        dest = raw_dest.split()[0] if raw_dest else ""
                    results.append((j + 2, link_text, dest))
                    i = k
                    continue
        i += 1
    return results


def _strip_md_links_and_autolinks(line: str) -> str:
    """Blank out `[text](url)` and `<url>` spans so bare-URL scan does not double-count."""
    chars = list(line)
    n = len(chars)
    i = 0
    while i < n:
        if chars[i] == "[":
            depth = 1
            j = i + 1
            while j < n and depth > 0:
                if chars[j] == "\\" and j + 1 < n:
                    j += 2
                    continue
                if chars[j] == "[":
                    depth += 1
                elif chars[j] == "]":
                    depth -= 1
                j += 1
            if depth == 0 and j < n and chars[j] == "(":
                k = j + 1
                pdepth = 1
                while k < n and pdepth > 0:
                    if chars[k] == "\\" and k + 1 < n:
                        k += 2
                        continue
                    if chars[k] == "(":
                        pdepth += 1
                    elif chars[k] == ")":
                        pdepth -= 1
                    k += 1
                if pdepth == 0:
                    for p in range(i, k):
                        chars[p] = " "
                    i = k
                    continue
        i += 1
    out = "".join(chars)
    out = RE_AUTOLINK.sub(lambda m: " " * len(m.group(0)), out)
    return out


def _detect_format_from_argv(argv: list[str]) -> str:
    for i, tok in enumerate(argv):
        if tok == "--format" and i + 1 < len(argv) and argv[i + 1] == "json":
            return "json"
        if tok == "--format=json":
            return "json"
    return "md"


def _detect_command_from_argv(argv: list[str]) -> str | None:
    for tok in argv:
        if tok in COMMANDS:
            return tok
    return None


def _check_symlink_safety(
    path: Path, boundary_root: Path, rel_label: str
) -> list[Finding]:
    """Trace symlink chain hop-by-hop without escaping boundary_root or looping."""
    findings: list[Finding] = []
    cur = path
    seen: set[Path] = set()
    hops = 0
    while cur.is_symlink():
        try:
            cur_canon = cur.parent.resolve(strict=False) / cur.name
        except OSError:
            cur_canon = cur
        hops += 1
        if hops > MAX_SYMLINK_HOPS or cur_canon in seen:
            findings.append(
                Finding(
                    rule_id="SEC-SYMLINK-LOOP",
                    severity="security",
                    category="security",
                    file=rel_label,
                    line=1,
                    col=1,
                    message="检测到符号链接成环，已拒绝继续读取。",
                    evidence=rel_label,
                    remediation="移除循环符号链接并使用真实文件。",
                )
            )
            return findings
        seen.add(cur_canon)
        try:
            raw_target = os.readlink(cur)
        except OSError:
            findings.append(
                Finding(
                    rule_id="SEC-SYMLINK-ESCAPE",
                    severity="security",
                    category="security",
                    file=rel_label,
                    line=1,
                    col=1,
                    message="无法安全解析符号链接目标。",
                    evidence=rel_label,
                    remediation="使用位于目标边界内的普通文件。",
                )
            )
            return findings
        nxt = Path(raw_target)
        if not nxt.is_absolute():
            nxt = cur_canon.parent / nxt
        norm_nxt = Path(os.path.normpath(str(nxt)))
        try:
            norm_canon = norm_nxt.parent.resolve(strict=False) / norm_nxt.name
        except OSError:
            norm_canon = norm_nxt
        try:
            norm_canon.relative_to(boundary_root)
        except ValueError:
            findings.append(
                Finding(
                    rule_id="SEC-SYMLINK-ESCAPE",
                    severity="security",
                    category="security",
                    file=rel_label,
                    line=1,
                    col=1,
                    message="符号链接指向扫描边界之外，已阻断读取。",
                    evidence=rel_label,
                    remediation="移除越界符号链接，仅引用扫描目录内的真实文件。",
                )
            )
            return findings
        cur = norm_canon

    try:
        resolved = path.resolve(strict=False)
        resolved.relative_to(boundary_root)
    except OSError:
        findings.append(
            Finding(
                rule_id="SEC-SYMLINK-LOOP",
                severity="security",
                category="security",
                file=rel_label,
                line=1,
                col=1,
                message="路径解析检测到符号链接成环。",
                evidence=rel_label,
                remediation="修复循环符号链接。",
            )
        )
    except ValueError:
        findings.append(
            Finding(
                rule_id="SEC-SYMLINK-ESCAPE",
                severity="security",
                category="security",
                file=rel_label,
                line=1,
                col=1,
                message="解析后的真实路径越出允许扫描边界。",
                evidence=rel_label,
                remediation="仅检查位于合法目录边界内的文件。",
            )
        )
    return findings


def _read_text_safe(
    path: Path, rel_label: str
) -> tuple[str | None, list[Finding]]:
    findings: list[Finding] = []
    try:
        size = path.stat().st_size
    except OSError as exc:
        findings.append(
            Finding(
                rule_id="ENC-INVALID-UTF8",
                severity="syntax",
                category="encoding",
                file=rel_label,
                line=1,
                col=1,
                message=f"无法读取目标文件：{sanitize_text(str(exc))}",
                evidence=sanitize_text(rel_label),
                remediation="确认路径存在且具有只读权限。",
            )
        )
        return None, findings

    if size > MAX_FILE_BYTES:
        findings.append(
            Finding(
                rule_id="ENC-TOO-LARGE",
                severity="syntax",
                category="encoding",
                file=rel_label,
                line=1,
                col=1,
                message=f"文件体积超过 {MAX_FILE_BYTES} 字节安全上限。",
                evidence=f"{size} bytes",
                remediation="拆分过大文件或确认未误传二进制归档。",
            )
        )
        return None, findings

    try:
        raw = path.read_bytes()
    except OSError as exc:
        findings.append(
            Finding(
                rule_id="ENC-INVALID-UTF8",
                severity="syntax",
                category="encoding",
                file=rel_label,
                line=1,
                col=1,
                message=f"读取文件失败：{sanitize_text(str(exc))}",
                evidence=sanitize_text(rel_label),
                remediation="确认文件可读。",
            )
        )
        return None, findings

    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        findings.append(
            Finding(
                rule_id="ENC-INVALID-UTF8",
                severity="syntax",
                category="encoding",
                file=rel_label,
                line=1,
                col=1,
                message="目标文件不是合法 UTF-8 编码。",
                evidence=sanitize_text(rel_label),
                remediation="将报告转换为 UTF-8 编码文本后重试。",
            )
        )
        return None, findings

    if text.startswith("\ufeff"):
        findings.append(
            Finding(
                rule_id="ENC-UTF8-BOM",
                severity="warning",
                category="encoding",
                file=rel_label,
                line=1,
                col=1,
                message="文件头包含 UTF-8 BOM，可能导致 frontmatter 或首行标题解析异常。",
                evidence="U+FEFF",
                remediation="以无 BOM 的 UTF-8 重新保存文件。",
            )
        )
        text = text.lstrip("\ufeff")

    return text, findings


def mask_markdown(text: str, *, mask_inline: bool = True) -> str:
    """Mask YAML frontmatter, fenced code blocks, HTML comments, and optionally inline code.

    Preserves exact line counts and character column offsets for accurate diagnostics.
    """
    lines = text.splitlines(keepends=True)
    masked = list(lines)

    # 1. Strip YAML frontmatter at top of file
    idx = 0
    if lines and lines[0].rstrip("\r\n") == "---":
        end_fm = None
        for j in range(1, len(lines)):
            if lines[j].rstrip("\r\n") in ("---", "..."):
                end_fm = j
                break
        if end_fm is not None:
            for j in range(0, end_fm + 1):
                eol = "\n" if lines[j].endswith("\n") else ""
                masked[j] = eol
            idx = end_fm + 1

    # 2. Mask fenced code blocks (``` or ~~~)
    in_fence = False
    fence_char = ""
    fence_len = 0
    for i in range(idx, len(masked)):
        raw_line = masked[i]
        stripped = raw_line.lstrip(" ")
        indent = len(raw_line) - len(stripped)
        eol = "\n" if raw_line.endswith("\n") else ""
        if not in_fence:
            m = re.match(r"^(`{3,}|~{3,})", stripped)
            if m and indent <= 3:
                in_fence = True
                fence_char = m.group(1)[0]
                fence_len = len(m.group(1))
                masked[i] = eol
        else:
            close_pat = rf"^{re.escape(fence_char)}{{{fence_len},}}\s*$"
            if indent <= 3 and re.match(close_pat, stripped.rstrip("\r\n")):
                in_fence = False
            masked[i] = eol

    joined = "".join(masked)

    # 3. Mask HTML comments while preserving newlines
    def _blank_keep_nl(match: re.Match[str]) -> str:
        return re.sub(r"[^\n]", " ", match.group(0))

    joined = re.sub(r"<!--.*?-->", _blank_keep_nl, joined, flags=re.DOTALL)

    if not mask_inline:
        return joined

    # 4. Mask inline code spans line-by-line preserving column positions
    out_lines: list[str] = []
    for line in joined.splitlines(keepends=True):
        out_lines.append(_mask_inline_code_line(line))
    return "".join(out_lines)


def _mask_inline_code_line(line: str) -> str:
    if "`" not in line:
        return line
    chars = list(line)
    n = len(chars)
    i = 0
    while i < n:
        if chars[i] == "`":
            j = i
            while j < n and chars[j] == "`":
                j += 1
            tick_len = j - i
            k = j
            closed = False
            while k < n:
                if chars[k] == "`":
                    m = k
                    while m < n and chars[m] == "`":
                        m += 1
                    if m - k == tick_len:
                        for p in range(i, m):
                            if chars[p] != "\n":
                                chars[p] = " "
                        i = m
                        closed = True
                        break
                    k = m
                else:
                    k += 1
            if not closed:
                i = j
        else:
            i += 1
    return "".join(chars)


def scan_security(raw_text: str, rel_label: str) -> list[Finding]:
    """Scan raw full text for credentials and private host paths (Exit 4)."""
    findings: list[Finding] = []
    for lineno, line in enumerate(raw_text.splitlines(), 1):
        # Private key block header
        m_pk = RE_PRIVATE_KEY.search(line)
        if m_pk:
            findings.append(
                Finding(
                    rule_id="SEC-CREDENTIAL",
                    severity="security",
                    category="security",
                    file=rel_label,
                    line=lineno,
                    col=m_pk.start() + 1,
                    message="检测到疑似私钥内容头，已触发安全阻断。",
                    evidence="[redacted]",
                    remediation="立即撤销或轮换私钥并从文档中彻底移除。",
                )
            )
            continue

        # High-confidence provider tokens
        for m_tok in RE_KNOWN_TOKEN.finditer(line):
            if not _is_placeholder_secret(m_tok.group(0)):
                findings.append(
                    Finding(
                        rule_id="SEC-CREDENTIAL",
                        severity="security",
                        category="security",
                        file=rel_label,
                        line=lineno,
                        col=m_tok.start() + 1,
                        message="检测到疑似明文 API 令牌或访问密钥。",
                        evidence="[redacted]",
                        remediation="立即轮换密钥并替换为安全占位符（如 <TOKEN>）。",
                    )
                )

        # Credentialed URLs
        for m_url in RE_CRED_URL.finditer(line):
            pwd = m_url.group(2)
            if not _is_placeholder_secret(pwd):
                findings.append(
                    Finding(
                        rule_id="SEC-CREDENTIAL",
                        severity="security",
                        category="security",
                        file=rel_label,
                        line=lineno,
                        col=m_url.start() + 1,
                        message="检测到含明文凭据的 URL。",
                        evidence="[redacted]",
                        remediation="移除 URL 中的用户名与密码凭据并轮换泄露口令。",
                    )
                )

        # Authorization Bearer token
        for m_b in RE_BEARER_TOKEN.finditer(line):
            if not _is_placeholder_secret(m_b.group(1)):
                findings.append(
                    Finding(
                        rule_id="SEC-CREDENTIAL",
                        severity="security",
                        category="security",
                        file=rel_label,
                        line=lineno,
                        col=m_b.start() + 1,
                        message="检测到疑似明文 Bearer 凭据。",
                        evidence="[redacted]",
                        remediation="替换为占位符并撤销已泄露令牌。",
                    )
                )

        # Quoted and unquoted key/secret assignments (RHS-only env exemption)
        for m_as in RE_SECRET_ASSIGN.finditer(line):
            rhs = m_as.group("rhs").strip()
            if RE_RHS_ENV_LOOKUP.match(rhs):
                continue
            val = rhs.strip("\"'")
            if len(val) >= 8 and not _is_placeholder_secret(val):
                findings.append(
                    Finding(
                        rule_id="SEC-CREDENTIAL",
                        severity="security",
                        category="security",
                        file=rel_label,
                        line=lineno,
                        col=m_as.start() + 1,
                        message="检测到疑似明文密钥/口令赋值。",
                        evidence="[redacted]",
                        remediation="移除明文凭据并改用环境变量引用或安全占位符。",
                    )
                )

        # Private Unix / Windows user paths (ASCII & Unicode)
        for m_up in RE_UNIX_HOME_PATH.finditer(line):
            uname = m_up.group(2)
            if not _is_placeholder_username(uname):
                findings.append(
                    Finding(
                        rule_id="SEC-PRIVATE-PATH",
                        severity="security",
                        category="security",
                        file=rel_label,
                        line=lineno,
                        col=m_up.start() + 1,
                        message="检测到宿主机真实用户目录绝对路径泄露。",
                        evidence=f"/{m_up.group(1)}/[redacted]/",
                        remediation="改用相对路径或环境变量占位符（如 ${SKILL_DIR}）。",
                    )
                )
        for m_wp in RE_WIN_HOME_PATH.finditer(line):
            uname = m_wp.group(1)
            if not _is_placeholder_username(uname):
                findings.append(
                    Finding(
                        rule_id="SEC-PRIVATE-PATH",
                        severity="security",
                        category="security",
                        file=rel_label,
                        line=lineno,
                        col=m_wp.start() + 1,
                        message="检测到 Windows 宿主机用户目录绝对路径泄露。",
                        evidence=r"C:\Users\[redacted]" + "\\",
                        remediation="改用相对路径或环境变量占位符。",
                    )
                )

    return findings


def _normalize_url(url: str) -> str:
    """Normalize URL for duplicate detection; preserves #fragment anchors safely."""
    parts = _safe_urlsplit(url)
    if parts is None:
        return url.strip().lower()
    scheme = parts.scheme.lower()
    netloc = parts.netloc.lower()
    path = parts.path.rstrip("/") or "/"
    query_items = [
        (k, v)
        for k, v in parse_qsl(parts.query, keep_blank_values=True)
        if not k.lower().startswith("utm_")
    ]
    query = urlencode(sorted(query_items))
    return urlunsplit((scheme, netloc, path, query, parts.fragment))


def _split_md_table_row(line: str) -> list[str] | None:
    s = line.strip()
    if "|" not in s:
        return None
    if s.startswith("|"):
        s = s[1:]
    if s.endswith("|"):
        s = s[:-1]
    cells = [c.strip() for c in s.split("|")]
    return cells if len(cells) >= 2 else None


def _is_separator_row(cells: list[str]) -> bool:
    return all(
        bool(re.match(r"^:?-{3,}:?$", c.strip())) for c in cells if c.strip()
    ) and any("-" in c for c in cells)


@dataclass
class MdTable:
    heading: str
    header_line: int
    headers: list[str]
    rows: list[tuple[int, list[str]]]  # (lineno, cells)


def _extract_tables(masked_text: str) -> list[MdTable]:
    lines = masked_text.splitlines()
    tables: list[MdTable] = []
    cur_heading = ""
    i = 0
    n = len(lines)
    while i < n:
        m_h = re.match(r"^\s*#{1,6}\s+(.*)$", lines[i])
        if m_h:
            cur_heading = m_h.group(1).strip()
            i += 1
            continue
        cells = _split_md_table_row(lines[i])
        if cells and i + 1 < n:
            sep_cells = _split_md_table_row(lines[i + 1])
            if sep_cells and len(sep_cells) == len(cells) and _is_separator_row(sep_cells):
                rows: list[tuple[int, list[str]]] = []
                j = i + 2
                while j < n:
                    r_cells = _split_md_table_row(lines[j])
                    if r_cells is None or not lines[j].strip():
                        break
                    while len(r_cells) < len(cells):
                        r_cells.append("")
                    rows.append((j + 1, r_cells[: len(cells)]))
                    j += 1
                tables.append(
                    MdTable(
                        heading=cur_heading,
                        header_line=i + 1,
                        headers=cells,
                        rows=rows,
                    )
                )
                i = j
                continue
        i += 1
    return tables


def _detect_report_contract(masked_text: str) -> str:
    low = masked_text.lower()
    if any(k in low for k in ("audit units", "引文审计", "citation audit", "审计计数对账")):
        return "audit"
    if any(k in low for k in ("prisma-s", "literature review", "文献综述", "thematic evidence", "主题证据")):
        return "review"
    if any(
        k in low
        for k in ("decision comparison", "决策对比", "技术对比", "技术与产品对比", "picoc", "硬淘汰门槛")
    ):
        return "comparison"
    return "fact"


def _has_source_health_section(masked_text: str, tables: list[MdTable]) -> bool:
    if re.search(
        r"^\s*#{1,6}\s+.*(?:source\s+health|来源健康)",
        masked_text,
        re.IGNORECASE | re.MULTILINE,
    ):
        return True
    for t in tables:
        h_joined = " ".join(t.headers).lower()
        if ("source" in h_joined or "来源" in h_joined) and (
            "state" in h_joined or "状态" in h_joined
        ):
            return True
    return False


def _extract_urls_from_line(line: str) -> list[tuple[int, str]]:
    found: list[tuple[int, str]] = []
    for col, _, url in _iter_md_links(line):
        if url:
            found.append((col, url))
    for m_auto in RE_AUTOLINK.finditer(line):
        found.append((m_auto.start(1) + 1, m_auto.group(1).strip()))
    stripped = _strip_md_links_and_autolinks(line)
    for m in RE_BARE_URL.finditer(stripped):
        url = m.group(0).rstrip(".,;:!?")
        found.append((m.start() + 1, url))
    return found


def _expand_cite_group(group_text: str) -> list[str]:
    """Expand comma/semicolon-separated citation IDs and bounded ranges like S1-S3."""
    expanded: list[str] = []
    for m in RE_CITE_ATOM_PARSE.finditer(group_text):
        if m.group(1):  # S<n> or S<n>-S<m>
            prefix, start_s, end_s = m.group(1), m.group(2), m.group(3)
            width = 0
        else:  # SRC-<n> or SRC-<n>-SRC-<m>
            prefix, start_s, end_s = m.group(4), m.group(5), m.group(6)
            width = len(start_s)
        if end_s is None:
            expanded.append(f"{prefix}{start_s}")
        else:
            a, b = int(start_s), int(end_s)
            if a <= b and (b - a) <= MAX_RANGE_EXPANSION:
                for k in range(a, b + 1):
                    num_str = f"{k:0{width}d}" if width else str(k)
                    expanded.append(f"{prefix}{num_str}")
            else:
                # Reversed or unbounded range: keep raw token so it fails closure check.
                expanded.append(m.group(0))
    return expanded


def _check_citations_and_registry(
    masked_text: str,
    tables: list[MdTable],
    rel_label: str,
    allow_uncited: bool,
) -> tuple[list[Finding], dict[str, Any], int, int]:
    findings: list[Finding] = []
    lines = masked_text.splitlines()

    def_lines: set[int] = set()
    defined_map: dict[str, list[tuple[int, int, str]]] = {}
    defined_order: list[str] = []

    for lineno, line in enumerate(lines, 1):
        m_ref = RE_REF_DEF.match(line)
        if m_ref:
            cid = m_ref.group(1)
            def_lines.add(lineno)
            defined_map.setdefault(cid, []).append((lineno, m_ref.start(1) + 1, line))
            defined_order.append(cid)
            continue
        m_list = RE_LIST_DEF.match(line)
        if m_list:
            cid = m_list.group(1) or m_list.group(2)
            def_lines.add(lineno)
            defined_map.setdefault(cid, []).append((lineno, line.find(cid) + 1, line))
            defined_order.append(cid)

    for t in tables:
        for lineno, cells in t.rows:
            first = cells[0].strip()
            m_cell = re.match(r"^\[?(S\d+|SRC-\d+)\]?$", first)
            if m_cell:
                cid = m_cell.group(1)
                def_lines.add(lineno)
                raw_line = lines[lineno - 1]
                defined_map.setdefault(cid, []).append(
                    (lineno, raw_line.find(cid) + 1, raw_line)
                )
                defined_order.append(cid)

    for cid, occs in defined_map.items():
        if len(occs) > 1:
            for lineno, col, _ in occs[1:]:
                findings.append(
                    Finding(
                        rule_id="CITE-ID-DUPLICATE",
                        severity="error",
                        category="citation_closure",
                        file=rel_label,
                        line=lineno,
                        col=col,
                        message=f"来源表/证据账本重复定义标识：{cid}",
                        evidence=cid,
                        remediation="合并重复条目或为独立来源重新分配唯一编号。",
                    )
                )

    for prefix, pat in (
        ("S", re.compile(r"^S(\d+)$")),
        ("SRC-", re.compile(r"^SRC-(\d+)$")),
    ):
        nums: list[tuple[int, str, int]] = []
        for cid, occs in defined_map.items():
            m = pat.match(cid)
            if m:
                nums.append((int(m.group(1)), cid, occs[0][0]))
        if nums:
            unique_nums = sorted({n for n, _, _ in nums})
            expected = list(range(1, len(unique_nums) + 1))
            if unique_nums != expected:
                first_line = min(ln for _, _, ln in nums)
                findings.append(
                    Finding(
                        rule_id="CITE-ID-GAP",
                        severity="warning",
                        category="citation_closure",
                        file=rel_label,
                        line=first_line,
                        col=1,
                        message=f"{prefix} 编号序列不连续或未从 1 开始（实得：{unique_nums}）。",
                        evidence=f"{prefix}1..{prefix}{unique_nums[-1]}",
                        remediation="按从 1 开始的连续顺序重排来源编号并同步更新正文角标。",
                    )
                )

    cited_map: dict[str, list[tuple[int, int]]] = {}
    for lineno, line in enumerate(lines, 1):
        if lineno in def_lines:
            continue
        for m_grp in RE_BRACKET_CITE.finditer(line):
            for cid in _expand_cite_group(m_grp.group(1)):
                cited_map.setdefault(cid, []).append((lineno, m_grp.start(1) + 1))

    defined_ids = list(dict.fromkeys(defined_order))
    cited_ids = list(cited_map.keys())
    dangling_ids = [cid for cid in cited_ids if cid not in defined_map]
    uncited_ids = [cid for cid in defined_ids if cid not in cited_map]

    for cid in dangling_ids:
        lineno, col = cited_map[cid][0]
        findings.append(
            Finding(
                rule_id="CITE-DANGLING",
                severity="error",
                category="citation_closure",
                file=rel_label,
                line=lineno,
                col=col,
                message=f"正文引用了未在来源表/证据账本中登记的标识：[{cid}]",
                evidence=f"[{cid}]",
                remediation="在来源表中补录对应一手出处与核查日，或移除无据角标。",
            )
        )

    if not allow_uncited:
        for cid in uncited_ids:
            lineno, col, raw_line = defined_map[cid][0]
            if RE_UNCITED_EXEMPT.search(raw_line):
                continue
            findings.append(
                Finding(
                    rule_id="CITE-UNCITED",
                    severity="warning",
                    category="citation_closure",
                    file=rel_label,
                    line=lineno,
                    col=col,
                    message=f"来源表登记了 {cid}，但正文未引用。",
                    evidence=cid,
                    remediation="在正文绑定对应断言、标明背景/排除来源，或移除未使用条目。",
                )
            )

    seen_urls: dict[str, tuple[str, int]] = {}
    for cid, occs in defined_map.items():
        lineno, _, raw_line = occs[0]
        for col, url in _extract_urls_from_line(raw_line):
            if not url.lower().startswith(("http://", "https://")):
                continue
            norm = _normalize_url(url)
            if norm in seen_urls and seen_urls[norm][0] != cid:
                prev_id, _ = seen_urls[norm]
                findings.append(
                    Finding(
                        rule_id="LEDGER-URL-DUPLICATE",
                        severity="warning",
                        category="evidence_ledger",
                        file=rel_label,
                        line=lineno,
                        col=col,
                        message=f"来源 {cid} 与 {prev_id} 指向相同的归一化 URL。",
                        evidence=sanitize_text(url),
                        remediation="合并重复来源条目，避免重复计票（不同 #anchor 定位不受影响）。",
                    )
                )
            else:
                seen_urls[norm] = (cid, lineno)

    closure = {
        "cited_ids": cited_ids,
        "defined_ids": defined_ids,
        "dangling_ids": dangling_ids,
        "uncited_ids": uncited_ids,
    }
    return findings, closure, len(cited_ids), len(defined_ids)


def _check_single_url(
    url: str, rel_label: str, lineno: int, col: int, *, allow_relative: bool
) -> list[Finding]:
    findings: list[Finding] = []
    if not url or RE_UNSAFE_SCHEME.match(url):
        findings.append(
            Finding(
                rule_id="LEDGER-UNSAFE-SCHEME",
                severity="error",
                category="evidence_ledger",
                file=rel_label,
                line=lineno,
                col=col,
                message="检测到空链接或危险/不可移植链接协议。",
                evidence=sanitize_text(url) if url else "[]()",
                remediation="使用合法 https:// 链接或有效相对路径。",
            )
        )
        return findings

    if url.lower().startswith(("http://", "https://")):
        parts = _safe_urlsplit(url)
        if parts is None:
            findings.append(
                Finding(
                    rule_id="LEDGER-UNSAFE-SCHEME",
                    severity="error",
                    category="evidence_ledger",
                    file=rel_label,
                    line=lineno,
                    col=col,
                    message="检测到畸形或无法解析的 URL（如非法 IPv6 语法）。",
                    evidence=sanitize_text(url),
                    remediation="修正为语法合法且本轮可打开的 https:// URL。",
                )
            )
            return findings
    elif not allow_relative:
        return findings

    if _is_placeholder_url(url):
        findings.append(
            Finding(
                rule_id="LEDGER-PLACEHOLDER-URL",
                severity="error",
                category="evidence_ledger",
                file=rel_label,
                line=lineno,
                col=col,
                message="检测到占位符或虚假示例 URL。",
                evidence=sanitize_text(url),
                remediation="替换为本轮实测打开的真实一手 URL，或删去未核实链接。",
            )
        )
    return findings


def _check_urls_and_residue(masked_text: str, rel_label: str) -> list[Finding]:
    findings: list[Finding] = []
    for lineno, line in enumerate(masked_text.splitlines(), 1):
        # Template residue (sanitize before emitting so secrets inside {{...}} never leak)
        for m_res in RE_TEMPLATE_RESIDUE.finditer(line):
            clean_ev = sanitize_text(m_res.group(0))
            findings.append(
                Finding(
                    rule_id="LEDGER-TEMPLATE-RESIDUE",
                    severity="error",
                    category="evidence_ledger",
                    file=rel_label,
                    line=lineno,
                    col=m_res.start() + 1,
                    message=f"检测到未替换的模板占位标记：{clean_ev}",
                    evidence=clean_ev,
                    remediation="替换为已核实内容，或明确标注为未核实缺口。",
                )
            )
        if "| Candidate | Outcome | Measured range |" in line:
            findings.append(
                Finding(
                    rule_id="LEDGER-TEMPLATE-RESIDUE",
                    severity="error",
                    category="evidence_ledger",
                    file=rel_label,
                    line=lineno,
                    col=1,
                    message="检测到未替换的对比报告模板示例行。",
                    evidence="| Candidate | Outcome | Measured range |",
                    remediation="填入真实候选方案与实测数据，删除模板示例行。",
                )
            )

        # Markdown links `[text](url)` (with balanced nested brackets)
        for col, _, url in _iter_md_links(line):
            findings.extend(
                _check_single_url(url, rel_label, lineno, col, allow_relative=True)
            )

        # Autolinks `<https://...>` / `<file:///...>`
        for m_auto in RE_AUTOLINK.finditer(line):
            url = m_auto.group(1).strip()
            findings.extend(
                _check_single_url(
                    url, rel_label, lineno, m_auto.start(1) + 1, allow_relative=False
                )
            )

        # Bare URLs outside markdown links & autolinks
        stripped = _strip_md_links_and_autolinks(line)
        for m_u in RE_BARE_URL.finditer(stripped):
            url = m_u.group(0).rstrip(".,;:!?")
            findings.extend(
                _check_single_url(
                    url, rel_label, lineno, m_u.start() + 1, allow_relative=False
                )
            )

    return findings


def _is_placeholder_url(url: str) -> bool:
    u = url.strip()
    if RE_PLACEHOLDER_URL_TEXT.match(u) or RE_FAKE_DOI.search(u):
        return True
    if u.lower().startswith(("http://", "https://")):
        parts = _safe_urlsplit(u)
        if parts is None:
            return False
        host = (parts.hostname or "").lower()
        if (
            host in PLACEHOLDER_HOSTS
            or host.endswith(".invalid")
            or host.endswith(".example")
        ):
            return True
    return False


def _strip_emphasis(val: str) -> str:
    return val.strip().strip("*_~` ")


def _check_tables_schema_and_verdicts(
    tables: list[MdTable], rel_label: str
) -> list[Finding]:
    findings: list[Finding] = []
    for t in tables:
        h_low = [h.strip().lower() for h in t.headers]
        heading_low = t.heading.lower()
        is_health_table = (
            "source health" in heading_low
            or "来源健康" in heading_low
            or (
                any("source" in h or "来源" in h for h in h_low)
                and any(h in ("state", "状态") for h in h_low)
            )
        )

        tier_cols = [
            i for i, h in enumerate(h_low) if h in ("tier", "证据分级", "分级")
        ]
        date_cols = [
            i
            for i, h in enumerate(h_low)
            if h in ("date", "check date", "核验日期", "核查日期", "日期")
        ]
        state_cols = (
            [i for i, h in enumerate(h_low) if h in ("state", "状态")]
            if is_health_table
            else []
        )
        verdict_cols = [
            i
            for i, h in enumerate(h_low)
            if h in ("verdict", "判定状态", "结论状态", "核验状态", "正文支持判定")
        ]
        source_cols = [
            i
            for i, h in enumerate(h_low)
            if any(
                k in h
                for k in (
                    "source",
                    "locator",
                    "url",
                    "来源",
                    "出处",
                    "定位",
                    "依据",
                )
            )
        ]
        status_cols = [
            i
            for i, h in enumerate(h_low)
            if any(k in h for k in ("status", "出版状态", "原文定位与出版状态"))
            and not is_health_table
        ]

        for lineno, cells in t.rows:
            # Tier column check
            for ci in tier_cols:
                raw_val = cells[ci].strip()
                val = _strip_emphasis(raw_val)
                if not val or val.lower() in ("n/a", "unknown", "-"):
                    continue
                if not re.match(
                    r"^T[1-4](?![A-Za-z0-9_])", val, re.IGNORECASE
                ):
                    clean_val = sanitize_text(val)
                    findings.append(
                        Finding(
                            rule_id="LEDGER-META-SCHEMA",
                            severity="error",
                            category="evidence_ledger",
                            file=rel_label,
                            line=lineno,
                            col=1,
                            message=f"证据分级列值非法（仅允许 T1–T4）：{clean_val}",
                            evidence=clean_val,
                            remediation="使用标准证据分级 T1、T2、T3 或 T4。",
                        )
                    )

            # Date column check
            for ci in date_cols:
                raw_val = cells[ci].strip()
                val = _strip_emphasis(raw_val)
                if not val or val.lower() in ("n/a", "unknown", "-"):
                    continue
                if not re.match(r"^\d{4}-\d{2}-\d{2}$", val):
                    clean_val = sanitize_text(val)
                    findings.append(
                        Finding(
                            rule_id="LEDGER-META-SCHEMA",
                            severity="error",
                            category="evidence_ledger",
                            file=rel_label,
                            line=lineno,
                            col=1,
                            message=f"核验日期格式非法（须为 YYYY-MM-DD）：{clean_val}",
                            evidence=clean_val,
                            remediation="使用 ISO 日期 YYYY-MM-DD，或无日期时标 unknown。",
                        )
                    )
                else:
                    try:
                        datetime.date.fromisoformat(val)
                    except ValueError:
                        clean_val = sanitize_text(val)
                        findings.append(
                            Finding(
                                rule_id="LEDGER-META-SCHEMA",
                                severity="error",
                                category="evidence_ledger",
                                file=rel_label,
                                line=lineno,
                                col=1,
                                message=f"核验日期不是合法公历日期：{clean_val}",
                                evidence=clean_val,
                                remediation="修正为真实公历日期。",
                            )
                        )

            # Health state column check
            for ci in state_cols:
                val = _strip_emphasis(cells[ci])
                if not val:
                    findings.append(
                        Finding(
                            rule_id="LEDGER-META-SCHEMA",
                            severity="error",
                            category="evidence_ledger",
                            file=rel_label,
                            line=lineno,
                            col=1,
                            message="来源健康表的状态列为空。",
                            evidence="(empty)",
                            remediation="明确填写 ok / not-found / skipped / unavailable / cached / partial。",
                        )
                    )
                elif val.lower() not in VALID_HEALTH_STATES:
                    clean_val = sanitize_text(val)
                    findings.append(
                        Finding(
                            rule_id="LEDGER-META-SCHEMA",
                            severity="error",
                            category="evidence_ledger",
                            file=rel_label,
                            line=lineno,
                            col=1,
                            message=f"来源健康表状态值非法：{clean_val}",
                            evidence=clean_val,
                            remediation="仅使用标准状态值：ok / not-found / skipped / unavailable / cached / partial。",
                        )
                    )

            # Verdict conflict check (RECON-VERDICT-CONFLICT)
            row_joined = " | ".join(cells)
            clean_row = sanitize_text(row_joined)[:120]
            for ci in verdict_cols:
                v_val = _strip_emphasis(cells[ci])
                if RE_VERIFIED_WORD.match(v_val):
                    if source_cols:
                        src_vals = [_strip_emphasis(cells[si]) for si in source_cols]
                        if all(
                            not sv or sv.lower() in ("n/a", "tbd", "none", "-", "无")
                            for sv in src_vals
                        ):
                            findings.append(
                                Finding(
                                    rule_id="RECON-VERDICT-CONFLICT",
                                    severity="error",
                                    category="reconciliation",
                                    file=rel_label,
                                    line=lineno,
                                    col=1,
                                    message="判定为 Verified 的断言缺少有效一手出处或定位。",
                                    evidence=clean_row,
                                    remediation="补充已核实的一手出处与精确段落，或将判定降级为 Unverified。",
                                )
                            )
                    # Check T4-only support (prefer explicit tier columns; fallback to whole row with ASCII boundary)
                    tier_scan_text = (
                        " ".join(cells[ti] for ti in tier_cols)
                        if tier_cols
                        else row_joined
                    )
                    row_tiers = {
                        x.upper() for x in RE_TIER_ASCII.findall(tier_scan_text)
                    }
                    if row_tiers == {"T4"}:
                        findings.append(
                            Finding(
                                rule_id="RECON-VERDICT-CONFLICT",
                                severity="error",
                                category="reconciliation",
                                file=rel_label,
                                line=lineno,
                                col=1,
                                message="仅凭 T4 摘要/二手线索不得将断言标为 Verified。",
                                evidence=clean_row,
                                remediation="打开一手原文核实，或将状态改为 Unverified。",
                            )
                        )
                    if RE_CONFLICT_TAG.search(row_joined):
                        findings.append(
                            Finding(
                                rule_id="RECON-VERDICT-CONFLICT",
                                severity="error",
                                category="reconciliation",
                                file=rel_label,
                                line=lineno,
                                col=1,
                                message="同一行同时出现 Verified 与待证/推断冲突标签。",
                                evidence=clean_row,
                                remediation="分离已验证事实与推断/未决部分，统一状态标签。",
                            )
                        )

            # Preprint domain without status tag (RECON-PREPRINT-TAG)
            if status_cols and RE_PREPRINT_DOMAIN.search(row_joined):
                status_text = " ".join(cells[si] for si in status_cols)
                if not RE_PREPRINT_STATUS.search(status_text):
                    findings.append(
                        Finding(
                            rule_id="RECON-PREPRINT-TAG",
                            severity="warning",
                            category="reconciliation",
                            file=rel_label,
                            line=lineno,
                            col=1,
                            message="引用预印本域名但出版状态列未注明 Preprint / VoR 状态。",
                            evidence=sanitize_text(status_text) or "(empty)",
                            remediation="在出版状态列注明 [Preprint] 及版本号，或记录已核实的 VoR 状态。",
                        )
                    )

    return findings


def _check_prisma_and_audit_arithmetic(
    inline_visible_text: str, rel_label: str, contract: str
) -> tuple[list[Finding], dict[str, Any] | None, dict[str, Any] | None]:
    """Reconcile PRISMA-S and Mode D Citation Audit arithmetic.

    Uses text with frontmatter/code-fences/HTML-comments masked but inline backticks
    preserved so formatted keys like `` `verified`: 3 `` are still parsed accurately.
    """
    findings: list[Finding] = []

    # 1. PRISMA-S arithmetic reconciliation
    prisma_keys = (
        "retrieved",
        "duplicates",
        "screened",
        "early_exclusions",
        "reports_sought",
        "inaccessible",
        "fulltext_exclusions",
        "included_reports",
    )
    prisma_vals: dict[str, tuple[int, int]] = {}
    for lineno, line in enumerate(inline_visible_text.splitlines(), 1):
        for key in prisma_keys:
            label_pat = key.replace("_", "[_\\s-]+")
            m = re.search(
                rf"(?<![A-Za-z0-9_])[`*]{{0,2}}{label_pat}[`*]{{0,2}}\s*[:=：]\s*(\d+)\b",
                line,
                re.IGNORECASE,
            )
            if m and key not in prisma_vals:
                prisma_vals[key] = (int(m.group(1)), lineno)

    is_clite = bool(RE_CLITE_DECL.search(inline_visible_text))
    explicit_m2o = bool(RE_EXPLICIT_MANY_TO_ONE.search(inline_visible_text))

    prisma_info: dict[str, Any] | None = None
    if len(prisma_vals) >= 2 or (contract == "review" and not is_clite):
        missing_fields = [k for k in prisma_keys if k not in prisma_vals]
        equations: dict[str, str] = {
            "eq1_screened": "missing",
            "eq2_reports_sought": "missing",
            "eq3_included": "missing",
        }
        prisma_ok = True
        checked_count = 0

        if {"retrieved", "duplicates", "screened"} <= prisma_vals.keys():
            checked_count += 1
            r, ln = prisma_vals["retrieved"]
            d, _ = prisma_vals["duplicates"]
            s, _ = prisma_vals["screened"]
            if r - d != s:
                equations["eq1_screened"] = "fail"
                prisma_ok = False
                findings.append(
                    Finding(
                        rule_id="RECON-PRISMA-ARITHMETIC",
                        severity="error",
                        category="reconciliation",
                        file=rel_label,
                        line=ln,
                        col=1,
                        message=f"PRISMA-S 计数矛盾：retrieved ({r}) - duplicates ({d}) != screened ({s})。",
                        evidence=f"{r} - {d} != {s}",
                        remediation="核对去重前后记录数并修正 PRISMA-S 筛选账目。",
                    )
                )
            else:
                equations["eq1_screened"] = "pass"

        if explicit_m2o:
            equations["eq2_reports_sought"] = "exempt"
        elif {"screened", "early_exclusions", "reports_sought"} <= prisma_vals.keys():
            checked_count += 1
            s, ln = prisma_vals["screened"]
            e, _ = prisma_vals["early_exclusions"]
            rs, _ = prisma_vals["reports_sought"]
            if s - e != rs:
                equations["eq2_reports_sought"] = "fail"
                prisma_ok = False
                findings.append(
                    Finding(
                        rule_id="RECON-PRISMA-ARITHMETIC",
                        severity="error",
                        category="reconciliation",
                        file=rel_label,
                        line=ln,
                        col=1,
                        message=f"PRISMA-S 计数矛盾：screened ({s}) - early_exclusions ({e}) != reports_sought ({rs})。",
                        evidence=f"{s} - {e} != {rs}",
                        remediation="修正初筛排除数，或在确有多报告归并时显式声明 `many_to_one_mapping: true`。",
                    )
                )
            else:
                equations["eq2_reports_sought"] = "pass"

        if {
            "reports_sought",
            "inaccessible",
            "fulltext_exclusions",
            "included_reports",
        } <= prisma_vals.keys():
            checked_count += 1
            rs, ln = prisma_vals["reports_sought"]
            inacc, _ = prisma_vals["inaccessible"]
            fte, _ = prisma_vals["fulltext_exclusions"]
            inc, _ = prisma_vals["included_reports"]
            if rs - inacc - fte != inc:
                equations["eq3_included"] = "fail"
                prisma_ok = False
                findings.append(
                    Finding(
                        rule_id="RECON-PRISMA-ARITHMETIC",
                        severity="error",
                        category="reconciliation",
                        file=rel_label,
                        line=ln,
                        col=1,
                        message=(
                            f"PRISMA-S 计数矛盾：reports_sought ({rs}) - inaccessible ({inacc})"
                            f" - fulltext_exclusions ({fte}) != included_reports ({inc})。"
                        ),
                        evidence=f"{rs} - {inacc} - {fte} != {inc}",
                        remediation="核对未获取全文数、全文排除数与最终纳入报告数。",
                    )
                )
            else:
                equations["eq3_included"] = "pass"

        # Flag incomplete PRISMA-S counts when in C-Full (--contract review without C-Lite)
        # or when partial keys were supplied without forming even one verifiable equation.
        if (contract == "review" and not is_clite and missing_fields) or (
            len(prisma_vals) >= 2 and checked_count == 0
        ):
            prisma_ok = False
            first_ln = min((ln for _, ln in prisma_vals.values()), default=1)
            findings.append(
                Finding(
                    rule_id="RECON-PRISMA-ARITHMETIC",
                    severity="error",
                    category="reconciliation",
                    file=rel_label,
                    line=first_ln,
                    col=1,
                    message=f"PRISMA-S 计数字段不完整，缺少：{', '.join(missing_fields)}。",
                    evidence=", ".join(missing_fields),
                    remediation="补齐全部 8 项 PRISMA-S 计数（如为轻量范围调研请显式标明 C-Lite）。",
                )
            )

        prisma_info = {
            **{k: v for k, (v, _) in prisma_vals.items()},
            "missing_fields": missing_fields,
            "equations": equations,
            "ok": prisma_ok,
        }

    # 2. Mode D Citation Audit arithmetic reconciliation
    audit_states = ("verified", "web", "mismatch", "unresolved", "missing", "unchecked")
    audit_total: tuple[int, int] | None = None
    audit_counts: dict[str, int] = {}
    for lineno, line in enumerate(inline_visible_text.splitlines(), 1):
        if audit_total is None:
            m_tot = re.search(
                r"(?:[`*]{0,2}audit[\s_]+units[`*]{0,2}|总审计单元)\s*[:=：]\s*(\d+)\b",
                line,
                re.IGNORECASE,
            )
            if m_tot:
                audit_total = (int(m_tot.group(1)), lineno)
        for st in audit_states:
            if st not in audit_counts:
                m_st = re.search(
                    rf"(?<![A-Za-z0-9_])[`*]{{0,2}}{st}[`*]{{0,2}}\s*[:=：]\s*(\d+)\b",
                    line,
                    re.IGNORECASE,
                )
                if m_st:
                    audit_counts[st] = int(m_st.group(1))

    audit_info: dict[str, Any] | None = None
    if audit_total is not None or contract == "audit" or len(audit_counts) >= 3:
        missing_audit: list[str] = []
        if audit_total is None:
            missing_audit.append("audit_units")
        missing_audit.extend(st for st in audit_states if st not in audit_counts)

        if missing_audit:
            ln = audit_total[1] if audit_total is not None else 1
            audit_info = {
                **({"audit_units": audit_total[0]} if audit_total is not None else {}),
                **audit_counts,
                "missing_fields": missing_audit,
                "ok": False,
            }
            findings.append(
                Finding(
                    rule_id="RECON-AUDIT-ARITHMETIC",
                    severity="error",
                    category="reconciliation",
                    file=rel_label,
                    line=ln,
                    col=1,
                    message=f"引文审计六态对账字段不完整，缺少：{', '.join(missing_audit)}。",
                    evidence=", ".join(missing_audit),
                    remediation="补齐 audit_units 与 verified/web/mismatch/unresolved/missing/unchecked 全部整数计数。",
                )
            )
        else:
            tot_val, tot_ln = audit_total  # type: ignore[misc]
            sum_val = sum(audit_counts.values())
            audit_ok = tot_val == sum_val
            audit_info = {
                "audit_units": tot_val,
                **audit_counts,
                "missing_fields": [],
                "ok": audit_ok,
            }
            if not audit_ok:
                findings.append(
                    Finding(
                        rule_id="RECON-AUDIT-ARITHMETIC",
                        severity="error",
                        category="reconciliation",
                        file=rel_label,
                        line=tot_ln,
                        col=1,
                        message=f"引文审计对账矛盾：audit_units ({tot_val}) != 六态之和 ({sum_val})。",
                        evidence=f"{tot_val} != {sum_val}",
                        remediation="核对全部输入单元并补齐漏计的 missing 或 unchecked 条目。",
                    )
                )

    return findings, prisma_info, audit_info


def _compute_exit_code(findings: list[Finding], strict: bool) -> int:
    if any(f.severity == "security" for f in findings):
        return 4
    if any(f.severity == "syntax" for f in findings):
        return 2
    if any(f.severity == "error" for f in findings):
        return 1
    if strict and any(f.severity == "warning" for f in findings):
        return 1
    return 0


def _count_severities(findings: list[Finding]) -> dict[str, int]:
    counts = {"security": 0, "syntax": 0, "error": 0, "warning": 0, "info": 0}
    for f in findings:
        if f.severity in counts:
            counts[f.severity] += 1
    return counts


def run_report(
    target_str: str,
    contract: str,
    strict: bool,
    allow_uncited: bool,
    ignore_rules: list[str],
) -> tuple[dict[str, Any], int]:
    norm_ignores: list[str] = []
    for r in ignore_rules:
        ru = r.strip().upper()
        if not ru:
            continue
        if ru == "SEC" or ru.startswith("SEC-"):
            raise _CliUsageError(
                "CLI_FORBIDDEN_IGNORE",
                f"安全规则不可忽略：{sanitize_text(ru)}",
            )
        norm_ignores.append(sanitize_text(ru))
    ignore_set = set(norm_ignores)

    target_path = Path(target_str)
    rel_label = sanitize_text(target_path.name or target_str)

    if not target_path.exists() and not target_path.is_symlink():
        raise _CliUsageError(
            "TARGET_NOT_FOUND",
            f"目标路径不存在：{sanitize_text(target_str)}",
        )

    boundary_root = target_path.parent.resolve(strict=False)
    sec_link_findings = _check_symlink_safety(target_path, boundary_root, rel_label)
    if sec_link_findings:
        rc = _compute_exit_code(sec_link_findings, strict)
        return _build_result(
            command="report",
            contract=contract,
            detected_contract=None,
            target=rel_label,
            exit_code=rc,
            files_scanned=0,
            strict=strict,
            ignored_rules=norm_ignores,
            citations_in_body=0,
            sources_in_registry=0,
            findings=sec_link_findings,
            reconciliation=None,
        ), rc

    if target_path.is_dir():
        raise _CliUsageError(
            "TARGET_IS_DIRECTORY",
            f"report 子命令要求传入 Markdown 文件而非目录：{sanitize_text(target_str)}",
        )

    raw_text, enc_findings = _read_text_safe(target_path, rel_label)
    if raw_text is None:
        rc = _compute_exit_code(enc_findings, strict)
        return _build_result(
            command="report",
            contract=contract,
            detected_contract=None,
            target=rel_label,
            exit_code=rc,
            files_scanned=0,
            strict=strict,
            ignored_rules=norm_ignores,
            citations_in_body=0,
            sources_in_registry=0,
            findings=enc_findings,
            reconciliation=None,
        ), rc

    findings: list[Finding] = list(enc_findings)
    findings.extend(scan_security(raw_text, rel_label))

    masked = mask_markdown(raw_text, mask_inline=True)
    inline_visible = mask_markdown(raw_text, mask_inline=False)
    tables = _extract_tables(masked)
    detected = _detect_report_contract(masked) if contract == "auto" else contract

    cite_findings, closure, n_cited, n_defined = _check_citations_and_registry(
        masked, tables, rel_label, allow_uncited
    )
    findings.extend(cite_findings)
    findings.extend(_check_urls_and_residue(masked, rel_label))
    findings.extend(_check_tables_schema_and_verdicts(tables, rel_label))

    arith_findings, prisma_info, audit_info = _check_prisma_and_audit_arithmetic(
        inline_visible, rel_label, contract
    )
    findings.extend(arith_findings)

    has_health = _has_source_health_section(masked, tables)
    if not has_health:
        if contract in ("comparison", "review", "audit"):
            findings.append(
                Finding(
                    rule_id="LEDGER-HEALTH-MISSING",
                    severity="error",
                    category="evidence_ledger",
                    file=rel_label,
                    line=1,
                    col=1,
                    message=f"显式 {contract} 报告缺少 Source Health / 来源健康小节。",
                    evidence=contract,
                    remediation="在报告末尾补充来源健康表，记录已查、跳过与降级源。",
                )
            )
        elif contract == "fact":
            findings.append(
                Finding(
                    rule_id="LEDGER-HEALTH-MISSING",
                    severity="warning",
                    category="evidence_ledger",
                    file=rel_label,
                    line=1,
                    col=1,
                    message="未检测到 Source Health / 来源健康小节（单点快查无降级可豁免）。",
                    evidence="fact",
                    remediation="如涉及多源或降级检索，请补充来源健康说明。",
                )
            )
        elif detected in ("comparison", "review", "audit"):
            findings.append(
                Finding(
                    rule_id="LEDGER-HEALTH-MISSING",
                    severity="warning",
                    category="evidence_ledger",
                    file=rel_label,
                    line=1,
                    col=1,
                    message=f"检测到 {detected} 类型报告但缺少 Source Health / 来源健康小节。",
                    evidence=detected,
                    remediation="在报告末尾补充来源健康表，披露跳过或受限来源。",
                )
            )

    if ignore_set:
        findings = [
            f
            for f in findings
            if f.severity == "security" or f.rule_id.upper() not in ignore_set
        ]

    rc = _compute_exit_code(findings, strict)
    return _build_result(
        command="report",
        contract=contract,
        detected_contract=detected,
        target=rel_label,
        exit_code=rc,
        files_scanned=1,
        strict=strict,
        ignored_rules=norm_ignores,
        citations_in_body=n_cited,
        sources_in_registry=n_defined,
        findings=findings,
        reconciliation={
            "citation_closure": closure,
            "prisma_s": prisma_info,
            "citation_audit": audit_info,
        },
    ), rc


def _github_slug(heading: str) -> str:
    s = heading.strip().lower()
    s = re.sub(r"[^\w\s\u4e00-\u9fff-]", "", s)
    s = re.sub(r"\s+", "-", s)
    return s


def _extract_heading_slugs(masked_text: str) -> set[str]:
    slugs: set[str] = set()
    counts: dict[str, int] = {}
    for line in masked_text.splitlines():
        m = re.match(r"^\s*#{1,6}\s+(.+?)\s*#*$", line)
        if m:
            base = _github_slug(m.group(1))
            if base in counts:
                counts[base] += 1
                slugs.add(f"{base}-{counts[base]}")
            else:
                counts[base] = 0
                slugs.add(base)
    return slugs


def run_catalog(target_str: str, strict: bool) -> tuple[dict[str, Any], int]:
    root = Path(target_str)
    rel_root_label = sanitize_text(root.name or target_str)

    if not root.exists() and not root.is_symlink():
        raise _CliUsageError(
            "TARGET_NOT_FOUND",
            f"目标技能目录不存在：{sanitize_text(target_str)}",
        )

    if root.is_symlink():
        sec_f = _check_symlink_safety(
            root, root.parent.resolve(strict=False), rel_root_label
        )
        if sec_f:
            rc = _compute_exit_code(sec_f, strict)
            return _build_result(
                command="catalog",
                contract="catalog",
                detected_contract="catalog",
                target=rel_root_label,
                exit_code=rc,
                files_scanned=0,
                strict=strict,
                ignored_rules=[],
                citations_in_body=0,
                sources_in_registry=0,
                findings=sec_f,
                reconciliation=None,
            ), rc

    if not root.is_dir():
        raise _CliUsageError(
            "TARGET_NOT_DIRECTORY",
            f"catalog 子命令要求传入技能根目录：{sanitize_text(target_str)}",
        )

    root_resolved = root.resolve(strict=True)
    findings: list[Finding] = []
    files_scanned = 0

    # 1. Walk tree without following symlinks; flag any symlink escape/loop
    pkg_files: list[Path] = []
    for dirpath, dirnames, filenames in os.walk(root_resolved, followlinks=False):
        dirnames[:] = [d for d in sorted(dirnames) if d != "__pycache__"]
        cur_dir = Path(dirpath)
        for dname in list(dirnames):
            dp = cur_dir / dname
            if dp.is_symlink():
                rel = dp.relative_to(root_resolved).as_posix()
                findings.extend(_check_symlink_safety(dp, root_resolved, rel))
                dirnames.remove(dname)
        for fname in sorted(filenames):
            fp = cur_dir / fname
            rel = fp.relative_to(root_resolved).as_posix()
            if fp.is_symlink():
                findings.extend(_check_symlink_safety(fp, root_resolved, rel))
                continue
            pkg_files.append(fp)

    doc_texts: dict[str, str] = {}
    masked_docs: dict[str, str] = {}
    for fp in pkg_files:
        rel = fp.relative_to(root_resolved).as_posix()
        if rel.startswith("tests/"):
            continue
        if fp.suffix in (".md", ".yaml", ".yml"):
            raw, enc_f = _read_text_safe(fp, rel)
            findings.extend(enc_f)
            if raw is None:
                continue
            files_scanned += 1
            findings.extend(scan_security(raw, rel))
            doc_texts[rel] = raw
            if fp.suffix == ".md":
                masked_docs[rel] = mask_markdown(raw, mask_inline=True)

    # 2. Check references/sources.md contiguity, unique https URLs (supporting nested brackets)
    sources_rel = "references/sources.md"
    defined_src_ids: set[str] = set()
    if sources_rel not in doc_texts:
        findings.append(
            Finding(
                rule_id="CAT-SRC-CONTIGUOUS",
                severity="error",
                category="catalog",
                file=sources_rel,
                line=1,
                col=1,
                message="缺少 references/sources.md 来源目录文件。",
                evidence=sources_rel,
                remediation="创建 references/sources.md 并以连续 SRC-001..SRC-NNN 单行列表编目。",
            )
        )
    else:
        src_masked = masked_docs[sources_rel]
        src_entries: list[tuple[int, int, str]] = []
        seen_src_ids: set[str] = set()
        seen_src_urls: dict[str, int] = {}
        for lineno, line in enumerate(src_masked.splitlines(), 1):
            line_links = _iter_md_links(line)
            valid_https_on_line = 0
            for col, _, url in line_links:
                if ".." in url:
                    findings.append(
                        Finding(
                            rule_id="CAT-NO-PARENT-LINK",
                            severity="error",
                            category="catalog",
                            file=sources_rel,
                            line=lineno,
                            col=col,
                            message=f"references/sources.md 禁止含 '..' 的相对链接：{sanitize_text(url)}",
                            evidence=sanitize_text(url),
                            remediation="改用反引号纯文本指代根目录文件（如 `NOTICE`）。",
                        )
                    )
                    continue
                parts = _safe_urlsplit(url)
                if (
                    parts is None
                    or parts.scheme != "https"
                    or not parts.hostname
                    or "." not in parts.hostname
                    or parts.username
                ):
                    findings.append(
                        Finding(
                            rule_id="CAT-SRC-URL-DUP",
                            severity="error",
                            category="catalog",
                            file=sources_rel,
                            line=lineno,
                            col=col,
                            message=f"references/sources.md 仅允许无凭据公开 https:// 外链：{sanitize_text(url)}",
                            evidence=sanitize_text(url),
                            remediation="使用规范公开 https:// 外链，根目录文件改用反引号纯文本。",
                        )
                    )
                    continue
                valid_https_on_line += 1
                if url in seen_src_urls:
                    findings.append(
                        Finding(
                            rule_id="CAT-SRC-URL-DUP",
                            severity="error",
                            category="catalog",
                            file=sources_rel,
                            line=lineno,
                            col=col,
                            message=f"references/sources.md 存在重复 URL（首次见第 {seen_src_urls[url]} 行）。",
                            evidence=sanitize_text(url),
                            remediation="合并重复来源条目并保持每条 URL 唯一。",
                        )
                    )
                else:
                    seen_src_urls[url] = lineno

            m_entry = re.match(r"^- (SRC-(\d+))\s+", line)
            if m_entry:
                sid = m_entry.group(1)
                digits = m_entry.group(2)
                if len(digits) != 3 or int(digits) < 1:
                    findings.append(
                        Finding(
                            rule_id="CAT-SRC-CONTIGUOUS",
                            severity="error",
                            category="catalog",
                            file=sources_rel,
                            line=lineno,
                            col=3,
                            message=f"来源编号须为三位零填充且从 001 起：{sid}",
                            evidence=sid,
                            remediation="使用 SRC-001..SRC-NNN 格式。",
                        )
                    )
                elif sid in seen_src_ids:
                    findings.append(
                        Finding(
                            rule_id="CAT-SRC-CONTIGUOUS",
                            severity="error",
                            category="catalog",
                            file=sources_rel,
                            line=lineno,
                            col=3,
                            message=f"来源编号重复：{sid}",
                            evidence=sid,
                            remediation="去重并重新连续编号。",
                        )
                    )
                if valid_https_on_line != 1:
                    findings.append(
                        Finding(
                            rule_id="CAT-SRC-URL-DUP",
                            severity="error",
                            category="catalog",
                            file=sources_rel,
                            line=lineno,
                            col=3,
                            message=f"来源条目 {sid} 必须绑定恰好 1 条有效公开 https:// URL（实得 {valid_https_on_line} 条）。",
                            evidence=sid,
                            remediation="确保每条 SRC-NNN 单行包含唯一规范 https:// 链接。",
                        )
                    )
                seen_src_ids.add(sid)
                defined_src_ids.add(sid)
                src_entries.append((lineno, int(digits), sid))

        if not src_entries:
            findings.append(
                Finding(
                    rule_id="CAT-SRC-CONTIGUOUS",
                    severity="error",
                    category="catalog",
                    file=sources_rel,
                    line=1,
                    col=1,
                    message="references/sources.md 未包含任何 `- SRC-NNN` 来源条目。",
                    evidence=sources_rel,
                    remediation="添加规范来源条目。",
                )
            )
        else:
            got_nums = [num for _, num, _ in src_entries]
            expected_nums = list(range(1, len(src_entries) + 1))
            if got_nums != expected_nums:
                findings.append(
                    Finding(
                        rule_id="CAT-SRC-CONTIGUOUS",
                        severity="error",
                        category="catalog",
                        file=sources_rel,
                        line=src_entries[0][0],
                        col=1,
                        message="references/sources.md 中的 SRC 编号不连续或存在跳号/乱序。",
                        evidence=f"count={len(src_entries)}",
                        remediation="确保编号严格为 SRC-001..SRC-NNN 连续递增。",
                    )
                )

    # 3. Check zero parent-dir links and cross-doc SRC-NNN closure (ASCII boundary)
    for rel, m_text in masked_docs.items():
        for lineno, line in enumerate(m_text.splitlines(), 1):
            for col, _, url in _iter_md_links(line):
                if ".." in url and not url.startswith(("http://", "https://")):
                    if rel != sources_rel:
                        findings.append(
                            Finding(
                                rule_id="CAT-NO-PARENT-LINK",
                                severity="error",
                                category="catalog",
                                file=rel,
                                line=lineno,
                                col=col,
                                message=f"技能包文档禁止含 '..' 的相对链接：{sanitize_text(url)}",
                                evidence=sanitize_text(url),
                                remediation="改用单跳 ./ 路径或反引号纯文本，保持单包封闭。",
                            )
                        )
            if rel != sources_rel and defined_src_ids:
                for m_s in RE_SRC_ID.finditer(line):
                    sid = f"SRC-{m_s.group(1)}"
                    if sid not in defined_src_ids:
                        findings.append(
                            Finding(
                                rule_id="CAT-SRC-DANGLING",
                                severity="error",
                                category="catalog",
                                file=rel,
                                line=lineno,
                                col=m_s.start() + 1,
                                message=f"引用了 references/sources.md 中未定义的来源编号：{sid}",
                                evidence=sid,
                                remediation="修正为有效 SRC 编号或在 sources.md 补录对应条目。",
                            )
                        )

    # 4. Require SKILL.md and check agents/openai.yaml + single-hop navigation contract
    skill_name = root_resolved.name
    skill_rel = "SKILL.md"
    if skill_rel not in doc_texts:
        findings.append(
            Finding(
                rule_id="CAT-OAI-CONTRACT",
                severity="error",
                category="catalog",
                file=skill_rel,
                line=1,
                col=1,
                message="缺少技能包入口文件 SKILL.md。",
                evidence=skill_rel,
                remediation="在技能根目录提供合法的 SKILL.md 入口文件。",
            )
        )
    else:
        m_name = re.search(
            r"^name:\s*([A-Za-z0-9_-]+)\s*$", doc_texts[skill_rel], re.MULTILINE
        )
        if m_name:
            skill_name = m_name.group(1)

    oai_rel = "agents/openai.yaml"
    if oai_rel not in doc_texts:
        findings.append(
            Finding(
                rule_id="CAT-OAI-CONTRACT",
                severity="error",
                category="catalog",
                file=oai_rel,
                line=1,
                col=1,
                message="缺少 agents/openai.yaml 宿主元数据文件。",
                evidence=oai_rel,
                remediation="补齐 agents/openai.yaml（含 interface 与 policy）。",
            )
        )
    else:
        oai_text = doc_texts[oai_rel]
        m_sd = re.search(
            r'^\s*short_description:\s*"([^"\n]*)"\s*$', oai_text, re.MULTILINE
        )
        if not m_sd:
            findings.append(
                Finding(
                    rule_id="CAT-OAI-CONTRACT",
                    severity="error",
                    category="catalog",
                    file=oai_rel,
                    line=1,
                    col=1,
                    message="agents/openai.yaml 缺少 interface.short_description 字段。",
                    evidence=oai_rel,
                    remediation="补充 ≤ 64 字符的 short_description。",
                )
            )
        elif len(m_sd.group(1)) > 64:
            findings.append(
                Finding(
                    rule_id="CAT-OAI-CONTRACT",
                    severity="warning",
                    category="catalog",
                    file=oai_rel,
                    line=oai_text[: m_sd.start()].count("\n") + 1,
                    col=1,
                    message=f"agents/openai.yaml 的 short_description 长度为 {len(m_sd.group(1))} 字符，超过 64 字符上限。",
                    evidence=sanitize_text(m_sd.group(1)),
                    remediation="精简 short_description 至 64 字符以内。",
                )
            )
        m_dp = re.search(
            r'^\s*default_prompt:\s*"([^"\n]*)"\s*$', oai_text, re.MULTILINE
        )
        if not m_dp or f"${skill_name}" not in m_dp.group(1):
            findings.append(
                Finding(
                    rule_id="CAT-OAI-CONTRACT",
                    severity="error",
                    category="catalog",
                    file=oai_rel,
                    line=1,
                    col=1,
                    message=f"agents/openai.yaml 的 default_prompt 必须包含 ${skill_name}。",
                    evidence=oai_rel,
                    remediation=f"在 default_prompt 中显式包含 ${skill_name}。",
                )
            )

    if skill_rel in masked_docs:
        linked_rel_paths: set[str] = set()
        for lineno, line in enumerate(masked_docs[skill_rel].splitlines(), 1):
            for col, _, raw_url in _iter_md_links(line):
                if raw_url.startswith(("http://", "https://", "#")):
                    continue
                target_part, _, anchor = raw_url.partition("#")
                norm_target = Path(os.path.normpath(target_part)).as_posix()
                target_fp = root_resolved / norm_target
                if not target_fp.is_file():
                    findings.append(
                        Finding(
                            rule_id="CAT-OAI-CONTRACT",
                            severity="error",
                            category="catalog",
                            file=skill_rel,
                            line=lineno,
                            col=col,
                            message=f"SKILL.md 内部链接指向不存在的文件：{sanitize_text(raw_url)}",
                            evidence=sanitize_text(raw_url),
                            remediation="修正为存在的包内文件路径。",
                        )
                    )
                    continue
                linked_rel_paths.add(norm_target)
                if anchor and norm_target in masked_docs:
                    slugs = _extract_heading_slugs(masked_docs[norm_target])
                    if anchor.lower() not in slugs and _github_slug(anchor) not in slugs:
                        findings.append(
                            Finding(
                                rule_id="CAT-OAI-CONTRACT",
                                severity="error",
                                category="catalog",
                                file=skill_rel,
                                line=lineno,
                                col=col,
                                message=f"SKILL.md 链接锚点不存在：{sanitize_text(raw_url)}",
                                evidence=sanitize_text(raw_url),
                                remediation="核对目标文件标题并修正锚点。",
                            )
                        )

        for rel in sorted(masked_docs):
            if rel.startswith(("references/", "assets/")) and rel not in linked_rel_paths:
                findings.append(
                    Finding(
                        rule_id="CAT-OAI-CONTRACT",
                        severity="error",
                        category="catalog",
                        file=rel,
                        line=1,
                        col=1,
                        message=f"包内存在未被 SKILL.md 链接的孤立文档：{rel}",
                        evidence=rel,
                        remediation="在 SKILL.md 单跳路由表中链接该文件，或移除冗余文件。",
                    )
                )
            if rel.startswith(("references/", "assets/")) and rel != sources_rel:
                for lineno, line in enumerate(masked_docs[rel].splitlines(), 1):
                    for col, _, url in _iter_md_links(line):
                        if not url.startswith(("http://", "https://")):
                            findings.append(
                                Finding(
                                    rule_id="CAT-OAI-CONTRACT",
                                    severity="error",
                                    category="catalog",
                                    file=rel,
                                    line=lineno,
                                    col=col,
                                    message=f"叶子文档禁止内部互链或回链（破坏单跳拓扑）：{sanitize_text(url)}",
                                    evidence=sanitize_text(url),
                                    remediation="移除内部超链，仅由 SKILL.md 单跳直达各叶子文档。",
                                )
                            )

    rc = _compute_exit_code(findings, strict)
    return _build_result(
        command="catalog",
        contract="catalog",
        detected_contract="catalog",
        target=rel_root_label,
        exit_code=rc,
        files_scanned=files_scanned,
        strict=strict,
        ignored_rules=[],
        citations_in_body=0,
        sources_in_registry=len(defined_src_ids),
        findings=findings,
        reconciliation=None,
    ), rc


def _sanitize_findings_for_output(findings: list[Finding]) -> list[dict[str, Any]]:
    """Global output sanitizer: clean all dynamic fields and suppress untrusted excerpts on SEC-* hits."""
    sec_files = {f.file for f in findings if f.severity == "security"}
    cleaned: list[dict[str, Any]] = []
    for f in findings:
        safe_file = sanitize_text(f.file)
        safe_msg = sanitize_text(f.message)
        safe_rem = sanitize_text(f.remediation)
        if f.severity != "security" and f.file in sec_files:
            # P0 guarantee: never echo untrusted excerpts from a file with active SEC-* hits.
            safe_ev = "[redacted]"
            # Also strip any colon-appended untrusted cell text in messages when SEC hit exists
            if "：" in safe_msg and f.rule_id in (
                "LEDGER-META-SCHEMA",
                "LEDGER-TEMPLATE-RESIDUE",
                "LEDGER-PLACEHOLDER-URL",
                "LEDGER-UNSAFE-SCHEME",
            ):
                safe_msg = safe_msg.split("：", 1)[0] + "：[redacted]"
        else:
            safe_ev = sanitize_text(f.evidence)
        cleaned.append(
            {
                "rule_id": f.rule_id,
                "severity": f.severity,
                "category": f.category,
                "file": safe_file,
                "line": f.line,
                "col": f.col,
                "message": safe_msg,
                "evidence": safe_ev,
                "remediation": safe_rem,
            }
        )
    return cleaned


def _build_result(
    *,
    command: str,
    contract: str,
    detected_contract: str | None,
    target: str,
    exit_code: int,
    files_scanned: int,
    strict: bool,
    ignored_rules: list[str],
    citations_in_body: int,
    sources_in_registry: int,
    findings: list[Finding],
    reconciliation: dict[str, Any] | None,
) -> dict[str, Any]:
    return {
        "schema_version": SCHEMA_VERSION,
        "tool": TOOL_NAME,
        "tool_version": TOOL_VERSION,
        "command": command,
        "contract": contract,
        "detected_contract": detected_contract,
        "target": sanitize_text(target),
        "exit_code": exit_code,
        "ok": exit_code == 0,
        "status": "PASS" if exit_code == 0 else "FAIL",
        "summary": {
            "files_scanned": files_scanned,
            "strict": strict,
            "ignored_rules": [sanitize_text(r) for r in ignored_rules],
            "citations_in_body": citations_in_body,
            "sources_in_registry": sources_in_registry,
            "counts": _count_severities(findings),
        },
        "findings": _sanitize_findings_for_output(findings),
        "reconciliation": reconciliation,
    }


def _build_exit2_error(
    command: str | None,
    target: str | None,
    code: str,
    message: str,
) -> dict[str, Any]:
    return {
        "schema_version": SCHEMA_VERSION,
        "tool": TOOL_NAME,
        "tool_version": TOOL_VERSION,
        "command": command or "unknown",
        "contract": "auto",
        "detected_contract": None,
        "target": sanitize_text(target) if target else "",
        "exit_code": 2,
        "ok": False,
        "status": "FAIL",
        "error": {
            "code": code,
            "message": sanitize_text(message),
        },
        "summary": {
            "files_scanned": 0,
            "strict": False,
            "ignored_rules": [],
            "citations_in_body": 0,
            "sources_in_registry": 0,
            "counts": {"security": 0, "syntax": 0, "error": 0, "warning": 0, "info": 0},
        },
        "findings": [],
        "reconciliation": None,
    }


def format_markdown(payload: dict[str, Any]) -> str:
    status = payload["status"]
    rc = payload["exit_code"]
    lines = [f"# L0 交付门禁报告（{status} · Exit {rc}）", ""]
    lines.append(
        f"- **命令**：`{payload['command']}` · **目标**：`{sanitize_text(str(payload['target']))}`"
        f" · **契约**：`{payload.get('detected_contract') or payload['contract']}`"
    )
    if "error" in payload:
        err = payload["error"]
        lines.append(
            f"- **错误**：`{err['code']}` — {sanitize_text(str(err['message']))}"
        )
        return "\n".join(lines)

    summary = payload["summary"]
    counts = summary["counts"]
    lines.append(
        f"- **统计**：files={summary['files_scanned']} · "
        f"security={counts['security']} · syntax={counts['syntax']} · "
        f"error={counts['error']} · warning={counts['warning']} · info={counts['info']}"
    )
    if summary.get("ignored_rules"):
        clean_ign = ", ".join(sanitize_text(str(r)) for r in summary["ignored_rules"])
        lines.append(f"- **已忽略规则**：`{clean_ign}`")

    findings = payload["findings"]
    if findings:
        lines.extend(["", "## 发现项", ""])
        for f in findings:
            lines.append(
                f"- **[{f['severity'].upper()}] `{f['rule_id']}`** "
                f"`{f['file']}:{f['line']}:{f['col']}` — {f['message']} "
                f"· 证据：`{f['evidence']}` · 建议：{f['remediation']}"
            )
    else:
        lines.extend(["", "未检出违规项。"])

    lines.extend(
        [
            "",
            "> 核验边界：本工具为离线只读 L0 结构与安全门禁，不联网验活链接，也不替代一手原文语义核查。",
        ]
    )
    return "\n".join(lines)


def build_parser() -> _GuardArgumentParser:
    parser = _GuardArgumentParser(
        prog="report_guard.py",
        description="Offline, read-only L0 delivery gate for research reports and skill catalog.",
        allow_abbrev=False,
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_rep = sub.add_parser(
        "report",
        help="Check a Markdown research report or evidence ledger.",
        allow_abbrev=False,
    )
    p_rep.add_argument("target", help="Path to Markdown report file.")
    p_rep.add_argument(
        "--contract",
        choices=["auto", "fact", "comparison", "review", "audit"],
        default="auto",
        help="Report contract mode (default: auto).",
    )
    p_rep.add_argument(
        "--format",
        choices=["md", "json"],
        default="md",
        help="Output format (default: md).",
    )
    p_rep.add_argument(
        "--strict",
        action="store_true",
        help="Fail with Exit 1 on warnings as well as errors.",
    )
    p_rep.add_argument(
        "--allow-uncited-sources",
        action="store_true",
        help="Allow uncited entries in the source registry.",
    )
    p_rep.add_argument(
        "--ignore-rule",
        action="append",
        default=[],
        metavar="RULE_ID",
        help="Ignore a non-security rule ID (repeatable; SEC-* is forbidden).",
    )

    p_cat = sub.add_parser(
        "catalog",
        help="Check skill package references/sources.md and packaging invariants.",
        allow_abbrev=False,
    )
    p_cat.add_argument("target", help="Path to skill directory.")
    p_cat.add_argument(
        "--format",
        choices=["md", "json"],
        default="md",
        help="Output format (default: md).",
    )
    p_cat.add_argument(
        "--strict",
        action="store_true",
        help="Fail with Exit 1 on warnings as well as errors.",
    )

    return parser


def main(argv: list[str] | None = None) -> int:
    raw_argv = list(sys.argv[1:] if argv is None else argv)
    req_format = _detect_format_from_argv(raw_argv)
    req_cmd = _detect_command_from_argv(raw_argv)
    parser = build_parser()

    try:
        ns = parser.parse_args(raw_argv)
        req_format = ns.format
        req_cmd = ns.command
        if ns.command == "report":
            payload, rc = run_report(
                target_str=ns.target,
                contract=ns.contract,
                strict=ns.strict,
                allow_uncited=ns.allow_uncited_sources,
                ignore_rules=ns.ignore_rule,
            )
        else:
            payload, rc = run_catalog(
                target_str=ns.target,
                strict=ns.strict,
            )
    except _CliUsageError as exc:
        err_payload = _build_exit2_error(req_cmd, None, exc.code, exc.message)
        if req_format == "json":
            print(json.dumps(err_payload, ensure_ascii=False, indent=2))
        else:
            print(format_markdown(err_payload), file=sys.stderr)
        return 2

    if req_format == "json":
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print(format_markdown(payload))
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
