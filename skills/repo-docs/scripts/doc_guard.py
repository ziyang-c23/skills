"""Offline, read-only documentation checks. Python 3.11+."""
import argparse
import fnmatch
import html
import json
import os
import re
import sys
import unicodedata
from functools import lru_cache
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote

MARKDOWN = {".md", ".markdown", ".mdx"}
CODE = set(".py .js .jsx .ts .tsx .go .rs .java .c .cpp .h .sh .yaml .yml .json .toml .txt".split())
SKIP = {".git", ".hg", ".svn", ".venv", "node_modules", "__pycache__", ".pytest_cache"}
PRIVATE = re.compile(
    r"(?:(?<=file://)|(?<![A-Za-z0-9._:/-]))/(?:Users|home)/[^/\s]+"
    r"|(?i:[a-z]:[\\/]Users[\\/][^\\/\s]+)"
)
CREDENTIAL_PATTERN = re.compile(
    r"-----BEGIN (?:[A-Z0-9 ]+ )?PRIVATE KEY-----|(?:gh[pousr]_|github_pat_|sk-)[\w-]{16,}"
    r"|AKIA[A-Z0-9]{16}|(?i:\bBearer\s+[\w./+=-]{12,}"
    r"|\b(?:api[_-]?key|password|secret|token|access[_-]?token)[\"']?\s*[:=]\s*"
    r"(?:[\"']|(?!(?:os\.(?:environ|getenv)|process\.env|env|config|settings|args|self)[.(\[]|undefined\b))"
    r"[\w./+=-]{8,})"
)
RESIDUE = re.compile(
    r"(?:上一轮|上次(?:对话|讨论|审阅|意见))|本轮|下一(?:轮|个?\s*PR)|这次终于|按你的要求|如前所述"
    r"|\b(?:as (?:we )?discussed|previous (?:chat|round)|next PR|reviewer said|decision #?\d+)\b", re.I
)


def clean(value):
    if PRIVATE.search(value) or CREDENTIAL_PATTERN.search(value):
        return "[redacted]"
    return "".join(c if c.isprintable() else "?" for c in value)


class Boundary(Exception):
    pass


def within(root, path):
    try:
        resolved = path.resolve()
    except RuntimeError as error:
        raise Boundary from error
    if not resolved.is_relative_to(root):
        raise Boundary
    return path


def relative(root, name):
    if not isinstance(name, str) or not name.strip() or "\x00" in name:
        raise ValueError
    if Path(name).is_absolute() or ".." in Path(name).parts or re.match(r"[A-Za-z]:|\\", name):
        raise Boundary
    return within(root, root / name)


def matches(pattern, path):
    """Match path segments, allowing ** to consume zero or more segments."""
    parts, names = pattern.split("/"), path.split("/")

    @lru_cache(None)
    def check(i, j):
        if i == len(parts):
            return j == len(names)
        if parts[i] == "**":
            return check(i + 1, j) or (j < len(names) and check(i, j + 1))
        return j < len(names) and fnmatch.fnmatchcase(names[j], parts[i]) and check(i + 1, j + 1)

    return check(0, 0)


INLINE = re.compile(
    r'!?\[((?:[^\[\]\n]|\[[^\[\]\n]*\])*)\]\(\s*(<[^>]+>|(?:[^\s()]|\([^()]*\))*)'
    r"""(?:\s+(?:"[^"\n]*"|'[^'\n]*'))?\s*\)"""
)
DEFINITION = re.compile(r"^ {0,3}\[[^\]]+\]:\s*(<[^>]+>|\S+)")
SPAN = re.compile(r"(?<!`)(`+)(?!`)(.+?)(?<!`)\1(?!`)")


class Tags(HTMLParser):
    def __init__(self):
        super().__init__()
        self.ids = set()
        self.links = []

    def handle_starttag(self, tag, attrs):
        for key, value in attrs:
            if not value:
                continue
            if key == "id" or (tag == "a" and key == "name"):
                self.ids.add(value)
            elif key in {"href", "src"}:
                self.links.append((self.getpos()[0], value))


