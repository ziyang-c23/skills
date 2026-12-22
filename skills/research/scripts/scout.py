"""Read-only multi-source research client. Python 3.12."""

import argparse
import base64
import gzip
import hashlib
import html
import io
import ipaddress
import json
import os
import re
import shutil
import socket
import sqlite3
import subprocess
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
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import parse_qsl, quote, urlencode, urlsplit, urlunsplit

TMP = Path.home() / "tmp"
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
    if not isinstance(x, str):
        return x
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
serial = threading.Semaphore(1)
clock = threading.local()
interval = {
    "arxiv.org": 3,
    "export.arxiv.org": 3,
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
        "User-Agent": "ResearchScout/1.0",
        "Accept-Encoding": "gzip",
        **(headers or {}),
    }
    if body is not None:
        h["Content-Type"] = "application/json"
    req = http.Request(url, json.dumps(body).encode() if body is not None else None, h)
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
                    wait = int((e.headers or {}).get("Retry-After", "3"))
                except ValueError:
                    wait = 3
                time.sleep(min(remaining(), 10, max(wait, 0)))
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
        headers["User-Agent"] = "ResearchScout/1.0 " + email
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
    if TMP.is_symlink():
        raise Skip("unsafe temporary directory")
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
        if s.auth_required and not opts.include_auth_sources:
            raise Skip("auth disabled")
        out = []
        for i, row in enumerate(s.loader(s.name, query, opts), 1):
            d = sanitize(row)
            if not d["url"] or not d["title"]:
                raise ValueError
            if opts.days and d["published_at"] < since(opts):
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
        self.hidden = 0
        self.tag = ""
        self.feed(raw)

    def handle_starttag(self, tag, attrs):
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
                    "select": "id,title,doi,publication_date,abstract_inverted_index,authorships,cited_by_count,ids,primary_location,open_access",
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
            t = row.get("pdate") or row.get("cdate")
            yield record(
                r["title"],
                "https://openreview.net/forum?id=" + row["id"],
                datetime.fromtimestamp(t / 1000, UTC) if t else "",
                r.get("abstract"),
                r.get("authors"),
                r.get("venue"),
                openreview=row["id"],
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
                "query": 'DOI:"' + q + '"' if exact else q,
                "format": "json",
                "pageSize": k,
                "resultType": "lite",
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
    for f in files:
        if not f.is_file() or not f.resolve().is_relative_to(root):
            continue
        if o.days and f.name[0].isdigit() and f.stem < since(o):
            continue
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
                rows = unpack(json.loads(f.read_text()))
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
        except (sqlite3.Error, ValueError, OSError, AttributeError):
            continue
    for _, row in sorted(hits, key=lambda x: -x[0]):
        yield row


def fold(s):
    return re.sub(
        "[^a-z0-9\u3400-\u9fff]",
        "",
        unicodedata.normalize("NFKD", re.sub(r"\\[a-zA-Z]+", "", s)).lower(),
    )


def fuse(rows):
    groups = {}
    alias = {}
    for i, r in enumerate(rows):
        keys = {
            k + ":" + v.lower() if k != "openreview" else k + ":" + v
            for k, v in r.ids.items()
        }
        keys.add("url:" + r.url.rstrip("/"))
        if r.code_url.startswith("https://github.com/"):
            keys.add(
                "github:"
                + r.code_url.rstrip("/").removeprefix("https://github.com/").lower()
            )
        if len(title := fold(r.title)) >= 12:
            keys.add("title:" + title)
        matches = {alias[k] for k in keys if k in alias}
        root = min(matches, default=i)
        group = groups.setdefault(root, [])
        for other in sorted(matches - {root}):
            group.extend(groups.pop(other))
            keys.update(k for k, v in alias.items() if v == other)
        group.append(r)
        alias.update(dict.fromkeys(keys, root))
    out = []
    for group in groups.values():
        d = asdict(group[0])
        ranks = {}
        for r in group:
            ranks[r.source] = min(ranks.get(r.source, r.raw_rank), r.raw_rank)
            for key, value in asdict(r).items():
                if not d[key]:
                    d[key] = value
            d["ids"].update(r.ids)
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
    "arxiv": ["arxiv-abs", "semantic-scholar", "arxiv"],
    "doi": ["crossref", "openalex", "semantic-scholar", "europepmc"],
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
        "cik": r"\d{1,10}",
    }
    if not re.fullmatch(patterns[o.kind], q) or set(q.split("/")) & {".", ".."}:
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
            raise ValueError
    start = len(h)
    for n in names:
        if rows := run_sources([n], q, opts, h):
            return "ok", asdict(rows[0])
    misses = {x["source"] for x in h[start:] if x["state"] == "not-found"}
    if {"arxiv", "arxiv-abs"} <= misses:
        misses.remove("arxiv")
    return ("not-found" if len(misses) >= 2 else "uncertain"), {}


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
                headers={"Host": u.hostname, "User-Agent": "ResearchScout/1.0"},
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
    p = Path(path).expanduser().resolve()
    if TMP.is_symlink() or not p.is_relative_to(TMP) or p == TMP:
        raise ValueError
    return p


