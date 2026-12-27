#!/usr/bin/env python3
"""Read-only validator for paired bilingual Markdown sources and built artifacts.

Zero third-party dependencies (Python 3.11+ standard library only).

Exit codes
----------
    0 : Validation passed (no errors; no warnings under --strict).
    1 : Source, link, symlink, or artifact validation errors found.
    2 : CLI argument error, invalid format list, missing file, or invalid UTF-8.

Usage
-----
    python3 scripts/check_bilingual.py <input.md | dir>
        [--output-dir DIR] [--formats html,pdf] [--artifacts] [--single-file]
        [--shared-assets-dir DIR ...] [--json] [--strict]
"""

from __future__ import annotations

import argparse
from html.parser import HTMLParser
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Iterable

sys.path.insert(0, str(Path(__file__).resolve().parent))
from build_bilingual import (  # noqa: E402
    BilingualError,
    CJK_RE,
    Document,
    IMAGE_LINK_RE,
    ImagePathEscapeError,
    LATIN_RE,
    PLACEHOLDER_RE,
    UnsafeImageSchemeError,
    classify_and_resolve_image,
    extract_image_targets,
    parse_document,
    resolve_input_source,
    strip_code_segments,
)

_REFERENCE_SECTION_RE = re.compile(
    r"^(?:\d+\.?\s*)?(?:references|bibliography|参考文献)\b", re.IGNORECASE
)
_MATH_STRIP_RE = re.compile(
    r"(?<!\\)\$\$.+?(?<!\\)\$\$|\\\[.+?\\\]|(?<!\\)\$(?!\$)[^\n$]+?(?<!\\)\$|\\\(.+?\\\)",
    re.DOTALL,
)
_CSS_URL_RE = re.compile(r"url\(\s*['\"]?([^)'\"\s]+)['\"]?\s*\)", re.IGNORECASE)