def visible_lines(source):
    fence = None
    comment = False
    lines = source.splitlines()
    front_end = -1
    if lines and lines[0].strip() == "---":
        front_end = next((i for i, x in enumerate(lines) if i and x.rstrip() in {"---", "..."}), -1)
    in_list = False
    for index, line in enumerate(lines):
        if index <= front_end:
            yield ""
            continue
        if fence:
            if re.fullmatch(r" {0,3}" + fence + r"\s*", line):
                fence = None
            yield ""
            continue
        if not comment and (m := re.match(r"^ {0,3}(?:(`{3,})[^`]*$|(~{3,}))", line)):
            mark = m[1] or m[2]
            fence = mark[0] + "{%d,}" % len(mark)
            yield ""
            continue
        if not comment:
            item = re.match(r"^\s*(?:[-*+]|\d+[.)])\s", line)
            if line.startswith(("    ", "\t")):
                if not (in_list and item):
                    yield ""
                    continue
            elif line.strip():
                in_list = bool(item)
        out = ""
        while line:
            if comment:
                _, end, line = line.partition("-->")
                comment = not end
                continue
            start = line.find("<!--")
            if start < 0:
                out += line
                break
            span = SPAN.search(line)
            if span and span.start() < start:
                out += line[:span.end()]
                line = line[span.end():]
            else:
                out += line[:start]
                line = line[start + 4:]
                comment = True
        yield out


def slug(title):
    spans = []

    def save(match):
        spans.append(match[2])
        return f"\x00{len(spans) - 1}\x00"

    title = SPAN.sub(save, title.replace("\x00", ""))
    for _ in range(2):
        title = INLINE.sub(r"\1", title)
    title = re.sub(r"!?\[([^\]]+)\]\[[^\]]*\]", r"\1", title)
    title = re.sub(r"<[^>]*>|(?<!\w)_+|_+(?!\w)", "", title)
    title = re.sub("\x00([0-9]+)\x00", lambda m: spans[int(m[1])], title)
    return "".join("-" if c == " " else c for c in html.unescape(title).strip().lower()
                   if c in " -_" or unicodedata.category(c)[0] in "LMN")


def parse(source):
    tags = Tags()
    headings = set()
    counts = {}
    previous = ""
    for number, line in enumerate(visible_lines(source), 1):
        masked = SPAN.sub("CODE", line)
        tags.feed(masked + "\n")
        for match in INLINE.finditer(masked):
            # A linked badge has two independent destinations.
            for link in (match, *INLINE.finditer(match[1])):
                tags.links.append((number, html.unescape(link[2].strip("<>"))))
        if m := DEFINITION.match(masked):
            tags.links.append((number, html.unescape(m[1].strip("<>"))))
        title = None
        if m := re.match(r"^ {0,3}#{1,6}[ \t]+(.*)", line):
            title = re.sub(r"\s+#+\s*$", "", m[1])
        elif previous and re.fullmatch(r" {0,3}(?:=+|-+)\s*", line):
            title = previous
        previous = line.strip() if title is None else ""
        if title is not None:
            base = candidate = slug(title)
            while candidate in headings:
                counts[base] = counts.get(base, 0) + 1
                candidate = f"{base}-{counts[base]}"
            headings.add(candidate)
    tags.close()
    return headings | tags.ids, sorted(tags.links)


def target(root, source, raw):
    name, sep, fragment = raw.partition("#")
    name = unquote(name.partition("?")[0])
    if re.match(r"(?i)file:|[a-z]:[\\/]|\\", name):
        raise Boundary
    if name.startswith("//") or re.match(r"^[a-zA-Z][\w+.-]*:", name):
        return None
    if name.startswith("/") or "\x00" in name:
        raise Boundary
    path = within(root, source.parent / name) if name else source
    return path.resolve(), unquote(fragment) if sep else None


