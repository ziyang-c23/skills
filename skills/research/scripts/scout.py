"""Read-only multi-source research client. Python 3.11+."""

import argparse
import base64
import gzip
import hashlib
import html
import io
import ipaddress
import json
import math
import os
import re
import shutil
import socket
import sqlite3
import subprocess
import sys
import threading
import time
import unicodedata
import urllib.error as errors
import urllib.request as http
import xml.etree.ElementTree as ET
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime, timedelta
from difflib import SequenceMatcher
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import parse_qsl, quote, urlencode, urlsplit, urlunsplit


class IncompatibleSource(ValueError):
    pass


class UnsafePath(ValueError):
    pass


def safe_path(path):
    p = Path(path).expanduser().absolute()
    if ".." in p.parts or any(part.is_symlink() for part in (*reversed(p.parents), p)):
        raise UnsafePath
    return p


def temp_root():
    root = os.getenv("TMPDIR")
    if root and Path(root).is_absolute() and root != "/":
        try:
            candidate = safe_path(root)
            if candidate.is_dir() and candidate.parent != candidate:
                return candidate
        except (ValueError, OSError):
            pass
    return Path.home() / "tmp"


TMP = temp_root()
SECRET = re.compile(
    r"cookie|authorization|headers?|token|session|password|api[-_]?key|signature|credential|secret|access[-_]?key|^sig$",
    re.IGNORECASE,
)
URL = re.compile(r"""https?://[^\s<>"']+""", re.IGNORECASE)
ENV = (
    "OPENALEX_API_KEY",
    "GH_TOKEN",
    "GITHUB_TOKEN",
    "SEMANTIC_SCHOLAR_API_KEY",
    "S2_API_KEY",
    "HF_TOKEN",
    "RESEARCH_CONTACT_EMAIL",
)


def clean_url(url):
    try:
        u = urlsplit(url)
        if u.scheme not in ("http", "https") or not u.hostname:
            return ""
        params = [
            (k, v)
            for k, v in parse_qsl(u.query)
            if k.lower() in ("id", "v", "p", "page", "story", "item", "q")
            and not SECRET.search(v)
        ]
        return urlunsplit(
            (u.scheme, u.netloc.split("@")[-1].lower(), u.path, urlencode(params), "")
        )
    except ValueError:
        return ""


def sanitize(x):
    if isinstance(x, dict):
        return {k: sanitize(v) for k, v in x.items() if not SECRET.search(str(k))}
    if isinstance(x, (list, tuple)):
        return [sanitize(v) for v in x]
    if isinstance(x, float) and not math.isfinite(x):
        return str(x)
    if not isinstance(x, str):
        return x
    x = re.sub(
        r"(?:(?i:file://)|(?<![\w/]))/(?:Users|home|private|var/folders)/[^\s]+",
        "[private path]",
        x,
    )
    for key in ENV:
        if value := os.getenv(key):
            x = x.replace(value, "[redacted]")
    x = URL.sub(lambda m: clean_url(m[0]), x)
    # A spaced colon after a topic word can introduce a subtitle.
    x = re.sub(
        r"(?i)\b(?:sk-|gh[pousr]_|github_pat_|hf_)[a-z0-9_-]{12,}", "[redacted]", x
    )
    x = re.sub(
        r"(?i)(\b(?:authorization|proxy-authorization)\s*:\s*(?:(?:basic|bearer|token)\s+)?|\bbearer\s+)[^\s,;]+",
        r"\1[redacted]",
        x,
    )
    x = re.sub(
        r'(?i)(\b(?:set-)?cookie\s*:\s*)(?:[^\s;=]+=(?:"[^"\r\n]*"|[^\s;]*)(?:;\s*)?)+',
        r"\1[redacted] ",
        x,
    )
    x = re.sub(
        r'(?i)(["\x27][\w-]*(?:token|session|secret|password|cookie|authorization|api[-_]?key|credential|signature)[\w-]*["\x27]\s*:\s*|'
        r"\b[\w-]*(?:token|session|secret|password|cookie|authorization|api[-_]?key|credential|signature)\s*(?:=\s*|:(?=\S))|"
        r"\b(?:x-api-key|api[-_]?key|access_token|xsec_token|client_secret)\s*:\s*)"
        r'(?:"(?:\\.|[^"\\])*"|\x27[^\x27]*\x27|[^\s,;]+)',
        r"\1[redacted]",
        x,
    )
    x = re.sub(
        r"(?im)(\b(?:password|token|session|secret)\s*:\s+)([^\s,;]+)(?=[ \t]*$)",
        r"\1[redacted]",
        x,
    )
    return re.sub(r"[\x00-\x08\x0b-\x1f\x7f]", "", x)


class Unavailable(Exception):
    pass


class NotFound(Exception):
    pass


class Skip(Exception):
    pass


lock = threading.Lock()
cooling = {}
last = {}
strikes = defaultdict(int)
slots = defaultdict(lambda: threading.BoundedSemaphore(2))
slots["arxiv.org"] = threading.BoundedSemaphore(1)
serial = threading.Semaphore(1)
clock = threading.local()
interval = {
    "arxiv.org": 3,
    "api.openalex.org": 2,
    "api.semanticscholar.org": 2,
    "api.github.com": 6,
    "efts.sec.gov": 0.15,
    "data.sec.gov": 0.15,
}


def remaining():
    left = getattr(clock, "end", time.monotonic() + 25) - time.monotonic()
    if left <= 0:
        raise Unavailable("timeout")
    return left


def attempt(source, fn, timeout=25):
    with lock:
        if cooling.get(source, 0) > time.monotonic():
            return "skipped", "cooling down"
    clock.end = time.monotonic() + timeout
    try:
        result = fn()
        remaining()
        return "ok", result
    except Skip as e:
        return "skipped", str(e)
    except NotFound:
        return "not-found", "not-found"
    except (Unavailable, OSError, subprocess.TimeoutExpired) as e:
        with lock:
            cooling[source] = time.monotonic() + 300
        return "unavailable", str(e) if isinstance(
            e, Unavailable
        ) else "transport_error"
    except Exception:  # noqa: BLE001 - isolate malformed provider data without echoing it
        return "unavailable", "parse_error"