def fulltext(o, h):
    q = parse_ref(o.query, o)
    routes = []
    abstract = ""
    if o.kind == "arxiv":

        def article():
            raw = fetch(AR + "html/" + q)
            if not re.search(r"<(?:article|section)\b", raw, re.IGNORECASE):
                raise Unavailable("no_article")
            return "\n".join(Page(raw).parts)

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


def bibliography(path):
    raw = path.read_text()
    if path.suffix == ".json":
        return unpack(json.loads(raw))
    if path.suffix == ".md":
        return [
            {"title": title, "url": url, "type": "online"}
            for title, url in re.findall(r"\[([^\]]+)\]\((https?://[^)]+)\)", raw)
        ]
    if path.suffix != ".bib":
        raise ValueError
    entries = []
    for match in re.finditer(
        r"@(\w+)\s*\{\s*([^,\s]+)\s*,(.*?)(?=\s*@\w+\s*\{|\Z)", raw, re.DOTALL
    ):
        kind, key, body = match.groups()
        if kind.lower() in ("comment", "preamble", "string"):
            continue
        row = {"type": kind.lower(), "key": key}
        for f in re.finditer(
            r'(\w+)\s*=\s*(\{(?:[^{}]|\{[^{}]*\})*\}|"[^"]*"|\d+)', body
        ):
            v = f[2]
            row[f[1].lower()] = v if v.isdigit() else v[1:-1].strip()
        entries.append(row)
    return entries


def entries(o):
    p = Path(o.query)
    if p.suffix != ".tex":
        return bibliography(p)
    root = p.resolve().parent
    seen = set()
    keys = []
    bibs = []

    def visit(f):
        f = f.resolve()
        if not f.is_relative_to(root):
            raise ValueError
        if f in seen:
            return
        seen.add(f)
        raw = re.sub(r"(?<!\\)%.*", "", f.read_text())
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
                    b = (root / (a if a.endswith(".bib") else a + ".bib")).resolve()
                    if not b.is_relative_to(root):
                        raise ValueError
                    bibs.append(b)
                else:
                    keys.append(a)

    visit(p)
    refs = {
        r["key"]: r
        for b in ([Path(o.bib)] if o.bib else bibs or [p.with_suffix(".bib")])
        for r in bibliography(b)
    }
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
    if e.get("year"):
        if not r["published_at"][:4].isdigit():
            diffs.append("unknown year")
        else:
            gap = int(e["year"]) - int(r["published_at"][:4])
            venue = e.get("journal") or e.get("booktitle")
            formal = venue and not re.search("arxiv|preprint", venue, re.IGNORECASE)
            if gap < -1 or (gap > 1 and not (formal and "arxiv" in r["ids"])):
                diffs.append("year")
    return diffs