def policy(args, root):
    if args.policy is not None:
        path = relative(root, args.policy)
    else:
        for candidate in ("scripts/doc-policy.json", ".agents/doc-policy.json", "doc-policy.json"):
            path = relative(root, candidate)
            if path.exists() or path.is_symlink():
                break
    data = {}
    if args.policy is not None or path.exists() or path.is_symlink():
        if not path.is_file():
            raise ValueError
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict) or set(data) - {"version", "hard_limits", "soft_limits"}:
            raise ValueError
        if type(data.get("version", 1)) is not int or data.get("version", 1) != 1:
            raise ValueError
    limits = []
    for key, overrides in (("hard_limits", args.hard), ("soft_limits", args.soft)):
        group = data.get(key, {})
        if not isinstance(group, dict):
            raise ValueError
        for name, limit in group.items():
            relative(root, name)
            if type(limit) is not int or limit <= 0:
                raise ValueError
        for item in overrides:
            name, value = item.rsplit("=", 1)
            relative(root, name)
            if not value.isdecimal() or int(value) <= 0:
                raise ValueError
            group[name] = int(value)
        limits.append({Path(k).as_posix(): v for k, v in group.items()})
    return limits


def raise_walk_error(error):
    raise error


class Guard:
    def __init__(self, args):
        self.args = args
        self.root = Path(args.root).resolve(strict=True)
        if not self.root.is_dir():
            raise ValueError
        self.code = 0
        self.findings = []
        self.files = {}
        self.external = 0

    def report(self, code, kind, path=None, line=0, **details):
        self.code = max(self.code, code)
        location = clean(path.relative_to(self.root).as_posix()) if path else "."
        self.findings.append(dict(kind=kind, path=location, line=line, **details))

    def read(self, path):
        try:
            return path.read_text(encoding="utf-8")
        except (OSError, UnicodeError):
            self.report(2, "READ_ERROR", path)
            return None

    def walk(self):
        for directory, dirs, files in os.walk(self.root, onerror=raise_walk_error):
            dirs[:] = sorted(set(dirs) - SKIP)
            file_names = set(files)
            for name in dirs + sorted(files):
                path = Path(directory) / name
                try:
                    within(self.root, path)
                except Boundary:
                    self.report(4, "OUTSIDE_ROOT", path)
                    continue
                if name in file_names and path.is_file():
                    yield path

    def links(self):
        old = {relative(self.root, p).resolve() for p in self.args.inbound}
        for path in self.walk():
            if path.suffix.lower() in MARKDOWN and (text := self.read(path)) is not None:
                self.files[path] = parse(text)
        for source, (_, links) in self.files.items():
            for line, raw in links:
                if not raw:
                    self.report(1, "BROKEN_LINK", source, line)
                    continue
                try:
                    result = target(self.root, source, raw)
                    if result is None:
                        self.external += 1
                        continue
                    path, fragment = result
                    dest = path
                    if path.is_dir():
                        names = sorted(p.name for p in path.iterdir() if p.name.lower() == "readme.md")
                        filename = "README.md" if "README.md" in names or not names else names[0]
                        dest = within(self.root, path / filename)
                except Boundary:
                    self.report(4, "OUTSIDE_ROOT", source, line)
                    continue
                if any(path.is_relative_to(p) or dest.resolve() == p for p in old):
                    self.report(0, "INBOUND", source, line, target=clean(path.relative_to(self.root).as_posix()),
                                fragment=clean(fragment or ""))
                if not dest.is_file():
                    self.report(1, "MISSING_README" if path.is_dir() else "BROKEN_LINK", source, line)
                elif fragment == "":
                    self.report(1, "EMPTY_ANCHOR", source, line)
                elif fragment and dest.suffix.lower() in MARKDOWN:
                    if fragment == "top" or ("?plain=1#" in raw and re.fullmatch(r"L[0-9]+(-L[0-9]+)?", fragment)):
                        continue
                    parsed = self.files.get(dest)
                    if parsed is None:
                        text = self.read(dest)
                        if text is None:
                            continue
                        parsed = parse(text)
                    if fragment not in parsed[0]:
                        self.report(1, "BROKEN_ANCHOR", source, line)

    def budget(self):
        hard, soft = policy(self.args, self.root)
        paths = {p for p in self.walk() if p.suffix.lower() in MARKDOWN
                 or any(matches(pattern, p.relative_to(self.root).as_posix()) for pattern in soft)}
        for name in sorted(hard):
            path = relative(self.root, name)
            if not path.is_file():
                self.report(1, "MISSING_BUDGET_FILE", path)
            else:
                paths.add(path)
        for path in sorted(paths):
            name = path.relative_to(self.root).as_posix()
            text = self.read(path)
            if text is None:
                continue
            count = sum(not c.isspace() for c in text)
            self.files[path] = count
            self.report(0, "COUNT", path, count=count)
            if name in hard and count > hard[name]:
                self.report(1, "HARD_LIMIT", path, count=count, limit=hard[name])
            for pattern, limit in sorted(soft.items()):
                if count > limit and matches(pattern, name):
                    self.report(0, "SOFT_LIMIT", path, count=count, limit=limit, advisory_only=True)

    def residue(self):
        suffixes = MARKDOWN | CODE if self.args.include_code else MARKDOWN
        for path in self.walk():
            if path.suffix.lower() not in suffixes:
                continue
            text = self.read(path)
            if text is None:
                continue
            self.files[path] = True
            for number, line in enumerate(text.splitlines(), 1):
                for pattern, kind in ((PRIVATE, "PRIVATE_PATH"), (CREDENTIAL_PATTERN, "CREDENTIAL"), (RESIDUE, "RESIDUE")):
                    if pattern.search(line):
                        advisory = pattern is RESIDUE
                        self.report(0 if advisory else 4, kind, path, number, advisory_only=advisory)