class NoRedirect(http.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def fetch(url, body=None, headers=None, cap=8_000_000):
    host = urlsplit(url).hostname
    if (
        urlsplit(url).scheme != "https"
        or not host
        or urlsplit(url).username is not None
    ):
        raise Skip("unsafe URL")
    h = {
        "User-Agent": "ResearchScout/1.1",
        "Accept-Encoding": "gzip",
        **(headers or {}),
    }
    if body is not None:
        h["Content-Type"] = "application/json"
    req = http.Request(url, json.dumps(body).encode() if body is not None else None, h)
    if host == "export.arxiv.org":
        host = "arxiv.org"
    with lock:
        gate = slots[host]
    if not gate.acquire(timeout=remaining()):
        raise Unavailable("timeout")
    try:
        for trial in range(2):
            with lock:
                if cooling.get(host, 0) > time.monotonic():
                    raise Unavailable("http_429_circuit_open")
                start = max(
                    last.get(host, 0) + interval.get(host, 0.3), time.monotonic()
                )
                delay = start - time.monotonic()
                if delay >= remaining():
                    raise Unavailable("timeout")
                last[host] = start
            time.sleep(max(0, delay))
            try:
                with http.build_opener(NoRedirect).open(
                    req, timeout=remaining()
                ) as response:
                    if response.status == 202:
                        raise Unavailable("bot_challenge")
                    raw = response.read(cap)
                    if raw.startswith(b"\x1f\x8b"):
                        raw = gzip.GzipFile(fileobj=io.BytesIO(raw)).read(cap)
                    with lock:
                        strikes[host] = 0
                    return raw.decode("utf8", "replace")
            except errors.HTTPError as e:
                with lock:
                    strikes[host] = strikes[host] + 1 if e.code == 429 else 0
                    if strikes[host] >= 2:
                        cooling[host] = time.monotonic() + 300
                if e.code == 404:
                    raise NotFound from None
                if e.code not in (429, 503):
                    raise Unavailable(f"http_{e.code}") from None
                if trial or cooling.get(host, 0) > time.monotonic():
                    raise Unavailable("rate_limited") from None
                try:
                    value = (e.headers or {}).get("Retry-After", "3").strip()
                    if value.isdecimal():
                        wait = int(value)
                    else:
                        retry = parsedate_to_datetime(value)
                        wait = max(0, (retry - datetime.now(UTC)).total_seconds())
                except (AttributeError, TypeError, ValueError, OverflowError):
                    raise Unavailable("rate_limited") from None
                if wait >= remaining():
                    with lock:
                        cooling[host] = time.monotonic() + min(wait, 10**12)
                    raise Unavailable("rate_limited") from None
                time.sleep(wait)
    finally:
        gate.release()


def api(url, params=None, body=None):
    host = urlsplit(url).hostname
    headers = {}
    params = dict(params or {})
    email = os.getenv("RESEARCH_CONTACT_EMAIL")
    if host == "api.openalex.org" and os.getenv(ENV[0]):
        params["api_key"] = os.getenv(ENV[0])
    if host == "api.crossref.org" and email:
        params["mailto"] = email
    if host.endswith(".sec.gov"):
        if not email or not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
            raise Skip("contact required")
        headers["User-Agent"] = "ResearchScout/1.1 " + email
    if host == "api.dblp.org":
        headers["Accept"] = "application/json"
    if host == "api.github.com":
        headers.update(
            {
                "Accept": "application/vnd.github+json",
                "X-GitHub-Api-Version": "2022-11-28",
            }
        )
    if host == "api.semanticscholar.org" and (
        key := os.getenv(ENV[3]) or os.getenv(ENV[4])
    ):
        headers["x-api-key"] = key
    key = {
        "api.github.com": os.getenv(ENV[1]) or os.getenv(ENV[2]),
        "huggingface.co": os.getenv(ENV[5]),
    }.get(host)
    if key:
        headers["Authorization"] = "Bearer " + key
    raw = fetch(url + ("?" + urlencode(params) if params else ""), body, headers)
    if raw.lstrip().startswith("<"):
        raise Unavailable("invalid_json")
    return json.loads(raw)


def cli(tool, *args):
    exe = shutil.which(tool)
    if not exe:
        raise Skip(tool + " not installed")
    try:
        safe_path(TMP)
    except UnsafePath:
        raise Skip("unsafe temporary directory") from None
    TMP.mkdir(exist_ok=True)
    if not serial.acquire(timeout=remaining()):
        raise Unavailable("timeout")
    try:
        p = subprocess.run(
            [exe, *args],
            env={
                **{
                    k: os.environ[k]
                    for k in ("PATH", "HOME", "LANG", "LC_ALL", "XDG_CONFIG_HOME")
                    if k in os.environ
                },
                **(
                    {
                        k: os.environ[k]
                        for k in ("GH_TOKEN", "GITHUB_TOKEN", "GH_CONFIG_DIR")
                        if k in os.environ
                    }
                    if tool == "gh"
                    else {}
                ),
                "GH_PROMPT_DISABLED": "1",
                "TMPDIR": str(TMP),
            },
            check=False,
            capture_output=True,
            timeout=remaining(),
            stdin=subprocess.DEVNULL,
        )
        try:
            data = json.loads(p.stdout)
        except ValueError:
            raise Unavailable("cli_error") from None
        if isinstance(data, dict) and data.get("ok") is False:
            if str((data.get("error") or {}).get("code")).endswith("NOT_FOUND"):
                raise NotFound
            raise Unavailable("cli_error")
        if p.returncode:
            raise Unavailable("cli_error")
        return data.get("data", data) if isinstance(data, dict) else data
    finally:
        serial.release()


@dataclass(frozen=True)
class SearchObservation:
    id: str
    url: str
    title: str
    published_at: str
    source: str
    platform_group: str
    metrics: dict
    snippet: str
    raw_rank: int
    ids: dict = field(default_factory=dict)
    authors: tuple = ()
    venue: str = ""
    code_url: str = ""
    pdf_url: str = ""
    is_retracted: bool | None = None
    pub_status: str = ""
    vor_doi: str = ""


@dataclass(frozen=True)
class SourceSpec:
    name: str
    platform_group: str
    loader: object
    weight: float = 1
    auth_required: bool = False
    general_academic: bool = False
    windowed: bool = False


registry = {}


def register(group, *names):
    def add(fn):
        for n in names:
            registry[n] = SourceSpec(
                n,
                group,
                fn,
                0.8 if group == "local" else 1,
                n in AUTH,
                n in GENERAL,
                n == "hn",
            )
        return fn

    return add


AUTH = ["unicli-x", "unicli-reddit", "unicli-zhihu", "unicli-xiaohongshu"]
GENERAL = ["openalex", "semantic-scholar", "crossref", "dblp"]


def plain(s):
    return " ".join(html.unescape(re.sub("<[^>]*>", " ", str(s or ""))).split())


def record(
    title,
    url,
    date="",
    snippet="",
    authors=(),
    venue="",
    metrics=None,
    code="",
    pdf="",
    is_retracted=None,
    pub_status="",
    vor_doi="",
    **ids,
):
    if not title or not url:
        raise ValueError
    if isinstance(authors, str):
        authors = authors.split(", ")
    if isinstance(authors, dict):
        authors = [authors]

    def name(a):
        if isinstance(a, str):
            return a.strip()
        if not isinstance(a, dict):
            return ""
        nested = a.get("author")
        for value in (
            a.get("name"),
            a.get("text"),
            nested.get("display_name") if isinstance(nested, dict) else None,
        ):
            if isinstance(value, str) and value.strip():
                return value.strip()
        return " ".join(
            part.strip()
            for part in (a.get("given"), a.get("family"))
            if isinstance(part, str) and part.strip()
        )

    ids = {k: str(v) for k, v in ids.items() if v}
    if "doi" in ids:
        ids["doi"] = re.sub("^https?://(dx\\.)?doi.org/", "", ids["doi"].lower())
        if ids["doi"].startswith("10.48550/arxiv."):
            ids["arxiv"] = ids["doi"].split("arxiv.")[1]
    if "arxiv" in ids:
        ids["arxiv"] = re.sub(r"v\d+$", "", ids["arxiv"])
    return {
        "title": plain(title)[:500],
        "url": clean_url(url),
        "published_at": str(date or "")[:10],
        "snippet": plain(snippet)[:800],
        "authors": [value for a in authors or [] if (value := name(a))],
        "venue": venue or "",
        "ids": ids,
        "is_retracted": is_retracted,
        "pub_status": "retracted"
        if is_retracted
        else pub_status or ("preprint" if venue == "arXiv" else ""),
        "vor_doi": vor_doi,
        "metrics": {
            k: v for k, v in (metrics or {}).items() if isinstance(v, (int, float))
        },
        "code_url": clean_url(code or ""),
        "pdf_url": clean_url(pdf or ""),
    }


ARXIV_ID = r"(?:[a-z-]+(?:\.[A-Z]{2})?/\d{7}|\d{4}\.\d{4,5})(?:v\d+)?"


def parsed_rows(rows, parse):
    """Isolate damaged records. Never count a malformed batch as a negative answer."""
    if not isinstance(rows, list):
        raise TypeError
    valid = False
    for row in rows:
        try:
            item = parse(row)
            if not item["title"] or not item["url"]:
                raise ValueError
        except (KeyError, TypeError, IndexError, ValueError, AttributeError):
            continue
        valid = True
        yield item
    if rows and not valid:
        raise ValueError


class Adapter:
    def __init__(self, spec):
        self.spec = spec

    def fetch(self, query, opts) -> list[SearchObservation]:
        s = self.spec
        if s.auth_required and (
            not opts.include_auth_sources or s.name not in (opts.sources or [])
        ):
            raise Skip("auth disabled")
        out = []
        for i, row in enumerate(s.loader(s.name, query, opts), 1):
            d = sanitize(row)
            if not d["url"] or not d["title"]:
                raise ValueError
            if (
                opts.days
                and d["published_at"]
                < since(opts)[: 4 if len(d["published_at"]) == 4 else 10]
            ):
                continue
            uid = next((k + ":" + v for k, v in d["ids"].items()), d["url"])
            d["authors"] = tuple(d["authors"])
            d["snippet"] = d["snippet"][:800]
            out.append(
                SearchObservation(
                    uid, source=s.name, platform_group=s.platform_group, raw_rank=i, **d
                )
            )
            if len(out) >= opts.limit:
                break
        return out


def since(o):
    return (datetime.now(UTC) - timedelta(days=o.days or 0)).date().isoformat()


AR = "https://arxiv.org/"
OA = "https://api.openalex.org/works"
CR = "https://api.crossref.org/works"
S2 = "https://api.semanticscholar.org/graph/v1/paper/"
HF = "https://huggingface.co/"
GH = "https://api.github.com/"
PMC = "https://www.ebi.ac.uk/europepmc/webservices/rest/"
FIELDS = "title,year,authors,externalIds,url,abstract,venue,citationCount,openAccessPdf"


class Page(HTMLParser):
    def __init__(self, raw):
        super().__init__()
        self.meta = defaultdict(list)
        self.parts = []
        self.article = False
        self.hidden = 0
        self.tag = ""
        self.feed(raw)

    def handle_starttag(self, tag, attrs):
        self.article |= tag in ("article", "section") and not self.hidden
        self.tag = tag
        a = dict(attrs)
        if tag == "meta" and a.get("content"):
            self.meta[a.get("name")].append(a["content"])
        if tag in ("script", "style", "nav", "footer", "head"):
            self.hidden += 1

    def handle_endtag(self, tag):
        if tag in ("script", "style", "nav", "footer", "head"):
            self.hidden = max(0, self.hidden - 1)
        self.tag = ""

    def handle_data(self, data):
        if self.tag == "title":
            self.meta["title"].append(data)
        if not self.hidden and data.strip():
            self.parts.append(" ".join(data.split()))

    def first(self, key):
        return next(iter(self.meta[key]), "")


@register(
    "academic",
    "arxiv",
    "arxiv-abs",
    "openalex",
    "crossref",
    "semantic-scholar",
    "hf-papers",
    "openreview",
    "dblp",
    "europepmc",
)
def academic(n, q, o):
    exact = o.command == "get"
    k = o.limit
    ident = quote(q, safe="")
    if n == "arxiv-abs":
        url = AR + "abs/" + q
        p = Page(fetch(url))
        yield record(
            p.first("citation_title"),
            url,
            p.first("citation_date").replace("/", "-"),
            p.first("citation_abstract") or p.first("description"),
            p.meta["citation_author"],
            "arXiv",
            arxiv=q,
        )
    elif n == "arxiv":
        params = (
            {"id_list": q} if exact else {"search_query": "all:" + q, "max_results": k}
        )
        feed = ET.fromstring(
            fetch("https://export.arxiv.org/api/query?" + urlencode(params))
        )
        if not feed.tag.endswith("feed"):
            raise ValueError
        for e in feed.findall("{*}entry"):
            aid = e.findtext("{*}id").split("/abs/")[-1]
            if not re.fullmatch(ARXIV_ID, aid):
                raise ValueError
            yield record(
                e.findtext("{*}title"),
                AR + "abs/" + aid,
                e.findtext("{*}published"),
                e.findtext("{*}summary"),
                [a.text for a in e.findall("{*}author/{*}name")],
                "arXiv",
                arxiv=aid,
                doi=e.findtext("{*}doi"),
            )
    elif n == "openalex":
        rows = (
            [api(OA + "/https://doi.org/" + ident)]
            if exact
            else api(
                OA,
                {
                    "search": q,
                    "per-page": min(k, 25),
                    "select": "id,title,doi,publication_date,abstract_inverted_index,authorships,cited_by_count,ids,primary_location,open_access,is_retracted,type",
                },
            )["results"]
        )

        def parse_openalex(r):
            words = sorted(
                (pos, w)
                for w, ps in (r.get("abstract_inverted_index") or {}).items()
                for pos in ps
            )
            loc = r.get("primary_location") or {}
            return record(
                r["title"],
                r.get("doi") or r["id"],
                r.get("publication_date"),
                " ".join(w for _, w in words),
                r.get("authorships"),
                (loc.get("source") or {}).get("display_name"),
                {"citations": r.get("cited_by_count")},
                pdf=(r.get("open_access") or {}).get("oa_url"),
                doi=r.get("doi"),
                is_retracted=r.get("is_retracted"),
                pub_status="preprint"
                if r.get("type") == "preprint"
                else "published"
                if r.get("type") in ("article", "book-chapter", "proceedings-article")
                else "",
                pmid=((r.get("ids") or {}).get("pmid") or "")
                .rstrip("/")
                .split("/")[-1],
                pmcid=((r.get("ids") or {}).get("pmcid") or "")
                .rstrip("/")
                .split("/")[-1],
            )

        yield from parsed_rows(rows, parse_openalex)
    elif n == "crossref":
        rows = (
            [api(CR + "/" + ident)["message"]]
            if exact
            else api(CR, {"query.title": q, "rows": k})["message"]["items"]
        )

        def parse_crossref(r):
            if not isinstance(r["title"], list):
                raise TypeError
            updates = {
                str(u.get("type")).lower()
                for u in r.get("updated-by") or []
                if isinstance(u, dict)
            }
            relations = (r.get("relation") or {}).get("is-preprint-of") or []
            vor = next(
                (
                    v["id"]
                    for v in relations
                    if isinstance(v, dict)
                    and v.get("id")
                    and v.get("id-type", "doi").lower() == "doi"
                ),
                "",
            )
            status = (
                "preprint"
                if vor or r.get("type") in ("posted-content", "preprint")
                else "published"
            )
            if updates & {"correction", "erratum", "corrigendum"}:
                status = "corrected"
            date = (r.get("published") or {}).get("date-parts", [[]])[0]
            return record(
                r["title"][0],
                r["URL"],
                "-".join(str(v).zfill(2) for v in date),
                r.get("abstract"),
                r.get("author"),
                (r.get("container-title") or [""])[0],
                {"citations": r.get("is-referenced-by-count")},
                doi=r.get("DOI"),
                is_retracted=bool(updates & {"retraction", "retracted"}),
                pub_status=status,
                vor_doi=vor,
            )

        yield from parsed_rows(rows, parse_crossref)
    elif n == "semantic-scholar":
        if exact:
            rows = [api(S2 + o.kind.upper() + ":" + ident, {"fields": FIELDS})]
        else:
            payload = api(S2 + "search", {"query": q, "fields": FIELDS, "limit": k})
            if not isinstance(payload, dict) or "error" in payload:
                raise ValueError
            rows = payload.get("data")
            if rows is None and payload.get("total") == 0:
                rows = []

        def parse_semantic_scholar(r):
            ids = r.get("externalIds") or {}
            return record(
                r["title"],
                r.get("url") or "https://www.semanticscholar.org/paper/" + r["paperId"],
                r.get("year"),
                r.get("abstract"),
                r.get("authors"),
                r.get("venue"),
                {"citations": r.get("citationCount")},
                pdf=(r.get("openAccessPdf") or {}).get("url"),
                doi=ids.get("DOI"),
                arxiv=ids.get("ArXiv"),
            )

        yield from parsed_rows(rows, parse_semantic_scholar)
    elif n == "hf-papers":
        for row in api(HF + "api/papers/search", {"q": q}):
            r = row.get("paper") or row
            yield record(
                r["title"],
                HF + "papers/" + r["id"],
                r.get("publishedAt"),
                r.get("summary"),
                r.get("authors"),
                "arXiv",
                {"upvotes": r.get("upvotes")},
                r.get("githubRepo"),
                arxiv=r["id"],
            )
    elif n == "openreview":
        body = {"ids": [q]} if exact else {"term": q, "source": "forum", "limit": k}
        for row in api("https://api2.openreview.net/notes/search", body=body)["notes"]:
            if row.get("forum", row["id"]) != row["id"]:
                continue
            r = {
                a: b.get("value") if isinstance(b, dict) else b
                for a, b in row["content"].items()
            }
            review = " ".join(
                str(r.get(k) or "") for k in ("venue", "venueid", "decision")
            ).lower()
            status = next(
                (
                    state
                    for token, state in (
                        ("withdraw", "withdrawn"),
                        ("reject", "rejected"),
                        ("accept", "published"),
                        ("poster", "published"),
                        ("oral", "published"),
                        ("submit", "submitted"),
                        ("submission", "submitted"),
                    )
                    if token in review
                ),
                "",
            )
            t = row.get("pdate") or row.get("cdate")
            yield record(
                r["title"],
                "https://openreview.net/forum?id=" + row["id"],
                datetime.fromtimestamp(t / 1000, UTC) if t else "",
                r.get("abstract"),
                r.get("authors"),
                r.get("venue"),
                openreview=row["id"],
                pub_status=status,
            )
    elif n == "dblp":
        hits = api(
            "https://api.dblp.org/v1/search/publ/api",
            {"format": "json", "q": q, "h": k},
        )["result"]["hits"]
        for row in [] if str(hits.get("@total")) == "0" else hits["hit"]:
            r = row["info"]
            yield record(
                r["title"],
                r.get("url") or r.get("ee"),
                r.get("year"),
                "",
                r.get("authors", {}).get("author"),
                r.get("venue"),
                doi=r.get("doi"),
            )
    elif n == "europepmc":
        for r in api(
            PMC + "search",
            {
                "query": {"pmid": f"EXT_ID:{q} AND SRC:MED", "pmcid": f"PMCID:{q}"}.get(
                    o.kind, f'DOI:"{q}"'
                )
                if exact
                else q,
                "format": "json",
                "pageSize": k,
                "resultType": "core",
            },
        )["resultList"]["result"]:
            yield record(
                r["title"],
                "https://europepmc.org/article/" + r["source"] + "/" + r["id"],
                r.get("firstPublicationDate") or r.get("pubYear"),
                "",
                r.get("authorString"),
                r.get("journalTitle"),
                doi=r.get("doi"),
                pmcid=r.get("pmcid"),
                pmid=r.get("pmid") or (r["id"] if r["source"] == "MED" else None),
                is_retracted=str(r.get("isRetracted")).lower()
                in ("true", "y", "yes", "1")
                if "isRetracted" in r
                else None,
                pub_status="preprint"
                if r["source"] == "PPR"
                else "published"
                if r.get("journalTitle")
                else "",
            )


def unpack(data):
    if isinstance(data, list):
        return data
    for key in (
        "items",
        "results",
        "Models",
        "models",
        "Data",
        "data",
        "entries",
        "list",
    ):
        if key in data:
            return unpack(data[key])
    raise ValueError


def public_cli(site, q, k):
    if q.lstrip().startswith("-"):
        raise Skip("unsafe option")
    return unpack(
        cli(
            "unicli",
            site,
            "models" if site == "modelscope" else "search",
            q,
            "--limit",
            str(k),
            "-f",
            "json",
        )
    )


@register("code", "github", "hf-hub", "modelscope")
def code(n, q, o):
    k = o.limit
    exact = o.command == "get"
    if n == "github":
        if exact:
            rows = [api(GH + "repos/" + q)]
        else:
            try:
                rows = cli(
                    "gh",
                    "search",
                    "repos",
                    "--limit",
                    str(k),
                    "--json",
                    "fullName,url,description,stargazersCount,updatedAt",
                    "--",
                    q,
                )
            except (Skip, NotFound, Unavailable, OSError):
                rows = api(GH + "search/repositories", {"q": q, "per_page": k})["items"]
        for r in rows:
            name = r.get("fullName") or r["full_name"]
            yield record(
                name,
                r.get("html_url") or r["url"],
                r.get("updatedAt") or r.get("updated_at"),
                r.get("description"),
                metrics={"stars": r.get("stargazersCount", r.get("stargazers_count"))},
                github=name.lower(),
            )
    elif n == "hf-hub":
        kind = o.hub
        base = HF + "api/" + kind
        rows = (
            [api(base + "/" + q)]
            if exact
            else api(
                base,
                {
                    "search": q,
                    "sort": "downloads",
                    "direction": -1,
                    "limit": k,
                    "full": "true",
                },
            )
        )
        for r in rows:
            name = r["id"]
            yield record(
                name,
                HF + ("" if kind == "models" else kind + "/") + name,
                r.get("lastModified") or r.get("createdAt"),
                metrics={"downloads": r.get("downloads"), "likes": r.get("likes")},
                hf=kind + ":" + name,
            )
    else:
        try:
            rows = unpack(
                api(
                    "https://www.modelscope.cn/openapi/v1/models",
                    {"search": q, "page_size": k},
                )
            )
        except (NotFound, Unavailable, ValueError, OSError) as e:
            if not shutil.which("unicli") or str(e) in (
                "http_403",
                "http_401",
                "bot_challenge",
                "rate_limited",
            ):
                raise Unavailable("openapi_error") from None
            rows = public_cli(n, q, k)
        for r in rows:
            name = r.get("id") or r.get("model_id") or r.get("Name") or r.get("name")
            if r.get("Path"):
                name = r["Path"] + "/" + name
            yield record(
                name,
                "https://modelscope.cn/models/" + name,
                r.get("created_at"),
                r.get("description"),
                modelscope=name,
            )


@register("cn", "unicli-36kr", "unicli-juejin", "unicli-v2ex", *AUTH[2:])
@register("community", "hn", "bluesky", "lobsters", "unicli-lobsters", *AUTH[:2])
def community(n, q, o):
    if n == "hn":
        p = {"query": q, "tags": "story", "hitsPerPage": o.limit}
        if o.days:
            p["numericFilters"] = "created_at_i>" + str(
                int(time.time() - 86400 * o.days)
            )
        for r in api("https://hn.algolia.com/api/v1/search", p)["hits"]:
            yield record(
                r["title"],
                r.get("url") or "https://news.ycombinator.com/item?id=" + r["objectID"],
                r.get("created_at"),
                r.get("story_text"),
                metrics={"points": r.get("points"), "comments": r.get("num_comments")},
                hn=r["objectID"],
            )
    elif n == "bluesky":
        rows = api(
            "https://public.api.bsky.app/xrpc/app.bsky.feed.searchPosts",
            {"q": q, "limit": min(50, o.limit)},
        )["posts"]

        def parse_bluesky(r):
            post = r["record"]
            return record(
                post["text"][:120],
                "https://bsky.app/profile/"
                + r["author"]["handle"]
                + "/post/"
                + r["uri"].split("/")[-1],
                post.get("createdAt"),
                post["text"],
                metrics={"likes": r.get("likeCount")},
            )

        yield from parsed_rows(rows, parse_bluesky)

    else:
        rows = (
            api("https://lobste.rs/newest.json")
            if n == "lobsters"
            else public_cli(n[7:], q, o.limit)
        )
        for r in rows:
            title = r.get("title") or r.get("text")
            if n == "lobsters" and q.casefold() not in title.casefold():
                continue
            yield record(
                title,
                r.get("url") or r.get("comments_url") or r.get("link"),
                r.get("created_at") or r.get("date"),
                r.get("description") or r.get("summary"),
            )


@register("regulatory", "sec-edgar", "federal-register")
def regulatory(n, q, o):
    if n == "sec-edgar":
        if o.command == "get":
            url = "https://data.sec.gov/submissions/CIK" + q.zfill(10) + ".json"
            yield record(api(url)["name"], url, cik=q)
            return
        for row in api(
            "https://efts.sec.gov/LATEST/search-index", {"q": q, "size": o.limit}
        )["hits"]["hits"]:
            r = row["_source"]
            acc, file = row["_id"].split(":", 1)
            url = f"https://www.sec.gov/Archives/edgar/data/{int(r['ciks'][0])}/{acc.replace('-', '')}/{file}"
            yield record(
                r["form"] + " " + r["display_names"][0],
                url,
                r.get("file_date"),
                r.get("file_description"),
            )
    else:
        for r in api(
            "https://www.federalregister.gov/api/v1/documents.json",
            {"conditions[term]": q, "per_page": o.limit},
        )["results"]:
            yield record(
                r["title"], r["html_url"], r.get("publication_date"), r.get("abstract")
            )


@register("local", "local-pulse")
def local(n, q, o):
    if not o.local_pulse or not Path(o.local_pulse).is_dir():
        raise Skip("local pulse unavailable")
    root = Path(o.local_pulse).resolve()
    files = [
        root / "pulse/latest.json",
        *sorted(root.glob("????-??-??.json"), reverse=True)[:366],
        root / "catalog.sqlite",
    ]
    hits = []
    candidates = valid = 0
    for f in files:
        if not f.is_file() or not f.resolve().is_relative_to(root):
            continue
        if o.days and f.name[0].isdigit() and f.stem < since(o):
            continue
        candidates += 1
        try:
            if f.suffix == ".sqlite":
                with closing(
                    sqlite3.connect(f.as_uri() + "?mode=ro&immutable=1", uri=True)
                ) as db:
                    db.row_factory = sqlite3.Row
                    db.execute("PRAGMA trusted_schema=OFF")
                    rows = []
                    for table in ("works", "unified_observations"):
                        if db.execute(
                            "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
                            (table,),
                        ).fetchone():
                            rows.extend(
                                map(
                                    dict,
                                    db.execute(f"SELECT * FROM {table} LIMIT 1000"),
                                )
                            )
            else:
                rows = unpack(json.loads(f.read_text(encoding="utf-8-sig")))
            for r in rows:
                hay = " ".join(
                    str(r.get(key, "")) for key in ("title", "summary", "tags")
                ).casefold()
                score = sum(w in hay for w in q.casefold().split())
                if score and r.get("title") and clean_url(r.get("url") or ""):
                    hits.append(
                        (
                            score,
                            record(
                                r["title"],
                                r["url"],
                                r.get("published_at")
                                or (f.stem if f.name[0].isdigit() else ""),
                                r.get("summary"),
                            ),
                        )
                    )
            valid += 1
        except (sqlite3.Error, ValueError, OSError, AttributeError, TypeError):
            continue
    if not candidates:
        raise Skip("no candidate files")
    if not valid:
        raise Unavailable("invalid_local_files")
    for _, row in sorted(hits, key=lambda x: -x[0]):
        yield row


def fold(s):
    return re.sub(
        "[^a-z0-9\u3400-\u9fff]",
        "",
        unicodedata.normalize("NFKD", re.sub(r"\\[a-zA-Z]+", "", s)).lower(),
    )


def canonical(kind, value):
    if kind == "openreview":
        return value
    if kind == "arxiv":
        value = re.sub(r"v\d+$", "", value)
    if kind == "cik":
        value = value.zfill(10)
    if kind == "hf" and ":" not in value:
        value = "models:" + value
    return value.lower()


def formal(venue):
    return bool(
        venue
        and not re.search(
            r"arxiv|preprint|biorxiv|medrxiv|ssrn|chemrxiv|techrxiv|research\s+square|corr\b|submitted|withdraw|reject",
            venue,
            re.IGNORECASE,
        )
    )


def authority(row):
    if row.is_retracted or row.pub_status in ("retracted", "withdrawn", "rejected"):
        return 0
    if row.platform_group != "academic":
        return 1
    if row.source in ("arxiv", "arxiv-abs", "hf-papers") or row.pub_status in (
        "preprint",
        "submitted",
    ):
        return 2
    if formal(row.venue):
        return 5 + int(row.source in ("crossref", "dblp", "openalex"))
    return 3


def fuse(rows):
    groups, identities = {}, {}
    aliases = defaultdict(set)
    for i, r in enumerate(rows):
        ids = {k: canonical(k, v) for k, v in r.ids.items() if k in LOOKUP}
        keys = set(ids.items())
        keys.add(("url", r.url.rstrip("/")))
        if r.code_url.startswith("https://github.com/"):
            keys.add(
                (
                    "github",
                    r.code_url.rstrip("/").removeprefix("https://github.com/").lower(),
                )
            )
        if len(title := fold(r.title)) >= 12:
            keys.add(("title", title))

        # Recheck accumulated identity after every bridge, including weak aliases.
        matches = set().union(*(aliases[k] for k in keys))
        ordered = sorted(
            matches, key=lambda j: (-len(ids.items() & identities[j].items()), j)
        )
        root = None
        for j in ordered:
            if any(
                ids[k] != identities[j][k] for k in ids.keys() & identities[j].keys()
            ):
                continue
            ids.update(identities[j])
            if root is None:
                root = j
            else:
                groups[root].extend(groups.pop(j))
                del identities[j]
                for targets in aliases.values():
                    if j in targets:
                        targets.remove(j)
                        targets.add(root)
        if root is None:
            root = i
        groups.setdefault(root, []).append(r)
        identities[root] = ids
        for key in keys:
            aliases[key].add(root)
    out = []
    for group in groups.values():
        group = sorted(group, key=authority, reverse=True)
        d = asdict(group[0])
        if (
            not d["pub_status"]
            and formal(d["venue"])
            and d["platform_group"] == "academic"
        ):
            d["pub_status"] = "published"
        ranks = {}
        for r in group:
            ranks[r.source] = min(ranks.get(r.source, r.raw_rank), r.raw_rank)
            for key, value in asdict(r).items():
                if d[key] is None or (not d[key] and key != "is_retracted"):
                    d[key] = value
            for kind, value in r.ids.items():
                d["ids"].setdefault(kind, value)
            if r.is_retracted or r.pub_status == "retracted":
                d.update(is_retracted=True, pub_status="retracted")
            elif r.pub_status == "corrected" and not d["is_retracted"]:
                d["pub_status"] = "corrected"
            for key, v in r.metrics.items():
                d["metrics"][key] = max(d["metrics"].get(key, v), v)
        d.update(
            sources=ranks,
            matched_groups=sorted({r.platform_group for r in group}),
            score=sum(registry[n].weight / (60 + rank) for n, rank in ranks.items()),
        )
        out.append(d)
    return sorted(out, key=lambda d: -d["score"])


LOOKUP = {
    "doi": ["crossref", "openalex", "semantic-scholar", "europepmc"],
    "arxiv": ["arxiv-abs", "semantic-scholar", "arxiv"],
    "pmid": ["europepmc"],
    "pmcid": ["europepmc"],
    "openreview": ["openreview"],
    "github": ["github"],
    "hf": ["hf-hub"],
    "cik": ["sec-edgar"],
}


def parse_ref(ref, o):
    if ref.startswith("10."):
        ref = "doi:" + ref
    kind, _, q = ref.partition(":")
    o.kind = kind.lower()
    if o.kind == "hf" and ":" in q:
        o.hub, q = q.split(":", 1)
    if o.hub not in ("models", "datasets", "spaces"):
        raise ValueError
    patterns = {
        "arxiv": ARXIV_ID,
        "doi": r"10\.\d{4,9}/[^\s?#]+",
        "github": r"[\w-]+/[\w.-]+",
        "hf": r"[\w.-]+(/[\w.-]+)?",
        "openreview": r"[\w-]+",
        "pmid": r"\d+",
        "pmcid": r"(?i:PMC)\d+",
        "cik": r"\d{1,10}",
    }
    if (
        o.kind not in patterns
        or not re.fullmatch(patterns[o.kind], q)
        or set(q.split("/")) & {".", ".."}
    ):
        raise ValueError
    return q


def run_sources(names, q, o, health):
    def one(n):
        spec = registry[n]

        def work():
            rows = Adapter(spec).fetch(q, o)
            if o.command == "get":
                if not rows:
                    raise NotFound
                want = o.hub + ":" + q if o.kind == "hf" else q
                if o.kind == "arxiv":
                    want = re.sub(r"v\d+$", "", q)
                rows = [
                    r
                    for r in rows
                    if (
                        r.ids.get(o.kind) == want
                        if o.kind == "openreview"
                        else r.ids.get(o.kind, "").lower() == want.lower()
                    )
                ]
                if not rows:
                    raise ValueError
            return rows

        start = time.monotonic()
        state, data = attempt(n, work, o.timeout)
        if state == "not-found" and o.command != "get":
            state, data = "unavailable", "endpoint_not_found"
        ok = state == "ok"
        return {
            "source": n,
            "platform_group": spec.platform_group,
            "state": state,
            "count": len(data) if ok else 0,
            "windowed": spec.windowed,
            "latency_ms": int((time.monotonic() - start) * 1000),
            "error_class": "" if ok else data,
        }, data if ok else []

    rows = []
    with ThreadPoolExecutor(max_workers=min(8, len(names))) as pool:
        for h, batch in pool.map(one, names):
            health.append(h)
            rows.extend(batch)
    return rows


def lookup(ref, o, h):
    opts = argparse.Namespace(**vars(o))
    opts.command = "get"
    q = parse_ref(ref, opts)
    names = LOOKUP[opts.kind]
    if opts.sources:
        names = [n for n in names if n in opts.sources]
        if not names:
            raise IncompatibleSource
    start = len(h)
    for n in names:
        if rows := run_sources([n], q, opts, h):
            return "ok", asdict(rows[0])
    misses = {x["source"] for x in h[start:] if x["state"] == "not-found"}
    if {"arxiv", "arxiv-abs"} <= misses:
        misses.remove("arxiv")
    return ("not-found" if len(misses) >= min(2, len(names)) else "uncertain"), {}


def public_page(url, cap=400000):
    # Pin the connection to a public address while verifying TLS for the original host.
    import ssl
    from http import client

    u = urlsplit(url)
    if (
        u.scheme != "https"
        or u.username is not None
        or u.port not in (443, None)
        or not u.hostname
    ):
        raise Skip("unsafe URL")
    addresses = list(
        dict.fromkeys(
            info[4][0]
            for info in socket.getaddrinfo(u.hostname, 443, type=socket.SOCK_STREAM)
        )
    )
    for ip in addresses:
        address = ipaddress.ip_address(ip)
        if not address.is_global or address.is_multicast:
            raise Skip("private address")
    for ip in addresses:
        with closing(client.HTTPConnection(ip, 443, timeout=remaining())) as c:
            try:
                c.connect()
            except OSError:
                continue
            c.sock = ssl.create_default_context().wrap_socket(
                c.sock, server_hostname=u.hostname
            )
            c.request(
                "GET",
                urlunsplit(("", "", u.path or "/", u.query, "")),
                headers={"Host": u.hostname, "User-Agent": "ResearchScout/1.1"},
            )
            with c.getresponse() as response:
                if (
                    response.status != 200
                    or "html" not in response.getheader("Content-Type", "").lower()
                ):
                    raise Unavailable("no_html")
                return Page(response.read(cap).decode("utf8", "replace"))
    raise Unavailable("connection_failed")


def checked_path(path):
    p = safe_path(path)
    if TMP.is_symlink() or not p.is_relative_to(TMP) or p == TMP:
        raise UnsafePath
    return p


def fulltext(o, h):
    q = parse_ref(o.query, o)
    routes = []
    abstract = ""
    if o.kind == "arxiv":

        def article():
            raw = fetch(AR + "html/" + q)
            page = Page(raw)
            if not page.article:
                raise Unavailable("no_article")
            return "\n".join(page.parts)

        routes.append(("arxiv-html", article))
    elif o.kind == "doi":
        for n in ("europepmc", "openalex", "crossref"):
            opts = argparse.Namespace(**vars(o))
            opts.sources = [n]
            _, r = lookup(o.query, opts, h)
            abstract = abstract or r.get("snippet", "")
            pmc = r.get("ids", {}).get("pmcid", "")
            if re.fullmatch(r"PMC\d+", pmc):
                routes.append(
                    ("pmc-xml", lambda id=pmc: plain(fetch(PMC + id + "/fullTextXML")))
                )
            url = r.get("pdf_url", "")
            if url and ".pdf" not in url.lower():
                routes.append(
                    (
                        "oa-html",
                        lambda url=url: "\n".join(public_page(url, 8000000).parts),
                    )
                )
            if len(routes) >= 2:
                break
    elif o.kind == "github":
        base = GH + "repos/" + q
        routes.append(
            (
                "github-readme",
                lambda: base64.b64decode(api(base + "/readme")["content"]).decode(),
            )
        )
        routes.append(
            ("github-release", lambda: api(base + "/releases/latest")["body"])
        )
    elif o.kind == "hf":
        routes.append(
            (
                "hf-card",
                lambda: fetch(
                    HF
                    + ("" if o.hub == "models" else o.hub + "/")
                    + q
                    + "/raw/main/README.md"
                ),
            )
        )
    else:
        raise ValueError
    if o.kind in ("arxiv", "doi"):

        def read(site):
            arg = "arXiv:" + q if site == "scholar" and o.kind == "arxiv" else q
            data = cli(
                "unicli",
                site,
                "read",
                arg,
                "--last-page",
                str(o.last_page),
                "-f",
                "json",
            )
            return (
                data if isinstance(data, str) else data.get("text") or data["content"]
            )

        for site in (
            ["arxiv", "scholar"] if o.kind == "arxiv" else ["scholar", "unpaywall"]
        ):
            routes.append(("unicli-" + site, lambda s=site: read(s)))
    text = ""
    extractor = []
    for name, fn in routes:
        state, value = attempt(name, fn, o.timeout)
        if state == "ok" and (
            not isinstance(value, str)
            or not value.strip()
            or (o.kind != "github" and len(value.strip()) <= 2000)
            or re.search(
                "just a moment|verify you are human|complete the captcha",
                value[:500],
                re.IGNORECASE,
            )
        ):
            state, value = "unavailable", "short_or_blocked"
        h.append(
            {
                "source": name,
                "state": state,
                "count": int(state == "ok"),
                "error_class": "" if state == "ok" else value,
            }
        )
        if state == "ok":
            text += value + "\n"
            extractor.append(name)
            if o.kind != "github":
                break
    if not text and o.kind == "arxiv":
        _, r = lookup(o.query, o, h)
        abstract = r.get("snippet", "")
    status = "ok" if text else "abstract_only" if abstract else "unavailable"
    text = sanitize(text.strip() or abstract)
    d = {
        "status": status,
        "abstract_only": status == "abstract_only",
        "extractor": extractor,
        "char_count": len(text),
        "truncated": len(text) > o.max_chars,
        "tried": list(h),
        "text": text[: o.max_chars],
    }
    if o.out and text:
        with checked_path(o.out).open("x") as f:
            f.write(d.pop("text"))
        d["saved"] = True
    return d


def read_reference(path, root=None):
    path = path.absolute()
    if root is None:
        root = Path(path.anchor)
    parts = path.relative_to(root).parts
    if not parts or ".." in path.parts:
        raise UnsafePath
    # Pin each directory while opening its children to prevent link swaps.
    import stat
    from contextlib import ExitStack

    with ExitStack() as stack:
        fd = None
        for name in (root.anchor, *root.parts[1:], *parts[:-1]):
            fd = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
            stack.callback(os.close, fd)
        leaf = os.open(
            parts[-1], os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd
        )
        with os.fdopen(leaf, encoding="utf-8-sig") as stream:
            if not stat.S_ISREG(os.fstat(leaf).st_mode):
                raise UnsafePath
            return stream.read()


def markdown_links(raw):
    fence = code = ""
    comment = False
    lines = []
    offset = 0
    for line in raw.splitlines(keepends=True):
        offset += len(line)
        if fence:
            if re.fullmatch(r" {0,3}" + fence[0] + f"{{{len(fence)},}}" + r"\s*", line):
                fence = ""
            continue
        if (
            not comment
            and not code
            and (m := re.match(r" {0,3}(`{3,}|~{3,})", line))
            and (m[1][0] == "~" or "`" not in line[m.end() :])
        ):
            fence = m[1]
            lines.append("\n")
            continue
        start = 0
        for token in re.finditer(r"`+|<!--|-->", line):
            value = token[0]
            if comment:
                if value == "-->":
                    comment = False
                    start = token.end()
            elif code:
                if value == code:
                    code = ""
                    start = token.end()
            elif value != "-->":
                lines.extend((line[start : token.start()], " "))
                if value == "<!--":
                    comment = True
                else:
                    code = value
                    opening = offset - len(line) + token.start()
        if not code and not comment:
            lines.append(line[start:])
    if code:
        lines.append(raw[opening:])
    text = "".join(lines)
    for m in re.finditer(r"\[([^\[\]\n]{1,2048})\]\((?=https?://)", text):
        depth = 1
        for end in range(m.end(), min(len(text), m.end() + 8192)):
            char = text[end]
            if char.isspace():
                break
            depth += (char == "(") - (char == ")")
            if not depth:
                yield {"title": m[1], "url": text[m.end() : end], "type": "online"}
                break


def bib_fields(body):
    field = re.compile(r'\b(\w+)\s*=\s*(\{|"(?:\\.|[^"\\])*"|\d+)')
    pos = 0
    while match := field.search(body, pos):
        pos = match.end()
        value = match[2]
        if value == "{":
            start = pos
            depth = 1
            while pos < len(body) and depth:
                char = body[pos]
                if char == "\\":
                    pos += 2
                    continue
                depth += (char == "{") - (char == "}")
                pos += 1
            if depth:
                break
            value = body[start : pos - 1].strip()
        elif value.startswith('"'):
            value = value[1:-1].strip()
        yield match[1].lower(), value


def bibliography(path, root=None):
    raw = read_reference(path, root)
    if path.suffix == ".json":
        return unpack(json.loads(raw))
    if path.suffix == ".md":
        return list(markdown_links(raw))
    if path.suffix != ".bib":
        raise ValueError
    entries = {}
    for match in re.finditer(
        r"@(\w+)\s*\{\s*([^,\s]+)\s*,(.*?)(?=@\w+\s*\{|\Z)", raw, re.DOTALL
    ):
        kind, key, body = match.groups()
        if kind.lower() in ("comment", "preamble", "string"):
            continue
        if key in entries:
            entries[key] = {"key": key, "duplicate": True}
        else:
            entries[key] = {**dict(bib_fields(body)), "type": kind.lower(), "key": key}
    return list(entries.values())


def entries(o):
    p = Path(o.query).absolute()
    if p.suffix != ".tex":
        return bibliography(p)
    root = p.parent
    seen = set()
    keys = []
    bibs = []

    def visit(f):
        if ".." in f.parts or not f.is_relative_to(root):
            raise UnsafePath
        if f in seen:
            return
        seen.add(f)
        raw = re.sub(r"(?<!\\)%.*", "", read_reference(f, root))
        for cmd, arg in re.findall(
            r"\\(input|include|bibliography|addbibresource|(?:no|text|auto|par)?cite\w*\*?)(?:\[[^\]]*\])*\{([^}]*)\}",
            raw,
        ):
            for a in arg.split(","):
                a = a.strip()
                if not a:
                    continue
                if cmd in ("input", "include"):
                    visit(root / (a if a.endswith(".tex") else a + ".tex"))
                elif cmd in ("bibliography", "addbibresource"):
                    b = root / (a if a.endswith(".bib") else a + ".bib")
                    if ".." in b.parts or not b.is_relative_to(root):
                        raise UnsafePath
                    bibs.append(b)
                else:
                    keys.append(a)

    visit(p)
    refs = {}
    paths = [Path(o.bib)] if o.bib else bibs or [p.with_suffix(".bib")]
    for b in dict.fromkeys(paths):
        for row in bibliography(b, None if o.bib else root):
            key = row["key"]
            refs[key] = {"key": key, "duplicate": True} if key in refs else row
    if "*" in keys:
        keys = [*refs, *(k for k in keys if k != "*")]
    return [refs.get(k, {"key": k, "missing": True}) for k in dict.fromkeys(keys)]


def similarity(a, b):
    a, b = fold(a), fold(b)
    if not a or not b:
        return 0
    if min(len(a), len(b)) >= 25 and (a.startswith(b) or b.startswith(a)):
        return 1
    return SequenceMatcher(None, a, b).ratio()


def surname(s):
    return fold((s.split(",")[0] if "," in s else s.split()[-1]) if s.strip() else "")


def first_surname(e):
    author = e.get("author", "")
    if isinstance(author, list):
        author = author[0] if author else ""
    if author is None:
        return ""
    if not isinstance(author, str):
        raise TypeError
    return surname(re.split(r"\s+and\s+", author, maxsplit=1, flags=re.IGNORECASE)[0])


def compare(e, r):
    diffs = []
    if e.get("title") and similarity(e["title"], r["title"]) < 0.88:
        diffs.append("title")
    author = first_surname(e)
    if author and author not in map(surname, r["authors"][:3]):
        diffs.append("author" if r["authors"] else "unknown author")
    venue = e.get("journal") or e.get("booktitle")
    actual = r.get("venue", "")
    vor = formal(actual) and r.get("pub_status") not in (
        "preprint",
        "submitted",
        "rejected",
        "withdrawn",
    )
    if formal(venue) and (not vor or fold(venue) != fold(actual)):
        diffs.append("venue")
    if r.get("pub_status") in ("retracted", "withdrawn", "rejected") or r.get(
        "is_retracted"
    ):
        diffs.append("pub_status")
    if e.get("year") is not None:
        year = str(e["year"])
        if not re.fullmatch(r"\d{4}", year):
            diffs.append("year")
        elif not r["published_at"][:4].isdigit():
            diffs.append("unknown year")
        else:
            gap = int(year) - int(r["published_at"][:4])
            if abs(gap) > 1 and not (
                gap < 0 and vor and venue and not formal(venue) and "arxiv" in r["ids"]
            ):
                diffs.append("year")
    return diffs


def differences(e, r, diffs):
    values = {
        "author": (e.get("author"), r.get("authors")),
        "year": (e.get("year"), r.get("published_at", "")[:4]),
        "venue": (e.get("journal") or e.get("booktitle"), r.get("venue")),
        "pub_status": (e.get("pub_status"), r.get("pub_status")),
        "title": (e.get("title"), r.get("title")),
    }
    return sanitize(
        {
            field: {"input": a, "matched": b}
            for field in diffs
            for a, b in [values[field.removeprefix("unknown ")]]
        }
    )


def references(e, url):
    ids = e.get("ids") or {}
    for kind in LOOKUP:
        for raw in (ids.get(kind), e.get(kind)):
            value = str(raw or "").strip()
            if kind == "doi":
                value = re.sub(
                    r"^(?:doi:\s*)?(?:https?://(?:dx\.)?doi\.org/)?",
                    "",
                    value,
                    flags=re.IGNORECASE,
                )
            elif kind == "arxiv":
                value = re.sub(
                    r"^(?:arxiv:\s*|https?://arxiv\.org/abs/)",
                    "",
                    value.rstrip("/"),
                    flags=re.IGNORECASE,
                )
            if value:
                yield kind, value
    aid = re.sub(
        r"^arxiv:\s*", "", (e.get("eprint") or "").strip(), flags=re.IGNORECASE
    )
    if re.fullmatch(ARXIV_ID, aid):
        yield "arxiv", aid
    if match := re.fullmatch(
        r"https://huggingface\.co/(datasets|spaces)/([\w.-]+/[\w.-]+)/?", url
    ):
        yield "hf", match[1] + ":" + match[2]
    for pattern, kind in [
        (r"https?://(?:dx\.)?doi\.org/(.+)", "doi"),
        (rf"https?://arxiv\.org/abs/({ARXIV_ID})/?", "arxiv"),
        (r"https://github\.com/([\w-]+/[\w.-]+)/?", "github"),
        (r"https://openreview\.net/forum\?id=([\w-]+)", "openreview"),
        (r"https://pubmed\.ncbi\.nlm\.nih\.gov/(\d+)/?", "pmid"),
        (r"https://huggingface\.co/([\w.-]+/[\w.-]+)/?", "hf"),
    ]:
        if match := re.fullmatch(pattern, url):
            yield kind, match[1]


def publication_alert(rows):
    statuses = {r.get("pub_status") for r in rows}
    if any(r.get("is_retracted") for r in rows):
        return "retracted"
    return next(
        (v for v in ("retracted", "withdrawn", "rejected") if v in statuses), None
    )


def identity_conflict(row, other):
    def strong_ids(record):
        return {(k, canonical(k, v)) for k, v in record["ids"].items() if k in LOOKUP}

    if similarity(row["title"], other["title"]) < 0.88:
        return row["title"], other["title"]
    if strong_ids(row) & strong_ids(other):
        return None
    a, b = row.get("authors"), other.get("authors")
    if a and b and surname(a[0]) and surname(b[0]) and surname(a[0]) != surname(b[0]):
        return a[0], b[0]
    y, z = (r.get("published_at", "")[:4] for r in (row, other))
    if (
        len(y) == len(z) == 4
        and y.isdecimal()
        and z.isdecimal()
        and abs(int(y) - int(z)) > 3
    ):
        return y, z
    return None


def check_ids(e, refs, o, h):
    known, details = {}, {}
    records, unchecked, missing = [], [], []

    def remember(kind, value):
        normalized = canonical(kind, value)
        if kind in known and known[kind] != normalized:
            details[kind] = {"input": known[kind], "matched": value}
        known.setdefault(kind, normalized)

    for kind, value in refs:
        remember(kind, value)
    for kind, value in refs:
        ref = kind + ":" + value
        try:
            state, row = lookup(ref, o, h)
        except (KeyError, ValueError):
            state, row = "uncertain", {}
        if not row:
            (missing if state == "not-found" else unchecked).append(ref)
            continue
        for k, v in row["ids"].items():
            if k in LOOKUP:
                remember(k, v)
        records.append((kind, row))
    result = {"unchecked_ids": unchecked, "diff_details": details}
    if unchecked:
        result["reason"] = "insufficient ID responses"
    if missing:
        details["identifier"] = {"input": missing, "matched": None}
    if records:
        # Linked software is an artifact, not an alternate publication title.
        papers = [r for kind, r in records if kind not in ("github", "hf")]
        comparable = papers or [r for _, r in records]
        row = max(
            comparable,
            key=lambda r: (formal(r.get("venue")), r.get("pub_status") == "published"),
        )
        result.update(
            {
                k: row[k]
                for k in ("source", "url", "pub_status", "is_retracted", "vor_doi")
                if k in row
            }
        )
        details.update(differences(e, row, compare(e, row)))
        for other in comparable:
            if other is not row and (conflict := identity_conflict(row, other)):
                details["identifier"] = {"input": conflict[0], "matched": conflict[1]}
        if alert := publication_alert([r for _, r in records]):
            result["pub_status"] = alert
            if alert == "retracted":
                result["is_retracted"] = True
            details["pub_status"] = {"input": e.get("pub_status"), "matched": alert}
    if missing and not records and not unchecked and len(details) == 1:
        status = "unresolved"
    elif any(not key.startswith("unknown") for key in details):
        status = "mismatch"
    elif unchecked or details:
        status = "unchecked"
    else:
        status = "verified"
    return dict(result, status=status, differences=list(details))


def verify(e, o, h):
    title = str(e.get("title") or "")
    url = clean_url(e.get("url") or "")
    refs = list(dict.fromkeys(references(e, url)))
    if refs:
        return sanitize(check_ids(e, refs, o, h))
    if e.get("url") or e.get("type") == "online":
        result = {
            "input_url": url,
            "url": url,
            "source": "web",
            "reachable": False,
            "title_match": None,
            "status": "unchecked",
            "diff_details": {},
        }
        if not url:
            return result
        state, page = attempt("web", lambda: public_page(url), o.timeout)
        h.append(
            {
                "source": "web",
                "state": state,
                "count": int(state == "ok"),
                "error_class": "" if state == "ok" else page,
            }
        )
        if state == "ok":
            actual = page.first("citation_title") or page.first("title")
            matched = similarity(title, actual) >= 0.88 if title and actual else None
            result.update(reachable=True, title_match=matched, status="web")
            if matched and not any(
                e.get(k) for k in ("year", "author", "journal", "booktitle")
            ):
                result["status"] = "verified"
            elif matched is False:
                result.update(
                    differences=["title"],
                    diff_details=differences(e, {"title": actual}, ["title"]),
                )
        return result
    answered = set()
    near = {}
    who = first_surname(e)
    matches = []
    if title:
        for q in [title, title + " " + who] if who else [title]:
            # Finish both waves before accepting a title. Later indexes may be
            # the only sources carrying a withdrawal or retraction notice.
            for wave in (
                "crossref hf-papers arxiv",
                "openalex semantic-scholar dblp openreview europepmc",
            ):
                start = len(h)
                candidates = run_sources(wave.split(), q, o, h)
                answered.update(
                    x["source"]
                    for x in h[start:]
                    if x["source"] in GENERAL and x["state"] == "ok"
                )
                for row in candidates:
                    if similarity(title, row.title) >= 0.88:
                        data = asdict(row)
                        matches.append((compare(e, data), authority(row), data))
            if not matches:
                continue
            diffs, _, best = min(
                matches,
                key=lambda m: (
                    bool(m[0]),
                    any(d.startswith("unknown") for d in m[0]),
                    -m[1],
                ),
            )
            near = {
                k: best[k]
                for k in ("source", "url", "pub_status", "is_retracted", "vor_doi")
            }
            near.update(differences=diffs, diff_details=differences(e, best, diffs))
            if alert := publication_alert([r for _, _, r in matches]):
                near["pub_status"] = alert
                if alert == "retracted":
                    near["is_retracted"] = True
                if "pub_status" not in diffs:
                    diffs.append("pub_status")
                near["diff_details"]["pub_status"] = {
                    "input": e.get("pub_status"),
                    "matched": alert,
                }
                return dict(status="mismatch", **near)
            if not diffs:
                if all(
                    rank == 2 and r["is_retracted"] is None for _, rank, r in matches
                ):
                    return dict(
                        status="unchecked",
                        reason="preprint without retraction check",
                        **near,
                    )
                return dict(status="verified", **near)
    if len(answered) < 3 or any(
        x.startswith("unknown") for x in near.get("differences", [])
    ):
        return dict(status="unchecked", **near)
    return dict(status="mismatch" if near else "unresolved", **near)


def cache_key(entry):
    return hashlib.sha256(
        Path(__file__).read_bytes() + json.dumps(entry, sort_keys=True).encode()
    ).hexdigest()[:32]


CACHE_SCHEMA = "research.scout.cache/1"
STATUSES = {"verified", "web", "mismatch", "unresolved", "missing", "unchecked"}


def cached_item(path, key):
    try:
        if not path.is_file():
            return None
        data = json.loads(read_reference(path))
        if (
            isinstance(data, dict)
            and data.get("schema") == CACHE_SCHEMA
            and data.get("cache_key") == key
            and data.get("status") in STATUSES - {"unchecked"}
            and isinstance(data.get("diff_details"), dict)
            and isinstance(data.get("url", ""), str)
            and isinstance(data.get("differences", []), list)
            and all(isinstance(d, str) for d in data.get("differences", []))
            and isinstance(data.get("reason", ""), str)
            and isinstance(data.get("checked_sources"), list)
            and all(isinstance(n, str) for n in data["checked_sources"])
            and datetime.fromisoformat(data["verified_at"]).tzinfo
        ):
            del data["schema"], data["cache_key"]
            return data
    except (KeyError, ValueError, TypeError, OSError, RecursionError):
        pass
    return None


def cite(o, h):
    results = []
    for i, e in enumerate(entries(o), 1):
        original = e
        e = sanitize(e)
        if isinstance(e, dict) and original.get("url") and not e.get("url"):
            e["url"] = "invalid"
        item = {
            "key": str(i),
            "cached": False,
            "diff_details": {},
            "checked_sources": [],
            "status": "unchecked",
            "reason": "invalid reference",
        }
        if not isinstance(e, dict):
            results.append(item)
            continue
        item["key"] = e.get("key", str(i))
        if e.get("missing") or e.get("duplicate"):
            if e.get("missing"):
                item.update(status="missing")
                del item["reason"]
            else:
                item["reason"] = "duplicate_bib_key"
            results.append(item)
            continue
        if not o.no_cache:
            key = cache_key(e)
            cache = checked_path(Path(o.cache_dir) / (key + ".json"))
            if result := cached_item(cache, key):
                h.append({"source": "cache", "state": "ok", "count": 1})
                results.append(dict(result, key=item["key"], cached=True))
                continue
        start = len(h)
        try:
            result = sanitize(verify(e, o, h))
            del item["reason"]
            item.update(result)
        except (
            KeyError,
            ValueError,
            TypeError,
            AttributeError,
            IndexError,
            OverflowError,
        ):
            pass
        item["checked_sources"] = list(dict.fromkeys(x["source"] for x in h[start:]))
        item["verified_at"] = datetime.now(UTC).isoformat()
        if not o.no_cache and item["status"] in STATUSES - {"unchecked"}:
            try:
                cache.parent.mkdir(parents=True, exist_ok=True)
                with cache.open("x", encoding="utf-8") as f:
                    json.dump(
                        dict(item, schema=CACHE_SCHEMA, cache_key=key),
                        f,
                        allow_nan=False,
                    )
            except OSError:
                pass  # A read-only or occupied cache must not invalidate live results.
        results.append(item)
    if not results:
        raise ValueError
    return {
        "items": results,
        "problem_count": sum(
            r["status"] in ("missing", "unresolved", "mismatch") for r in results
        ),
        "unchecked_count": sum(r["status"] == "unchecked" for r in results),
    }


def report(o):
    h = []
    data = {}
    if o.command == "search":
        groups = {
            "tech": ["academic", "code", "community"],
            "all": ["academic", "code", "community", "cn", "regulatory"],
        }.get(o.profile, [o.profile])
        names = o.sources or [
            n
            for n, s in registry.items()
            if s.platform_group in groups and n != "arxiv-abs"
        ]
        if "arxiv-abs" in names:
            raise ValueError
        if not o.sources and o.local_pulse and Path(o.local_pulse).is_dir():
            names.append("local-pulse")
        rows = run_sources(names, o.query, o, h) if names else []
        data = {
            "items": fuse([r for r in rows if r.platform_group != "local"])
            + fuse([r for r in rows if r.platform_group == "local"]),
            "profile": None if o.sources else o.profile,
            "window_days": o.days,
            "query": o.query,
        }
    elif o.command == "get":
        status, item = lookup(o.query, o, h)
        data = {"status": status, "item": item}
    elif o.command == "fulltext":
        data = fulltext(o, h)
    else:
        data = cite(o, h)
    for source in h:
        for key, default in (
            ("platform_group", source["source"]),
            ("latency_ms", None),
            ("windowed", False),
            ("error_class", ""),
            ("count", 0),
        ):
            source.setdefault(key, default)
    answered = sorted({x["source"] for x in h if x["state"] in ("ok", "not-found")})
    summary = {
        "total_sources": len({x["source"] for x in h}),
        "answered": len(answered),
        "fused_items": len(data.get("items", [])) if o.command == "search" else 0,
    }
    counted = set(answered)
    for state in ("unavailable", "skipped"):
        names = {x["source"] for x in h if x["state"] == state} - counted
        summary[state] = len(names)
        counted.update(names)
    data.update(
        schema="research.scout/1",
        command=o.command,
        sources=h,
        answered_sources=answered,
        summary=summary,
        retrieved_at=datetime.now(UTC).isoformat(),
    )
    status = 4 if data.get("problem_count") else 0 if answered else 3
    if o.command == "fulltext" and data["status"] == "unavailable":
        status = 3
    data.update(schema_version=1, tool="scout", exit_code=status, ok=status == 0)
    return sanitize(data), status


def escape(value):
    return (
        html.escape(" ".join(value.split())).replace("[", "&#91;").replace("]", "&#93;")
    )


def markdown(d):
    lines = ["| Source | State | Count | Reason |", "|---|---|---:|---|"]
    for r in d["sources"]:
        lines.append(
            f"| {r['source']} | {r['state']} | {r['count']} | {r.get('error_class', '')} |"
        )
    lines.extend(["", f"Answered {d['summary']['answered']} · {d['retrieved_at']}", ""])
    for r in d.get("items", []):
        lines.append(
            "- "
            + escape(r.get("title") or str(r.get("key")))
            + " "
            + escape(r.get("url", ""))
            + " "
            + str(r.get("status", r.get("sources")))
        )
        if r.get("snippet"):
            lines.append("  " + escape(r["snippet"]))
        if r.get("reason"):
            lines.append("  " + escape(r["reason"]))
        if r.get("cached"):
            lines.append("  Cached " + escape(r["verified_at"]))
        if r.get("differences"):
            lines.append("  " + escape(str(r["differences"])))
    rest = {
        k: v for k, v in d.items() if k not in ("sources", "items", "tried", "text")
    }
    lines.extend(
        "    " + line
        for line in json.dumps(rest, ensure_ascii=False, indent=2).splitlines()
    )
    lines.extend("    " + line for line in d.get("text", "").splitlines())
    return "\n".join(lines)


EXITS = "Exit codes: 0 answered, 2 invalid input, 3 unavailable, 4 citation problems."


class Parser(argparse.ArgumentParser):
    def error(self, message):
        # argparse embeds raw argv in diagnostics. Keep only recognized flag names.
        flag = re.match(r"argument (--[\w-]+):", message)
        if flag and flag[1] in self._option_string_actions:
            self.fail(f"Invalid {flag[1]} value. See --help.")
        self.fail("Invalid or missing arguments. See --help.")

    def fail(self, message, code="CLI_ARGUMENT_ERROR"):
        message = sanitize(message)
        if self.json_errors:
            print(
                json.dumps(
                    {
                        "schema": "research.scout/1",
                        "schema_version": 1,
                        "tool": "scout",
                        "command": self.command,
                        "exit_code": 2,
                        "ok": False,
                        "error": {"code": code, "message": message},
                        "sources": [],
                        "answered_sources": [],
                        "summary": {
                            "total_sources": 0,
                            "answered": 0,
                            "fused_items": 0,
                            "unavailable": 0,
                            "skipped": 0,
                        },
                        "retrieved_at": datetime.now(UTC).isoformat(),
                    }
                )
            )
            self.exit(2)
        self.exit(2, f"scout: {code}: {message}\n")


def main(args=None):
    args = list(sys.argv[1:] if args is None else args)
    commands = ("search", "get", "fulltext", "cite-check")
    p = Parser(description=__doc__, allow_abbrev=False, epilog=EXITS)
    p.command = args[0] if args and args[0] in commands else None
    p.json_errors = "--format=json" in args or any(
        args[i : i + 2] == ["--format", "json"] for i in range(len(args))
    )
    sub = p.add_subparsers(dest="command", required=True)
    for cmd in commands:
        s = sub.add_parser(cmd, allow_abbrev=False, epilog=EXITS)
        s.command, s.json_errors = p.command, p.json_errors
        s.add_argument("query")
        s.add_argument(
            "--format",
            choices=["md", "json"],
            default="md",
            help="md or json (default md)",
        )
        s.add_argument(
            "--timeout",
            type=float,
            default=25,
            help="seconds per attempt, >0 to 300 (default 25)",
        )
        s.set_defaults(
            days=None, limit=10, include_auth_sources=False, sources=None, hub="models"
        )
        if cmd in ("get", "search"):
            s.add_argument("--sources", help="comma-separated source names")
        if cmd == "search":
            s.add_argument(
                "--local-pulse",
                default=os.getenv("RESEARCH_LOCAL_PULSE_DIR"),
                help="local index directory (default RESEARCH_LOCAL_PULSE_DIR)",
            )
            s.add_argument("--days", type=int, help="1 to 36500 (default unrestricted)")
            s.add_argument(
                "--profile",
                choices=[
                    "academic",
                    "code",
                    "community",
                    "cn",
                    "regulatory",
                    "all",
                    "tech",
                ],
                default="academic",
                help="source group (default academic)",
            )
            s.add_argument(
                "--limit", type=int, default=10, help="1 to 100 (default 10)"
            )
            s.add_argument(
                "--include-auth-sources",
                action="store_true",
                help="enable authenticated sources named in --sources (default off)",
            )
            s.add_argument(
                "--hub",
                choices=["models", "datasets", "spaces"],
                default="models",
                help="Hub collection (default models)",
            )
        elif cmd == "fulltext":
            s.add_argument(
                "--max-chars",
                type=int,
                default=80000,
                help="1 to 200000 (default 80000)",
            )
            s.add_argument(
                "--last-page", type=int, default=60, help="1 to 200 (default 60)"
            )
            s.add_argument("--out", help="new file under temporary root")
        elif cmd == "cite-check":
            s.add_argument("--bib", help="bibliography override for .tex only")
            s.add_argument(
                "--cache-dir",
                default=TMP / "research-scout-cache",
                help="default research-scout-cache under TMPDIR or ~/tmp",
            )
            s.add_argument(
                "--no-cache", action="store_true", help="skip all cache access"
            )
    o = p.parse_args(args)
    try:
        if not o.query.strip() or (
            o.command != "cite-check" and sanitize(o.query) != o.query
        ):
            p.fail("Use a nonempty public query without credentials.", "UNSAFE_QUERY")
        if not 0 < o.timeout <= 300:
            p.fail("--timeout must be greater than 0 and at most 300")
        if not 1 <= o.limit <= 100:
            p.fail("--limit must be between 1 and 100")
        if o.days is not None and not 1 <= o.days <= 36500:
            p.fail("--days must be between 1 and 36500")
        if (
            o.command == "cite-check"
            and o.bib is not None
            and Path(o.query).suffix != ".tex"
        ):
            p.fail("--bib requires a .tex input", "INCOMPATIBLE_OPTION")
        if o.sources is not None:
            o.sources = list(dict.fromkeys(o.sources.split(",")))
            if not set(o.sources) <= registry.keys():
                p.fail("Unknown --sources value.")
            if o.command == "search" and "arxiv-abs" in o.sources:
                p.fail("arxiv-abs requires get", "INCOMPATIBLE_OPTION")
        if o.include_auth_sources and not set(o.sources or []).intersection(AUTH):
            p.fail(
                "--include-auth-sources requires an explicit authenticated target in --sources",
                "INCOMPATIBLE_OPTION",
            )
        if o.command == "fulltext":
            if not 1 <= o.max_chars <= 200000 or not 1 <= o.last_page <= 200:
                p.fail("--max-chars must be 1 to 200000 and --last-page 1 to 200")
            if o.out:
                try:
                    target = checked_path(o.out)
                except ValueError:
                    p.fail("Use a new file under the temporary root.", "UNSAFE_PATH")
                if (
                    target.exists()
                    or not target.parent.is_dir()
                    or Path(o.out).expanduser().is_symlink()
                ):
                    p.fail("Use a new file under the temporary root.", "UNSAFE_PATH")
        d, status = report(o)
    except IncompatibleSource:
        p.fail("Select a source supporting this ID.", "INCOMPATIBLE_OPTION")
    except FileNotFoundError:
        p.fail(
            "Input file not found. Check the input and bibliography.", "INPUT_NOT_FOUND"
        )
    except UnicodeDecodeError:
        p.fail("Use UTF-8 input.", "INVALID_REF")
    except (UnsafePath, OSError, RuntimeError):
        p.fail("Check file permissions and avoid symbolic links.", "UNSAFE_PATH")
    except (
        ValueError,
        KeyError,
        TypeError,
        AttributeError,
        RecursionError,
        OverflowError,
    ):
        p.fail(
            "Check the reference, file format and compatible sources.", "INVALID_REF"
        )
    print(json.dumps(d, ensure_ascii=False) if o.format == "json" else markdown(d))
    return status


if __name__ == "__main__":
    raise SystemExit(main())