def verify(e, o, h):
    title = str(e.get("title") or "")
    url = clean_url(e.get("url") or "")
    doi = re.sub(
        r"^(?:doi:\s*)?(?:https?://(?:dx\.)?doi\.org/)?",
        "",
        (e.get("doi") or "").strip(),
        flags=re.IGNORECASE,
    )
    arxiv = (e.get("arxiv") or "").strip()
    aid = re.sub(
        r"^(?:arxiv:\s*|https?://arxiv\.org/abs/)",
        "",
        (arxiv or (e.get("eprint") or "").strip()).rstrip("/"),
        flags=re.IGNORECASE,
    )
    if doi:
        ref = "doi:" + doi
    elif aid and (arxiv or re.fullmatch(ARXIV_ID, aid)):
        ref = "arxiv:" + aid
    elif openreview := (e.get("openreview") or "").strip():
        ref = "openreview:" + openreview
    elif github := (e.get("github") or "").strip():
        ref = "github:" + github
    else:
        ref = ""
        for pattern, kind in [
            (r"https?://(?:dx\.)?doi\.org/(.+)", "doi"),
            (rf"https?://arxiv\.org/abs/({ARXIV_ID})/?", "arxiv"),
            (r"https://github\.com/([\w-]+/[\w.-]+)/?", "github"),
            (r"https://openreview\.net/forum\?id=([\w-]+)", "openreview"),
        ]:
            if match := re.fullmatch(pattern, url):
                ref = kind + ":" + match[1]
                break
    if ref:
        status, r = lookup(ref, o, h)
        if r:
            diffs = compare(e, r)
            return {
                "status": "unchecked"
                if any(x.startswith("unknown") for x in diffs)
                else "mismatch"
                if diffs
                else "verified",
                "source": r["source"],
                "url": r["url"],
                "differences": diffs,
            }
        if status == "uncertain":
            return {"status": "unchecked", "reason": "insufficient ID responses"}
    answered = set()
    near = {}
    who = first_surname(e)
    if title:
        for q in [title, title + " " + who] if who else [title]:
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
                    if similarity(title, row.title) < 0.88:
                        continue
                    diffs = compare(e, asdict(row))
                    if ref:
                        diffs.append("identifier")
                    candidate = {
                        "source": row.source,
                        "url": row.url,
                        "differences": diffs,
                    }
                    if not diffs:
                        return dict(status="verified", **candidate)
                    if not near or not any(x.startswith("unknown") for x in diffs):
                        near = candidate
    if url and not ref:
        state, page = attempt("web", lambda: public_page(url), o.timeout)
        h.append({"source": "web", "state": state, "count": int(state == "ok")})
        if state == "ok":
            actual = page.first("citation_title") or page.first("title")
            if (
                title
                and similarity(title, actual) >= 0.88
                and not (e.get("year") or e.get("author"))
            ):
                return {"status": "verified", "url": url}
            if e.get("type") in ("misc", "online"):
                return {"status": "web", "url": url}
    if len(answered) < 3 or any(
        x.startswith("unknown") for x in near.get("differences", [])
    ):
        return dict(status="unchecked", **near)
    return dict(status="mismatch" if near else "unresolved", **near)


def cache_key(entry):
    return hashlib.sha256(
        Path(__file__).read_bytes() + json.dumps(entry, sort_keys=True).encode()
    ).hexdigest()[:32]