class Parser(argparse.ArgumentParser):
    def error(self, message):
        # Argument values can contain private absolute paths.
        self.print_usage(sys.stderr)
        self.exit(2, "Invalid arguments. See --help.\n")


def main():
    parser = Parser(description=__doc__, allow_abbrev=False)
    commands = parser.add_subparsers(dest="command", required=True)
    for command in ("links", "budget", "residue"):
        sub = commands.add_parser(command, allow_abbrev=False)
        sub.add_argument("--root", default=".")
        sub.add_argument("--format", choices=("text", "json"), default="text")
        if command == "links":
            sub.add_argument("--inbound", action="append", default=[])
        if command == "budget":
            sub.add_argument("--policy")
            for flag in ("--hard", "--soft"):
                sub.add_argument(flag, action="append", default=[], metavar="PATH=N")
        if command == "residue":
            sub.add_argument("--include-code", action="store_true")
    args = parser.parse_args()
    try:
        guard = Guard(args)
    except (OSError, ValueError, RuntimeError):
        print("Invalid root", file=sys.stderr)
        return 2
    try:
        getattr(guard, args.command)()
    except Boundary:
        guard.report(4, "OUTSIDE_ROOT")
    except (OSError, ValueError, RuntimeError):
        guard.report(2, "CONFIG_OR_READ_ERROR")
    result = dict(command=args.command, exit_code=guard.code, scanned=len(guard.files),
                  skipped_external=guard.external, findings=guard.findings)
    if args.format == "json":
        print(json.dumps(result, ensure_ascii=False))
    else:
        for item in guard.findings:
            extras = " ".join(f"{k}={v}" for k, v in item.items() if k not in {"path", "line", "kind"})
            print(f"{item['path']}:{item['line']} {item['kind']} {extras}".rstrip())
        print(f"{args.command} scanned={len(guard.files)} skipped_external={guard.external} exit={guard.code}")
    return guard.code


if __name__ == "__main__":
    sys.exit(main())
