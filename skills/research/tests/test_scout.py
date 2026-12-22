"""Network-free contract checks for scout."""

import argparse
import io
import json
import os
import sqlite3
import sys
import unittest
from contextlib import closing, redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import Mock, patch
from urllib.error import HTTPError, URLError

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import scout as s


def opts(**kw):
    return argparse.Namespace(
        **(
            {
                "command": "search",
                "query": "test",
                "days": None,
                "limit": 5,
                "timeout": 20,
                "include_auth_sources": False,
                "sources": None,
                "hub": "models",
                "max_chars": 100,
                "last_page": 60,
                "out": None,
                "no_cache": True,
                "cache_dir": s.TMP / "research-scout-cache",
            }
            | kw
        )
    )


def obs(n="arxiv", rank=1, **kw):
    data = s.record(
        "Long title about retrieval systems", "https://example.org/" + n, "2024", authors=["John Chen"], **kw
    )
    return s.SearchObservation("test", source=n, platform_group="academic", raw_rank=rank, **data)


class Contracts(unittest.TestCase):
    def setUp(self):
        for d in (s.cooling, s.strikes, s.last):
            d.clear()
        s.clock.end = s.time.monotonic() + 100
        self.open = self.enterContext(patch.object(s.http, "build_opener")).return_value.open
        self.enterContext(
            patch.object(s.socket, "getaddrinfo", return_value=[(0, 0, 0, 0, ("127.0.0.1", 443))])
        )
        self.enterContext(patch.object(s.shutil, "which", return_value=None))
        self.run_cli = self.enterContext(patch.object(s.subprocess, "run"))
        self.enterContext(patch.dict(os.environ, {}, clear=True))
        self.enterContext(patch.object(s.time, "sleep"))

    def command(self, *args):
        with redirect_stdout(io.StringIO()) as stream:
            rc = s.main([*args, "--format", "json"])
        return rc, json.loads(stream.getvalue())

    def test_u1_adapters(self):
        paper = {"title": "test", "id": "2402.14207", "url": "https://example.org/a"}
        fixtures = {
            "openalex": {
                "results": [
                    {**paper, "id": paper["url"], "abstract_inverted_index": {"beta": [1], "alpha": [0]}}
                ]
            },
            "crossref": {
                "message": {"items": [{"title": ["test"], "URL": paper["url"], "DOI": "10.1234/X"}]}
            },
            "semantic-scholar": {"data": [paper]},
            "hf-papers": [{"paper": paper}],
            "openreview": {"notes": [{"id": "note", "content": {"title": {"value": "test"}}}]},
            "dblp": {
                "result": {
                    "hits": {
                        "hit": [
                            {"info": {**paper, "authors": {"author": a}}}
                            for a in ({"text": "Li"}, ["Li", "Xu"])
                        ]
                    }
                }
            },
            "europepmc": {"resultList": {"result": [{**paper, "source": "MED"}]}},
            "github": {"items": [{"full_name": "org/test", "html_url": paper["url"]}]},
            "hf-hub": [{"id": "org/test"}],
            "modelscope": {"Data": {"Models": [{"Path": "org", "Name": "test"}]}},
            "hn": {"hits": [{**paper, "objectID": "123"}]},
            "bluesky": {
                "posts": [
                    {"record": {"text": "test"}, "author": {"handle": "example.org"}, "uri": "at://p/x"}
                ]
            },
            "lobsters": [paper],
            "sec-edgar": {
                "hits": {
                    "hits": [
                        {
                            "_id": "123-456:r.htm",
                            "_source": {"form": "8-K", "display_names": ["test"], "ciks": ["001"]},
                        }
                    ]
                }
            },
            "federal-register": {"results": [{**paper, "html_url": paper["url"]}]},
            "arxiv": '<feed xmlns="http://www.w3.org/2005/Atom"><entry><id>https://arxiv.org/abs/2402.14207v2</id><title>test</title></entry></feed>',
        }
        os.environ["RESEARCH_CONTACT_EMAIL"] = "test@example.org"
        for n, data in fixtures.items():
            with (
                self.subTest(n=n),
                patch.object(
                    s, "fetch", return_value=data if isinstance(data, str) else json.dumps(data)
                ) as fetch,
            ):
                rows = s.Adapter(s.registry[n]).fetch("test", opts(limit=100))
                r = rows[0]
                self.assertIsInstance(r, s.SearchObservation)
                self.assertTrue(r.url.startswith("https://"))
                self.assertIn("test", r.title)
                self.assertEqual((r.source, r.raw_rank), (n, 1))
                if n == "dblp":
                    self.assertEqual([x.authors for x in rows], [("Li",), ("Li", "Xu")])
                if n == "openalex":
                    self.assertEqual(r.snippet, "alpha beta")
                if n == "arxiv":
                    self.assertEqual(r.ids["arxiv"], "2402.14207")
                if n == "openreview":
                    self.assertEqual(fetch.call_args.args[1]["term"], "test")
                if n == "bluesky":
                    self.assertNotIn("cursor", fetch.call_args.args[0])
                    self.assertIn("limit=50", fetch.call_args.args[0])
                if n == "sec-edgar":
                    self.assertIn("test@example.org", fetch.call_args.args[2]["User-Agent"])
        with patch.object(s, "cli", return_value=[{"fullName": "a/b", "url": paper["url"]}]):
            self.assertEqual(next(s.code("github", "test", opts()))["title"], "a/b")

    def test_u2_http(self):
        url = "https://example.org"
        for err, state in [
            (HTTPError(url, 404, "", {}, None), "not-found"),
            (TimeoutError(), "unavailable"),
            (URLError("private"), "unavailable"),
        ]:
            self.open.side_effect = err
            self.assertEqual(s.attempt(str(type(err)), lambda url=url: s.fetch(url))[0], state)
        self.open.side_effect = None
        r = self.open.return_value.__enter__.return_value
        r.status = 202
        self.assertEqual(
            s.attempt("challenge", lambda url=url: s.fetch(url)), ("unavailable", "bot_challenge")
        )
        r.status = 200
        r.read.return_value = b" <html>"
        self.assertEqual(s.attempt("json", lambda: s.api(url))[0], "unavailable")
        r.read.return_value = s.gzip.compress(b"[]")
        self.assertEqual(s.api(url), [])

    def test_u3_limits(self):
        for code, headers, delay in [(503, {}, 3), (429, {"Retry-After": "20"}, 10)]:
            url = "https://example.org/"
            self.open.reset_mock()
            self.open.side_effect = HTTPError(url, code, "", headers, None)
            self.assertEqual(
                s.attempt(str(code), lambda url=url: s.fetch(url)), ("unavailable", "rate_limited")
            )
            s.time.sleep.assert_any_call(delay)
            self.assertEqual(self.open.call_count, 2)
            self.assertEqual(s.attempt(str(code), lambda url=url: s.fetch(url))[0], "skipped")
            s.cooling[str(code)] = 0
            self.assertEqual(s.attempt(str(code), lambda: 1), ("ok", 1))
        self.assertEqual(s.attempt("other", lambda url=url: s.fetch(url))[1], "http_429_circuit_open")
        self.assertEqual(self.open.call_count, 2)

    def test_u3_cli(self):
        with patch.object(s.shutil, "which", return_value="unicli"):
            for code, state in [("SITE_NOT_FOUND", "not-found"), ("ERR", "unavailable")]:
                self.run_cli.return_value = Mock(
                    stdout=json.dumps({"ok": False, "error": {"code": code}}), returncode=1
                )
                self.assertEqual(s.attempt(code, lambda: s.cli("unicli", "x"))[0], state)
            self.assertEqual(self.run_cli.call_count, 2)

    def test_u4_bridge(self):
        from dataclasses import replace

        a = obs(arxiv="2402.14207v1", metrics={"citations": 3})
        b = replace(obs("crossref", 3, doi="10.1234/X", metrics={"citations": 7}), title="Other")
        c = replace(obs("openalex", 2, doi="10.1234/x", arxiv="2402.14207", snippet="new"), title="Bridge")
        (r,) = s.fuse([replace(a, raw_rank=5), b, c, a])
        self.assertEqual(r["snippet"], "new")
        self.assertEqual(r["metrics"]["citations"], 7)
        self.assertAlmostEqual(r["score"], 1 / 61 + 1 / 62 + 1 / 63)

    def test_u5_consensus(self):
        entry = {"title": "Long title about retrieval systems", "author": "Lin"}

        def wave(names, q, o, h):
            h.extend({"source": n, "state": "ok"} for n in names if n in s.GENERAL[:count])
            return rows

        with patch.object(s, "run_sources", side_effect=wave):
            for count, rows, expected in [
                (2, [], "unchecked"),
                (3, [], "unresolved"),
                (3, [obs()], "mismatch"),
            ]:
                self.assertEqual(s.verify(entry, opts(), [])["status"], expected)
            with patch.object(s, "lookup", return_value=("uncertain", {})):
                self.assertEqual(s.verify({**entry, "doi": "10.1234/x"}, opts(), [])["status"], "unchecked")
            with patch.object(s, "lookup", return_value=("not-found", {})):
                self.assertEqual(s.verify({**entry, "doi": "10.1234/x"}, opts(), [])["status"], "mismatch")
            with patch.object(s, "public_page", return_value=s.Page("<title>Else</title>")):
                self.assertEqual(
                    s.verify({"type": "misc", "url": "https://example.org"}, opts(), [])["status"], "web"
                )
        for states, result in [
            ([s.NotFound, s.Unavailable("timeout")], "uncertain"),
            ([s.NotFound, s.NotFound], "not-found"),
        ]:
            with patch.object(s.Adapter, "fetch", side_effect=states):
                s.cooling.clear()
                self.assertEqual(s.lookup("10.1234/x", opts(sources=["crossref", "openalex"]), [])[0], result)
        self.assertEqual(s.similarity(entry["title"], entry["title"] + ": ideas"), 1)
        for y, d in [(2027, []), (2021, ["year"])]:
            self.assertEqual(
                s.compare({"year": y, "journal": "journal"}, s.asdict(obs(arxiv="2402.14207"))), d
            )
        old = s.cache_key(entry)
        with patch.object(Path, "read_bytes", return_value=b"changed"):
            self.assertNotEqual(old, s.cache_key(entry))
        with (
            patch.object(s, "entries", return_value=[entry]),
            patch.object(s, "verify", return_value={"status": "unchecked"}),
            patch.object(s, "cache_key", return_value=old),
            patch.object(Path, "open") as write,
        ):
            s.cite(opts(no_cache=False), [])
            write.assert_not_called()

    def test_u5_tex(self):
        docs = {
            "main.tex": r"\input{part}\bibliography{refs}",
            "part.tex": r"\citep{a,b}",
            "refs.bib": "@article{a, title={Test {A}}, year=2020}",
        }
        with patch.object(Path, "read_text", lambda p: docs[p.name]):
            entries = s.entries(opts(query="main.tex", bib=None))
            self.assertEqual(entries[0]["year"], "2020")
            self.assertTrue(entries[1]["missing"])
        with patch.object(s, "entries", return_value=[{"missing": True, "key": "a"}]):
            self.assertEqual(self.command("cite-check", "main.tex")[0], 4)

    def test_u6_cascade(self):
        with (
            patch.object(s, "fetch", return_value="<article>" + "a" * 500 + "</article>"),
            patch.object(s, "cli", return_value="b" * 2001),
        ):
            d = s.fulltext(opts(query="arxiv:2402.14207"), [])
            self.assertEqual((len(d["text"]), d["truncated"], len(d["tried"])), (100, True, 2))
        with (
            patch.object(s, "fetch", return_value="<article>" + "a" * 2000 + "</article>"),
            patch.object(s, "lookup", return_value=("ok", {"snippet": "abstract"})),
        ):
            rc, d = self.command("fulltext", "arxiv:2402.14207")
            self.assertEqual(d["status"], "abstract_only")
            self.assertEqual(len(d["tried"]), 3)
        with patch.object(s, "fetch", side_effect=TimeoutError()):
            rc, d = self.command("fulltext", "arxiv:2402.14207")
            self.assertEqual((rc, d["status"]), (3, "unavailable"))

    def test_u7_fallback(self):
        with patch.object(s, "api", return_value={"items": []}):
            rc, d = self.command(
                "search", "test", "--sources", "github,unicli-juejin", "--local-pulse", "absent"
            )
            self.assertEqual((rc, len(d["sources"])), (0, 2))
            self.assertEqual(d["sources"][1]["state"], "skipped")
        self.assertEqual(self.command("search", "q", "--profile", "cn")[0], 3)
        self.run_cli.assert_not_called()
        with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as raised:
            s.main(["search", "q", "--limit", "0"])
        self.assertEqual(raised.exception.code, 2)

    def test_u7_local(self):
        import tempfile

        root = Path(tempfile.mkdtemp(dir=s.TMP))
        folder = root / "pulse"
        folder.mkdir()
        p = folder / "latest.json"
        p.write_text('[{"title":"Test","url":"https://example.org"}]')
        with closing(sqlite3.connect(root / "catalog.sqlite")) as db:
            db.execute("create table works(title,url)")
            db.execute("insert into works values('test2','https://example.org/b')")
            db.commit()
        before = {f: f.stat().st_mtime_ns for f in root.rglob("*")}
        rc, d = self.command("search", "test", "--profile", "cn", "--local-pulse", str(root))
        self.assertEqual((rc, len(d["items"]), d["items"][0]["source"]), (0, 2, "local-pulse"))
        self.assertEqual(before, {f: f.stat().st_mtime_ns for f in root.rglob("*")})

    def test_u8_safety(self):
        data = {
            "a": [
                dict.fromkeys(["cookie", "authorization", "token", "xsec_token", "password"], "hidden"),
                "https://user:hidden@a.org/p?id=2&token=hidden#hidden",
                "Authorization: Bearer hidden",
            ]
        }
        self.assertNotIn("hidden", json.dumps(s.sanitize(data)))
        with patch.object(s.shutil, "which", return_value="unicli"):
            rc, d = self.command("search", "test", "--sources", ",".join(s.AUTH))
            self.assertEqual(rc, 3)
            self.assertEqual(d["summary"]["skipped"], 4)
            self.run_cli.assert_not_called()
        with self.assertRaises(s.Skip):
            s.public_page("https://localhost")
        with self.assertRaises(s.Skip):
            s.api("https://efts.sec.gov/LATEST/search-index")
        with self.assertRaises(ValueError):
            s.checked_path(Path.home() / "unsafe")
        self.assertEqual(s.checked_path(opts().cache_dir).parent, Path.home() / "tmp")

    def test_u8_unsafe_and_malformed(self):
        with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            s.main(["search", "token=synthetic"])
        self.open.assert_not_called()
        with patch.object(s, "api", return_value={"error": True}):
            rc, d = self.command("search", "query", "--sources", "crossref")
            self.assertEqual((rc, d["sources"][0]["error_class"]), (3, "parse_error"))
            self.assertNotIn("crossref", s.cooling)
        with (
            patch.object(s, "fetch", return_value="<html>" + "a" * 3000 + "</html>"),
            patch.object(s, "lookup", return_value=("uncertain", {})),
        ):
            self.assertEqual(s.fulltext(opts(query="arxiv:2402.14207"), [])["status"], "unavailable")
        with patch.object(s, "api", side_effect=s.NotFound):
            rc, d = self.command("search", "query", "--sources", "openalex")
            self.assertEqual((rc, d["sources"][0]["state"]), (3, "unavailable"))

    def test_profiles_and_formats(self):
        with patch.object(s, "api", return_value={"id": "org/model"}) as api:
            rc, d = self.command("get", "hf:datasets:org/model")
            self.assertEqual((rc, d["item"]["id"]), (0, "hf:datasets:org/model"))
            self.assertIn("/datasets/", api.call_args.args[0])
        with patch.object(s, "api", return_value={"hits": []}), redirect_stdout(io.StringIO()) as stream:
            self.assertEqual(s.main(["search", "term", "--sources", "hn", "--format", "md"]), 0)
            self.assertIn("| hn | ok | 0 |", stream.getvalue())
        with patch.object(s, "public_cli", return_value=[{"title": "test", "url": "https://example.org"}]):
            rc, d = self.command("search", "test", "--sources", "unicli-v2ex")
            self.assertEqual((rc, d["items"][0]["platform_group"]), (0, "cn"))
        with patch.object(
            s, "api", return_value={"content": s.base64.b64encode(b"x" * 3000), "body": "a" * 2100}
        ):
            rc, d = self.command("fulltext", "github:org/repo")
            self.assertEqual((rc, d["extractor"]), (0, ["github-readme", "github-release"]))
        with (
            patch.object(s, "lookup", return_value=("ok", {"ids": {"pmcid": "PMC42"}})),
            patch.object(s, "fetch", return_value="<body>" + "a" * 2200 + "</body>"),
        ):
            self.assertEqual(s.fulltext(opts(query="10.1234/abc"), [])["extractor"], ["pmc-xml"])

    def test_package(self):
        import re

        root = Path(__file__).resolve().parents[1]
        entry = (root / "SKILL.md").read_text()
        self.assertTrue(90 <= len(entry.splitlines()) <= 110)
        self.assertLess(len(entry.encode()), 6000)
        self.assertTrue(entry.split("---", 2)[2].isascii())
        refs = root / "references"
        for file in refs.glob("*.md"):
            self.assertTrue(file.read_text().isascii())
            self.assertIn("references/" + file.name + "#", entry)
        catalog = (refs / "sources.md").read_text()
        rows = re.findall(r"^\| SRC-(\d+) \| (.+) \| (\d{4}-\d{2}-\d{2}) \| (.+) \|$", catalog, re.MULTILINE)
        self.assertEqual([int(row[0]) for row in rows], list(range(1, 16)))
        for _, item, day, license_scope in rows:
            self.assertIn("https://", item)
            self.assertTrue(license_scope)
            s.datetime.fromisoformat(day)
        for project in (
            "anthropics/skills",
            "agentskills.io",
            "open_deep_research",
            "stanford-oval/storm",
            "2402.14207",
            "introducing-deep-research",
            "gpt-researcher",
            "deer-flow",
            "paper-search-mcp",
            "Dabao-Team/lineage",
            "mattpocock/skills",
        ):
            self.assertIn(project, catalog)