def cite(o, h):
    results = []
    for i, e in enumerate(entries(o), 1):
        if not isinstance(e, dict):
            results.append(
                {"key": str(i), "status": "unchecked", "reason": "invalid reference"}
            )
            continue
        e = sanitize(e)
        key = e.get("key", str(i))
        if e.get("missing"):
            results.append({"key": key, "status": "missing"})
            continue
        cache = checked_path(Path(o.cache_dir) / (cache_key(e) + ".json"))
        if not o.no_cache and cache.is_file():
            result = json.loads(cache.read_text())
            h.append({"source": "cache", "state": "ok", "count": 1})
        else:
            try:
                result = sanitize(verify(e, o, h))
            except (KeyError, ValueError, TypeError, AttributeError, IndexError):
                result = {"status": "unchecked", "reason": "invalid reference"}
            if not o.no_cache and result["status"] != "unchecked":
                cache.parent.mkdir(parents=True, exist_ok=True)
                try:
                    with cache.open("x") as f:
                        json.dump(result, f)
                except FileExistsError:
                    pass
        results.append(dict(result, key=key))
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
            "profile": o.profile,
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
    answered = sorted({x["source"] for x in h if x["state"] in ("ok", "not-found")})
    summary = {
        "total_sources": len({x["source"] for x in h}),
        "answered": len(answered),
        "fused_items": len(data.get("items", [])) if o.command == "search" else 0,
    }
    for state in ("unavailable", "skipped"):
        summary[state] = len({x["source"] for x in h if x["state"] == state})
    data.update(
        schema="research.scout/1",
        command=o.command,
        sources=h,
        answered_sources=answered,
        summary=summary,
        retrieved_at=datetime.now(UTC).isoformat(),
    )
    if o.command == "fulltext" and data["status"] == "unavailable":
        return sanitize(data), 3
    return sanitize(data), 4 if data.get("problem_count") else 0 if answered else 3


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
        if r.get("differences"):
            lines.append("  " + str(r["differences"]))
    rest = {
        k: v for k, v in d.items() if k not in ("sources", "items", "tried", "text")
    }
    lines.extend(
        "    " + line
        for line in json.dumps(rest, ensure_ascii=False, indent=2).splitlines()
    )
    lines.extend("    " + line for line in d.get("text", "").splitlines())
    return "\n".join(lines)


def main(args=None):
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest="command", required=True)
    for cmd in ("search", "get", "fulltext", "cite-check"):
        s = sub.add_parser(cmd)
        s.add_argument("query")
        s.add_argument("--format", choices=["md", "json"], default="md")
        s.add_argument("--timeout", type=float, default=25)
        s.set_defaults(
            days=None, limit=10, include_auth_sources=False, sources=None, hub="models"
        )
        if cmd in ("get", "search"):
            s.add_argument("--sources")
        if cmd == "search":
            s.add_argument(
                "--local-pulse", default=os.getenv("RESEARCH_LOCAL_PULSE_DIR")
            )
            s.add_argument("--days", type=int)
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
            )
            s.add_argument("--limit", type=int, default=10)
            s.add_argument("--include-auth-sources", action="store_true")
            s.add_argument(
                "--hub", choices=["models", "datasets", "spaces"], default="models"
            )
        elif cmd == "fulltext":
            s.add_argument("--max-chars", type=int, default=80000)
            s.add_argument("--last-page", type=int, default=60)
            s.add_argument("--out")
        elif cmd == "cite-check":
            s.add_argument("--bib")
            s.add_argument("--cache-dir", default=TMP / "research-scout-cache")
            s.add_argument("--no-cache", action="store_true")
    o = p.parse_args(args)
    try:
        if (
            not o.query.strip()
            or (o.command == "search" and sanitize(o.query) != o.query)
            or not 0 < o.timeout <= 300
            or not 1 <= o.limit <= 100
            or (o.days is not None and not 1 <= o.days <= 36500)
        ):
            raise ValueError
        if o.sources is not None:
            o.sources = list(dict.fromkeys(o.sources.split(",")))
            if not set(o.sources) <= registry.keys():
                raise ValueError
        if o.command == "fulltext":
            if not 1 <= o.max_chars <= 200000 or not 1 <= o.last_page <= 200:
                raise ValueError
            if o.out:
                target = checked_path(o.out)
                if (
                    target.exists()
                    or not target.parent.is_dir()
                    or Path(o.out).expanduser().is_symlink()
                ):
                    raise ValueError
        d, status = report(o)
    except (ValueError, KeyError, TypeError, OSError, AttributeError, RecursionError):
        p.error("invalid reference, options or file")
    print(json.dumps(d, ensure_ascii=False) if o.format == "json" else markdown(d))
    return status


if __name__ == "__main__":
    raise SystemExit(main())