class _SingleFileHtmlInspector(HTMLParser):
    """Read-only HTML inspector verifying zero external stylesheet/script/font/local-image links."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.errors: list[str] = []
        self.warnings: list[str] = []
        self._in_style = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag_l = tag.lower()
        attr_map = {k.lower(): (v or "") for k, v in attrs}
        if tag_l == "style":
            self._in_style = True
            return
        if tag_l == "link":
            href = attr_map.get("href", "").strip()
            rel = attr_map.get("rel", "").lower()
            if href and ("stylesheet" in rel or not href.startswith("#")):
                self.errors.append(f"single-file HTML has external <link> reference: {href}")
        elif tag_l == "script":
            src = attr_map.get("src", "").strip()
            if src:
                self.errors.append(f"single-file HTML has external <script> reference: {src}")
        elif tag_l == "img":
            src = attr_map.get("src", "").strip()
            if not src:
                self.errors.append("single-file HTML has empty <img src>")
            elif src.lower().startswith("data:image/"):
                pass
            elif src.lower().startswith(("http://", "https://")):
                self.warnings.append(
                    f"single-file HTML retains external remote image URL: {src}"
                )
            else:
                self.errors.append(
                    f"single-file HTML has non-inlined local image reference: {src}"
                )

    def handle_endtag(self, tag: str) -> None:
        if tag.lower() == "style":
            self._in_style = False

    def handle_data(self, data: str) -> None:
        if not self._in_style:
            return
        for match in _CSS_URL_RE.finditer(data):
            target = match.group(1).strip()
            if not target.lower().startswith("data:") and not target.startswith("#"):
                self.errors.append(
                    f"single-file HTML has external CSS url() reference: {target}"
                )


def _check_single_file_html(html_path: Path) -> tuple[list[str], list[str]]:
    try:
        content = html_path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        return [f"failed to read HTML artifact {html_path}: {exc}"], []
    inspector = _SingleFileHtmlInspector()
    inspector.feed(content)
    inspector.close()
    return inspector.errors, inspector.warnings


class _CliArgumentError(Exception):
    """Raised when CLI parsing fails so --json mode still emits valid JSON."""


class _JsonFriendlyParser(argparse.ArgumentParser):
    def error(self, message: str) -> None:
        raise _CliArgumentError(message)


def _strip_prose_noise(text: str) -> str:
    """Remove code, math, and image links before measuring prose length."""
    no_code = strip_code_segments(text)
    no_math = _MATH_STRIP_RE.sub(" ", no_code)
    no_imgs = IMAGE_LINK_RE.sub(" ", no_math)
    return no_imgs.strip()


def _is_reference_section(heading_en: str, heading_zh: str) -> bool:
    return bool(
        _REFERENCE_SECTION_RE.search(heading_en.strip())
        or _REFERENCE_SECTION_RE.search(heading_zh.strip())
    )


def _check_images(
    document: Document, shared_assets_dirs: Iterable[Path] = ()
) -> list[str]:
    """Verify local image existence, URL schemes, and root-boundary containment (read-only)."""
    errors: list[str] = []
    base = document.source_path.parent.resolve()

    for pair in document.pairs:
        for text in (pair.en, pair.zh):
            for raw in extract_image_targets(text):
                try:
                    kind, _resolved = classify_and_resolve_image(
                        raw, base, shared_assets_dirs=shared_assets_dirs
                    )
                except (ImagePathEscapeError, UnsafeImageSchemeError) as exc:
                    errors.append(f"{exc} (line {pair.line})")
                    continue
                if kind == "missing":
                    errors.append(f"missing image: {raw} (line {pair.line})")
    return errors


def _pdf_pages(path: Path) -> int | None:
    pdfinfo = shutil.which("pdfinfo")
    if not pdfinfo:
        return None
    result = subprocess.run([pdfinfo, str(path)], capture_output=True, text=True)
    if result.returncode != 0:
        return None
    match = re.search(r"^Pages:\s+(\d+)", result.stdout, re.MULTILINE)
    return int(match.group(1)) if match else None


def check(
    document: Document,
    artifacts: bool = False,
    output_dir: Path | None = None,
    formats: Iterable[str] = ("html", "pdf"),
    shared_assets_dirs: Iterable[Path] = (),
    single_file: bool = False,
) -> tuple[list[str], list[str], dict[str, object]]:
    """Run all read-only structural and optional artifact checks."""
    errors: list[str] = []
    warnings: list[str] = []
    meta = document.meta

    if not meta.get("title_en"):
        warnings.append("front matter has no title_en")
    if not meta.get("title_zh"):
        warnings.append("front matter has no title_zh")
    if meta.get("layout", "split") not in ("split", "stacked"):
        errors.append("front matter layout must be 'split' or 'stacked'")
    if meta.get("source_lang", "en") not in ("en", "zh"):
        errors.append("front matter source_lang must be 'en' or 'zh'")

    if not document.sections:
        errors.append("no sections found")
    if not document.pairs:
        errors.append("no bilingual pairs found")

    english_words = 0
    chinese_chars = 0

    for section in document.sections:
        is_ref_section = False
        if section.heading is None:
            warnings.append("a section has no '## English / 中文' heading")
        else:
            heading = section.heading
            is_ref_section = _is_reference_section(heading.en, heading.zh)
            if not heading.en or not heading.zh:
                errors.append(f"empty heading near line {heading.line}")
            elif (
                heading.en == heading.zh
                and LATIN_RE.search(heading.zh)
                and not CJK_RE.search(heading.zh)
            ):
                warnings.append(
                    f"heading has no Chinese half near line {heading.line}: {heading.en!r}"
                )
            if not section.pairs:
                warnings.append(f"section has no EN/ZH pairs: {heading.en!r}")

        for pair in section.pairs:
            en = pair.en.strip()
            zh = pair.zh.strip()
            english_words += len(en.split())
            chinese_chars += len(CJK_RE.findall(zh))
            if not en or not zh:
                errors.append(f"empty pair near line {pair.line}")
                continue

            en_prose = strip_code_segments(en)
            zh_prose = strip_code_segments(zh)

            for label, prose in (("EN", en_prose), ("ZH", zh_prose)):
                match = PLACEHOLDER_RE.search(prose)
                if match:
                    errors.append(
                        f"placeholder {match.group(1)!r} in {label} block near line {pair.line}"
                    )

            if re.match(r"^#{1,6}\s", en_prose.lstrip()) or re.match(
                r"^#{1,6}\s", zh_prose.lstrip()
            ):
                warnings.append(
                    f"heading inside a pair near line {pair.line}; move it outside the pair"
                )

            if not is_ref_section:
                en_clean = _strip_prose_noise(en)
                zh_clean = _strip_prose_noise(zh)
                en_word_count = len(re.findall(r"[A-Za-z0-9]+", en_clean))
                zh_cjk_count = len(CJK_RE.findall(zh_clean))
                if en_word_count >= 15 and zh_cjk_count < max(4, en_word_count * 0.12):
                    warnings.append(
                        f"Chinese prose unusually short near line {pair.line}: "
                        f"{zh_cjk_count} CJK chars for {en_word_count} English prose words"
                    )

    errors.extend(_check_images(document, shared_assets_dirs=shared_assets_dirs))

    artifacts_info: dict[str, object] = {}
    if artifacts:
        art_dir = (output_dir or document.source_path.parent).resolve()
        stem = document.source_path.stem
        fmt_map = {
            "md": document.source_path.name,
            "html": f"{stem}.html",
            "pdf": f"{stem}.pdf",
        }
        for fmt in formats:
            filename = fmt_map[fmt]
            path = art_dir / filename
            if not path.is_file() or path.stat().st_size == 0:
                errors.append(f"requested artifact missing or empty: {path}")
                continue
            artifacts_info[filename] = path.stat().st_size
            if fmt == "html" and single_file:
                sf_errors, sf_warnings = _check_single_file_html(path)
                errors.extend(sf_errors)
                warnings.extend(sf_warnings)
                artifacts_info["single_file_verified"] = len(sf_errors) == 0
            if fmt == "pdf":
                pages = _pdf_pages(path)
                if pages is not None:
                    artifacts_info["pdf_pages"] = pages

    summary: dict[str, object] = {
        "status": "ok" if not errors else "error",
        "source": str(document.source_path),
        "sections": len(document.sections),
        "pairs": len(document.pairs),
        "english_words": english_words,
        "chinese_characters": chinese_chars,
        "errors": len(errors),
        "warnings": len(warnings),
        "artifacts": artifacts_info,
    }
    return errors, warnings, summary


def build_parser() -> _JsonFriendlyParser:
    parser = _JsonFriendlyParser(
        description="Read-only validator for a paired bilingual paper Markdown source",
        allow_abbrev=False,
    )
    parser.add_argument(
        "source",
        type=Path,
        help="Path to paired bilingual Markdown file or directory containing bilingual.md",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        help="Directory where built artifacts reside (default: source parent directory)",
    )
    parser.add_argument(
        "--formats",
        default="html,pdf",
        help="Comma-separated artifact formats to check with --artifacts (md,html,pdf; default: html,pdf)",
    )
    parser.add_argument(
        "--artifacts",
        action="store_true",
        help="Verify requested built artifacts exist and are nonempty (errors if missing)",
    )
    parser.add_argument(
        "--single-file",
        action="store_true",
        help="With --artifacts and html format, verify the built HTML has no external CSS/JS/font/local-image links",
    )
    parser.add_argument(
        "--shared-assets-dir",
        action="append",
        type=Path,
        default=[],
        help="Allowed shared figure directory for symlink boundary checks (repeatable)",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Print structured JSON output (including on Exit 2 errors)",
    )
    parser.add_argument(
        "--strict",
        action="store_true",
        help="Promote warnings to errors (Exit 1)",
    )
    return parser


def _emit_error(message: str, as_json: bool, exit_code: int, source: str | None = None) -> int:
    if as_json:
        payload = {
            "status": "error",
            "source": source,
            "sections": 0,
            "pairs": 0,
            "english_words": 0,
            "chinese_characters": 0,
            "errors": 1,
            "warnings": 0,
            "artifacts": {},
            "error_messages": [message],
            "warning_messages": [],
        }
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print(f"ERROR: {message}", file=sys.stderr)
    return exit_code


def main(argv: list[str] | None = None) -> int:
    raw_argv = sys.argv[1:] if argv is None else list(argv)
    want_json = "--json" in raw_argv
    parser = build_parser()

    try:
        args = parser.parse_args(raw_argv)
    except _CliArgumentError as exc:
        return _emit_error(str(exc), as_json=want_json, exit_code=2)
    except SystemExit as exc:
        code = exc.code if isinstance(exc.code, int) else 2
        if code == 0:
            return 0
        return _emit_error("invalid command-line arguments", as_json=want_json, exit_code=2)

    fmt_list = [item.strip().lower() for item in args.formats.split(",") if item.strip()]
    unknown_fmts = sorted(set(fmt_list) - {"md", "html", "pdf"})
    if not fmt_list or unknown_fmts:
        msg = (
            f"invalid --formats value: {', '.join(unknown_fmts)}"
            if unknown_fmts
            else "--formats cannot be empty"
        )
        return _emit_error(msg, as_json=args.json, exit_code=2, source=str(args.source))

    try:
        resolved_source = resolve_input_source(args.source)
    except BilingualError as exc:
        return _emit_error(str(exc), as_json=args.json, exit_code=2, source=str(args.source))

    try:
        text = resolved_source.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        return _emit_error(
            f"failed to read source {resolved_source}: {exc}",
            as_json=args.json,
            exit_code=2,
            source=str(resolved_source),
        )

    try:
        document = parse_document(text, resolved_source)
    except BilingualError as exc:
        return _emit_error(str(exc), as_json=args.json, exit_code=1, source=str(resolved_source))

    errors, warnings, summary = check(
        document,
        artifacts=args.artifacts,
        output_dir=args.output_dir,
        formats=fmt_list,
        shared_assets_dirs=args.shared_assets_dir,
        single_file=args.single_file,
    )
    if args.strict and warnings:
        errors.extend(f"strict: {warning}" for warning in warnings)
        summary["errors"] = len(errors)
        summary["status"] = "error"

    if args.json:
        print(
            json.dumps(
                {**summary, "error_messages": errors, "warning_messages": warnings},
                ensure_ascii=False,
                indent=2,
            )
        )
    else:
        print(f"source:             {summary['source']}")
        print(f"sections:           {summary['sections']}")
        print(f"pairs:              {summary['pairs']}")
        print(f"english words:      {summary['english_words']}")
        print(f"chinese characters: {summary['chinese_characters']}")
        if summary["artifacts"]:
            print(f"artifacts:          {summary['artifacts']}")
        for warning in warnings:
            print(f"WARN  {warning}")
        for error in errors:
            print(f"ERROR {error}")
        print("OK" if not errors else f"FAILED ({len(errors)} error(s))")

    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
