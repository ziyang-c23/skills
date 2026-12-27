"""Network-free contract checks for scout."""

import argparse
import io
import json
import os
import sqlite3
import sys
import tempfile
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
        "Long title about retrieval systems",
        "https://example.org/" + n,
        "2024",
        authors=["John Chen"],
        **kw,
    )
    return s.SearchObservation(
        "test", source=n, platform_group="academic", raw_rank=rank, **data
    )


class Contracts(unittest.TestCase):
    def setUp(self):
        base = Path(
            os.environ.get("TMPDIR")
            or Path(__file__).resolve().parents[3] / "tmp" / "test_scout"
        )
        base.mkdir(parents=True, exist_ok=True)
        root = Path(self.enterContext(tempfile.TemporaryDirectory(dir=base))).resolve()
        self.enterContext(patch.object(s, "TMP", root))
        for d in (s.cooling, s.strikes, s.last):
            d.clear()
        s.clock.end = s.time.monotonic() + 100
        self.open = self.enterContext(
            patch.object(s.http, "build_opener")
        ).return_value.open
        self.enterContext(
            patch.object(
                s.socket, "getaddrinfo", return_value=[(0, 0, 0, 0, ("127.0.0.1", 443))]
            )
        )
        self.enterContext(patch.object(s.shutil, "which", return_value=None))
        self.run_cli = self.enterContext(patch.object(s.subprocess, "run"))
        self.enterContext(patch.dict(os.environ, {}, clear=True))
        self.enterContext(patch.object(s.time, "sleep"))

    def command(self, *args):
        with redirect_stdout(io.StringIO()) as stream:
            rc = s.main([*args, "--format", "json"])
        return rc, json.loads(stream.getvalue())

    def test_dblp_v1_json(self):
        info = {
            "title": "Index",
            "url": "https://dblp.org/rec/example",
            "authors": {"author": {"@pid": "1/2", "text": "Li"}},
        }
        data = {
            "result": {"hits": {"@total": "1", "hit": [{"@id": "1", "info": info}]}}
        }
        with patch.object(s, "fetch", return_value=json.dumps(data)) as fetch:
            (row,) = s.Adapter(s.registry["dblp"]).fetch("test", opts())
        url, _, headers = fetch.call_args.args
        self.assertEqual(url.split("?")[0], "https://api.dblp.org/v1/search/publ/api")
        self.assertEqual(headers["Accept"], "application/json")
        self.assertEqual(row.authors, ("Li",))

    def test_exit_contract(self):
        docs = {
            "main.tex": r"\cite{missing}\bibliography{refs}",
            "refs.bib": "@article{other,title={Example}}",
        }
        with patch.object(s, "read_reference", lambda p, root=None: docs[p.name]):
            rc, d = self.command("cite-check", "main.tex", "--no-cache")
        self.assertEqual(
            (rc, d["items"][0]["status"], d["answered_sources"]), (4, "missing", [])
        )
        with patch.object(s, "entries", return_value=[{}]):
            rc, d = self.command("cite-check", "refs.json", "--no-cache")
            self.assertEqual(
                (rc, d["unchecked_count"], d["answered_sources"]), (3, 1, [])
            )
            with patch.object(s, "cached_item", return_value={"status": "verified"}):
                rc, d = self.command("cite-check", "refs.json")
                self.assertEqual((rc, d["answered_sources"]), (0, ["cache"]))

    def test_exit_guidance(self):
        body = (Path(__file__).resolve().parents[1] / "SKILL.md").read_text()
        rows = {
            int(line[9]): line.lower()
            for line in body.splitlines()
            if line.startswith("- **Exit ")
        }
        self.assertEqual(set(rows), {0, 2, 3, 4})
        self.assertIn("missing keys", rows[4])
        self.assertNotIn("missing keys", rows[3])
        self.assertIn("fulltext", rows[3])
        self.assertIn("cache", rows[0])
        self.assertIn("local-pulse", rows[0])

    def test_openalex_incomplete_authorships(self):
        for authors, expected in [
            ([{"author": {"display_name": "  "}}], ()),
            ([None, 7, {"author": {"display_name": " Li "}}], ("Li",)),
            ([{"author": 42}, {"author": {"display_name": True}}], ()),
        ]:
            paper = {
                "id": "https://openalex.org/W1",
                "title": "Example",
                "authorships": authors,
            }
            with (
                self.subTest(authors=authors),
                patch.object(s, "api", return_value={"results": [paper]}),
            ):
                (row,) = s.Adapter(s.registry["openalex"]).fetch("test", opts())
                self.assertEqual(row.authors, expected)
                self.assertEqual(
                    s.compare({"author": "Li"}, s.asdict(row)),
                    [] if expected else ["unknown author"],
                )

    def test_nullable_author_and_blank_identifiers(self):
        for author in (None, [None]):
            with (
                self.subTest(author=author),
                patch.object(s, "lookup", return_value=("ok", s.asdict(obs()))),
            ):
                self.assertEqual(
                    s.verify({"author": author, "doi": "10.1234/x"}, opts(), [])[
                        "status"
                    ],
                    "verified",
                )
        for field in ("arxiv", "openreview", "github"):
            with (
                self.subTest(field=field),
                patch.object(
                    s, "run_sources", return_value=[obs("crossref", is_retracted=False)]
                ) as search,
            ):
                result = s.verify({field: "   ", "title": obs().title}, opts(), [])
                self.assertEqual(result["status"], "verified")
                self.assertEqual(search.call_args.args[1], obs().title)
        for entry, ref in [
            ({"arxiv": "  ", "eprint": "2402.14207"}, "arxiv:2402.14207"),
            ({"github": " org/repo "}, "github:org/repo"),
            ({"openreview": " paper "}, "openreview:paper"),
        ]:
            with (
                self.subTest(entry=entry),
                patch.object(s, "lookup", return_value=("uncertain", {})) as lookup,
            ):
                s.verify(entry, opts(), [])
                self.assertEqual(lookup.call_args.args[0], ref)

    def test_null_metadata(self):
        entry = dict.fromkeys(["doi", "arxiv", "eprint", "url", "title"])
        with patch.object(
            s, "run_sources", return_value=[obs("crossref", is_retracted=False)]
        ) as search:
            self.assertEqual(s.verify(entry, opts(), [])["status"], "unchecked")
            search.assert_not_called()
            entry["title"] = obs().title
            self.assertEqual(s.verify(entry, opts(), [])["status"], "verified")
            self.assertEqual(search.call_args.args[1], obs().title)

    def test_openalex_null_author(self):
        paper = {
            "id": "https://openalex.org/W1",
            "title": "Example",
            "authorships": [{"author": None}, {"author": {"display_name": "Li"}}],
        }
        with patch.object(s, "api", return_value={"results": [paper]}):
            (row,) = s.Adapter(s.registry["openalex"]).fetch("test", opts())
        self.assertEqual(row.authors, ("Li",))
        missing = s.record("Example", paper["id"], authors=[{"author": None}])
        self.assertEqual(s.compare({"author": "Li"}, missing), ["unknown author"])

    def test_code_alias_slash(self):
        from dataclasses import replace

        a = obs(code="https://github.com/Org/Repo/")
        b = replace(
            obs("dblp", code="https://github.com/org/repo"), title="Independent title"
        )
        self.assertEqual(len(s.fuse([a, b])), 1)

    def test_conservative_redaction(self):
        for value in ("token: foo", "Token = 512", "Authorization: Custom"):
            self.assertTrue(s.sanitize(value).endswith("[redacted]"))

    def test_u1_adapters(self):
        paper = {"title": "test", "id": "2402.14207", "url": "https://example.org/a"}
        fixtures = {
            "openalex": {
                "results": [
                    {
                        **paper,
                        "id": paper["url"],
                        "abstract_inverted_index": {"beta": [1], "alpha": [0]},
                    }
                ]
            },
            "crossref": {
                "message": {
                    "items": [
                        {"title": ["test"], "URL": paper["url"], "DOI": "10.1234/X"}
                    ]
                }
            },
            "semantic-scholar": {"data": [paper]},
            "hf-papers": [{"paper": paper}],
            "openreview": {
                "notes": [{"id": "note", "content": {"title": {"value": "test"}}}]
            },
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
                    {
                        "record": {"text": "test"},
                        "author": {"handle": "example.org"},
                        "uri": "at://p/x",
                    }
                ]
            },
            "lobsters": [paper],
            "sec-edgar": {
                "hits": {
                    "hits": [
                        {
                            "_id": "123-456:r.htm",
                            "_source": {
                                "form": "8-K",
                                "display_names": ["test"],
                                "ciks": ["001"],
                            },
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
                    s,
                    "fetch",
                    return_value=data if isinstance(data, str) else json.dumps(data),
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
                    self.assertIn(
                        "test@example.org", fetch.call_args.args[2]["User-Agent"]
                    )
        with patch.object(
            s, "cli", return_value=[{"fullName": "a/b", "url": paper["url"]}]
        ):
            self.assertEqual(next(s.code("github", "test", opts()))["title"], "a/b")

    def test_u2_http(self):
        url = "https://example.org"
        for err, state in [
            (HTTPError(url, 404, "", {}, None), "not-found"),
            (TimeoutError(), "unavailable"),
            (URLError("private"), "unavailable"),
        ]:
            self.open.side_effect = err
            self.assertEqual(
                s.attempt(str(type(err)), lambda url=url: s.fetch(url))[0], state
            )
        self.open.side_effect = None
        r = self.open.return_value.__enter__.return_value
        r.status = 202
        self.assertEqual(
            s.attempt("challenge", lambda url=url: s.fetch(url)),
            ("unavailable", "bot_challenge"),
        )
        r.status = 200
        r.read.return_value = b" <html>"
        self.assertEqual(s.attempt("json", lambda: s.api(url))[0], "unavailable")
        r.read.return_value = s.gzip.compress(b"[]")
        self.assertEqual(s.api(url), [])

    def test_u3_limits(self):
        for code, headers, delay in [(503, {}, 3), (429, {"Retry-After": "20"}, 20)]:
            url = "https://example.org/"
            self.open.reset_mock()
            self.open.side_effect = HTTPError(url, code, "", headers, None)
            self.assertEqual(
                s.attempt(str(code), lambda url=url: s.fetch(url)),
                ("unavailable", "rate_limited"),
            )
            s.time.sleep.assert_any_call(delay)
            self.assertEqual(self.open.call_count, 2)
            self.assertEqual(
                s.attempt(str(code), lambda url=url: s.fetch(url))[0], "skipped"
            )
            s.cooling[str(code)] = 0
            self.assertEqual(s.attempt(str(code), lambda: 1), ("ok", 1))
        self.assertEqual(
            s.attempt("other", lambda url=url: s.fetch(url))[1], "http_429_circuit_open"
        )
        self.assertEqual(self.open.call_count, 2)

    def test_u3_cli(self):
        with patch.object(s.shutil, "which", return_value="unicli"):
            for code, state in [
                ("SITE_NOT_FOUND", "not-found"),
                ("ERR", "unavailable"),
            ]:
                self.run_cli.return_value = Mock(
                    stdout=json.dumps({"ok": False, "error": {"code": code}}),
                    returncode=1,
                )
                self.assertEqual(
                    s.attempt(code, lambda: s.cli("unicli", "x"))[0], state
                )
            self.assertEqual(self.run_cli.call_count, 2)

    def test_u4_bridge(self):
        from dataclasses import replace

        a = obs(arxiv="2402.14207v1", metrics={"citations": 3})
        b = replace(
            obs("crossref", 3, doi="10.1234/X", metrics={"citations": 7}), title="Other"
        )
        c = replace(
            obs("openalex", 2, doi="10.1234/x", arxiv="2402.14207", snippet="new"),
            title="Bridge",
        )
        (r,) = s.fuse([replace(a, raw_rank=5), b, c, a])
        self.assertEqual(r["snippet"], "new")
        self.assertEqual(r["metrics"]["citations"], 7)
        self.assertAlmostEqual(r["score"], 1 / 61 + 1 / 62 + 1 / 63)

    def test_u5_consensus(self):
        entry = {"title": "Long title about retrieval systems", "author": "Lin"}

        def wave(names, q, o, h):
            h.extend(
                {"source": n, "state": "ok"} for n in names if n in s.GENERAL[:count]
            )
            return rows

        with patch.object(s, "run_sources", side_effect=wave):
            for count, rows, expected in [
                (2, [], "unchecked"),
                (3, [], "unresolved"),
                (3, [obs()], "mismatch"),
            ]:
                self.assertEqual(s.verify(entry, opts(), [])["status"], expected)
            with patch.object(s, "lookup", return_value=("uncertain", {})):
                self.assertEqual(
                    s.verify({**entry, "doi": "10.1234/x"}, opts(), [])["status"],
                    "unchecked",
                )
            with patch.object(s, "lookup", return_value=("not-found", {})):
                self.assertEqual(
                    s.verify({**entry, "doi": "10.1234/x"}, opts(), [])["status"],
                    "unresolved",
                )
            with patch.object(
                s, "public_page", return_value=s.Page("<title>Else</title>")
            ):
                self.assertEqual(
                    s.verify(
                        {"type": "misc", "url": "https://example.org"}, opts(), []
                    )["status"],
                    "web",
                )
        for states, result in [
            ([s.NotFound, s.Unavailable("timeout")], "uncertain"),
            ([s.NotFound, s.NotFound], "not-found"),
        ]:
            with patch.object(s.Adapter, "fetch", side_effect=states):
                s.cooling.clear()
                self.assertEqual(
                    s.lookup("10.1234/x", opts(sources=["crossref", "openalex"]), [])[
                        0
                    ],
                    result,
                )
        self.assertEqual(s.similarity(entry["title"], entry["title"] + ": ideas"), 1)
        for y, d in [(2027, ["venue", "year"]), (2021, ["venue", "year"])]:
            self.assertEqual(
                s.compare(
                    {"year": y, "journal": "journal"}, s.asdict(obs(arxiv="2402.14207"))
                ),
                d,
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
        with patch.object(s, "read_reference", lambda p, root=None: docs[p.name]):
            entries = s.entries(opts(query="main.tex", bib=None))
            self.assertEqual(entries[0]["year"], "2020")
            self.assertTrue(entries[1]["missing"])
        with patch.object(s, "entries", return_value=[{"missing": True, "key": "a"}]):
            self.assertEqual(self.command("cite-check", "main.tex")[0], 4)

    def test_u6_cascade(self):
        with (
            patch.object(
                s, "fetch", return_value="<article>" + "a" * 500 + "</article>"
            ),
            patch.object(s, "cli", return_value="b" * 2001),
        ):
            d = s.fulltext(opts(query="arxiv:2402.14207"), [])
            self.assertEqual(
                (len(d["text"]), d["truncated"], len(d["tried"])), (100, True, 2)
            )
        with (
            patch.object(
                s, "fetch", return_value="<article>" + "a" * 2000 + "</article>"
            ),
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
                "search",
                "test",
                "--sources",
                "github,unicli-juejin",
                "--local-pulse",
                "absent",
            )
            self.assertEqual((rc, len(d["sources"])), (0, 2))
            self.assertEqual(d["sources"][1]["state"], "skipped")
        self.assertEqual(self.command("search", "q", "--profile", "cn")[0], 3)
        self.run_cli.assert_not_called()
        with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as raised:
            s.main(["search", "q", "--limit", "0"])
        self.assertEqual(raised.exception.code, 2)

    def test_u7_local(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory(dir=s.TMP)))
        folder = root / "pulse"
        folder.mkdir()
        p = folder / "latest.json"
        p.write_text('[{"title":"Test","url":"https://example.org"}]')
        with closing(sqlite3.connect(root / "catalog.sqlite")) as db:
            db.execute("create table works(title,url)")
            db.execute("insert into works values('test2','https://example.org/b')")
            db.commit()
        rc, d = self.command(
            "search", "test", "--sources", "local-pulse", "--local-pulse", str(root)
        )
        self.assertEqual((rc, d["answered_sources"]), (0, ["local-pulse"]))
        before = {f: f.stat().st_mtime_ns for f in root.rglob("*")}
        rc, d = self.command(
            "search", "test", "--profile", "cn", "--local-pulse", str(root)
        )
        self.assertEqual(
            (rc, len(d["items"]), d["items"][0]["source"]), (0, 2, "local-pulse")
        )
        self.assertEqual(before, {f: f.stat().st_mtime_ns for f in root.rglob("*")})

    def test_u8_safety(self):
        data = {
            "a": [
                dict.fromkeys(
                    ["cookie", "authorization", "token", "xsec_token", "password"],
                    "hidden",
                ),
                "https://"
                + "user"
                + ":"
                + "hidden"
                + "@a.org/p?id=2&token=hidden#hidden",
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
        self.assertEqual(s.checked_path(opts().cache_dir).parent, s.TMP)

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
            self.assertEqual(
                s.fulltext(opts(query="arxiv:2402.14207"), [])["status"], "unavailable"
            )
        with patch.object(s, "api", side_effect=s.NotFound):
            rc, d = self.command("search", "query", "--sources", "openalex")
            self.assertEqual((rc, d["sources"][0]["state"]), (3, "unavailable"))

    def test_profiles_and_formats(self):
        with patch.object(s, "api", return_value={"id": "org/model"}) as api:
            rc, d = self.command("get", "hf:datasets:org/model")
            self.assertEqual((rc, d["item"]["id"]), (0, "hf:datasets:org/model"))
            self.assertIn("/datasets/", api.call_args.args[0])
        with (
            patch.object(s, "api", return_value={"hits": []}),
            redirect_stdout(io.StringIO()) as stream,
        ):
            self.assertEqual(
                s.main(["search", "term", "--sources", "hn", "--format", "md"]), 0
            )
            self.assertIn("| hn | ok | 0 |", stream.getvalue())
        with patch.object(
            s,
            "public_cli",
            return_value=[{"title": "test", "url": "https://example.org"}],
        ):
            rc, d = self.command("search", "test", "--sources", "unicli-v2ex")
            self.assertEqual((rc, d["items"][0]["platform_group"]), (0, "cn"))
        with patch.object(
            s,
            "api",
            return_value={
                "content": s.base64.b64encode(b"x" * 3000),
                "body": "a" * 2100,
            },
        ):
            rc, d = self.command("fulltext", "github:org/repo")
            self.assertEqual(
                (rc, d["extractor"]), (0, ["github-readme", "github-release"])
            )
        with (
            patch.object(s, "lookup", return_value=("ok", {"ids": {"pmcid": "PMC42"}})),
            patch.object(s, "fetch", return_value="<body>" + "a" * 2200 + "</body>"),
        ):
            self.assertEqual(
                s.fulltext(opts(query="10.1234/abc"), [])["extractor"], ["pmc-xml"]
            )

    def test_r2_prose(self):
        for query in (
            "Token: Scaling Vision Transformers",
            "Session: Distributed Consensus Protocols",
            "Secret: Confidential Computing Survey",
            "Password: Usability Study",
            "token: budget allocation",
        ):
            with (
                self.subTest(query=query),
                patch.object(
                    s,
                    "api",
                    return_value={
                        "hits": [{"title": query, "story_text": query, "objectID": "1"}]
                    },
                ),
            ):
                self.assertEqual(s.sanitize(query), query)
                rc, d = self.command("search", query, "--sources", "hn")
                self.assertEqual(
                    (rc, d["items"][0]["title"], d["items"][0]["snippet"]),
                    (0, query, query),
                )

    def test_r2_secrets(self):
        for value in (
            "token=hidden",
            "session:hiddeN",
            "Authorization: Bearer hidden",
            "Cookie: id=hidden; other=hidden",
            '{"access_token":"hidden with spaces"}',
            "ghp_" + "hidden" * 6,
            "sk-" + "hidden" * 6,
            "password = 'hidden with spaces'",
        ):
            with self.subTest(value=value):
                cleaned = s.sanitize(value + " remaining prose")
                self.assertNotIn("hidden", cleaned.lower())
                self.assertIn("remaining prose", cleaned)

    def test_r2_batches(self):
        post = {
            "author": {"handle": "example.org"},
            "uri": "at://a/b",
            "record": {"text": "valid"},
        }
        for n, data, count in (
            ("semantic-scholar", {"total": 0, "offset": 0}, 0),
            (
                "openalex",
                {
                    "results": [
                        {
                            "title": "valid",
                            "id": "https://example.org/p",
                            "ids": {"pmcid": None},
                        }
                    ]
                },
                1,
            ),
            (
                "crossref",
                {
                    "message": {
                        "items": [
                            {},
                            {"title": []},
                            {"title": ["valid"], "URL": "https://example.org"},
                        ]
                    }
                },
                1,
            ),
            ("bluesky", {"posts": [{**post, "record": {"text": ""}}, None, post]}, 1),
        ):
            with self.subTest(provider=n), patch.object(s, "api", return_value=data):
                rc, d = self.command("search", "abc", "--sources", n)
                self.assertEqual((rc, len(d["items"])), (0, count))
            with (
                self.subTest(error=n),
                patch.object(s, "api", return_value={"error": "failed"}),
            ):
                rc, d = self.command("search", "abc", "--sources", n)
                self.assertEqual(
                    (rc, d["sources"][0]["error_class"]), (3, "parse_error")
                )

    def test_r2_legacy(self):
        for aid in ("cs/0112017v1", "math.AG/0301001", "hep-th/9901001"):
            feed = f"<feed><entry><id>http://arxiv.org/abs/{aid}</id><title>Example</title></entry></feed>"
            with self.subTest(aid=aid), patch.object(s, "fetch", return_value=feed):
                rc, d = self.command("get", "arxiv:" + aid, "--sources", "arxiv")
                self.assertEqual(
                    (rc, d["item"]["ids"]["arxiv"]), (0, aid.removesuffix("v1"))
                )
        with patch.object(
            s,
            "fetch",
            return_value="<feed><entry><id>https://arxiv.org/api/errors</id></entry></feed>",
        ):
            self.assertEqual(self.command("search", "abc", "--sources", "arxiv")[0], 3)
        with patch.object(
            s, "fetch", return_value="<article>" + "a" * 2100 + "</article>"
        ):
            self.assertEqual(self.command("fulltext", "arxiv:cs/0112017v1")[0], 0)

    def test_r2_references(self):
        for entry, expected in (
            ({"doi": "https://doi.org/10.1234/abc"}, "doi:10.1234/abc"),
            ({"doi": "DOI:10.1234/abc"}, "doi:10.1234/abc"),
            ({"arxiv": "ArXiv:2402.14207"}, "arxiv:2402.14207"),
            ({"url": "http://dx.doi.org/10.1234/x"}, "doi:10.1234/x"),
            ({"url": "http://arxiv.org/abs/cs/0112017"}, "arxiv:cs/0112017"),
            ({"url": "https://arxiv.org/abs/2402.14207/"}, "arxiv:2402.14207"),
            ({"arxiv": "https://arxiv.org/abs/cs/0112017/"}, "arxiv:cs/0112017"),
            ({"eprint": "cs/0112017v1"}, "arxiv:cs/0112017v1"),
        ):
            with (
                self.subTest(entry=entry),
                patch.object(s, "lookup", return_value=("uncertain", {})) as lookup,
            ):
                s.verify(entry, opts(), [])
                self.assertEqual(lookup.call_args.args[0], expected)
        with patch.object(s, "public_page", return_value=s.Page("<title>Page</title>")):
            self.assertEqual(
                s.verify(
                    {
                        "type": "online",
                        "url": "https://github.com/a/b/blob/main/docs/file.md",
                    },
                    opts(),
                    [],
                )["status"],
                "web",
            )

    def test_r2_authors(self):
        for author in [
            "John Chen AND A Doe AND B Wong AND C Zhang",
            "John Chen\nand\nJoe Doe",
            ["John Chen", "Joe Doe"],
        ]:
            with self.subTest(author=author):
                self.assertEqual(s.compare({"author": author}, s.asdict(obs())), [])
        with (
            patch.object(
                s,
                "entries",
                return_value=[
                    None,
                    {"author": {}, "doi": "10.1234/x"},
                    {"author": ["John Chen"], "doi": "10.1234/x"},
                ],
            ),
            patch.object(s, "lookup", return_value=("ok", s.asdict(obs()))),
        ):
            results = s.cite(opts(), [])["items"]
            self.assertEqual(
                [r["status"] for r in results], ["unchecked", "unchecked", "verified"]
            )

    def test_r2_local(self):
        with patch.object(s, "api", return_value={"results": []}):
            os.environ["RESEARCH_LOCAL_PULSE_DIR"] = str(s.TMP)
            with patch.object(s.Adapter, "fetch", return_value=[]):
                self.assertEqual(
                    self.command("search", "abc", "--sources", "openalex")[1][
                        "answered_sources"
                    ],
                    ["openalex"],
                )
        for folder in ("", "missing"):
            os.environ["RESEARCH_LOCAL_PULSE_DIR"] = folder
            rc, d = self.command("search", "abc", "--sources", "local-pulse")
            self.assertEqual((rc, d["summary"]["skipped"]), (3, 1))
            self.assertNotIn(
                "local-pulse",
                [
                    x["source"]
                    for x in self.command("search", "abc", "--profile", "cn")[1][
                        "sources"
                    ]
                ],
            )

    def test_r2_fulltext(self):
        with patch.object(
            s,
            "api",
            return_value={
                "content": s.base64.b64encode(b"short README"),
                "body": "fix",
            },
        ):
            self.assertEqual(
                self.command("fulltext", "github:org/repo")[1]["status"], "ok"
            )
        with patch.object(
            s,
            "fetch",
            return_value="<article>CAPTCHA recognition " + "a" * 2100 + "</article>",
        ):
            self.assertEqual(
                self.command("fulltext", "arxiv:2402.14207")[1]["status"], "ok"
            )

    def test_r2_exit(self):
        with patch.object(
            s,
            "api",
            return_value={
                "resultList": {
                    "result": [
                        {
                            "source": "MED",
                            "id": "1",
                            "title": "Example",
                            "doi": "10.1234/x",
                        }
                    ]
                }
            },
        ):
            self.assertEqual(self.command("fulltext", "10.1234/x")[0], 3)

    def test_r2_tex(self):
        docs = {
            "main.tex": r"\input{sections/ch1.2}\bibliography{refs}",
            "sections/ch1.2.tex": r"\input{main}\cite{a, }",
            "refs.bib": "@comment{note, title={skip}}\n@article{a, title={Keep}}",
        }
        with patch.object(
            s,
            "read_reference",
            lambda p, root=None: docs[str(p.relative_to(Path.cwd()))],
        ):
            self.assertEqual(len(s.bibliography(Path.cwd() / "refs.bib")), 1)
            self.assertEqual(
                [r["key"] for r in s.entries(opts(query="main.tex", bib=None))], ["a"]
            )
        with (
            patch.object(s, "read_reference", return_value=r"\input{../escape}"),
            self.assertRaises(ValueError),
        ):
            s.entries(opts(query="main.tex", bib=None))

    def test_r2_consensus(self):
        from dataclasses import replace

        def wave(names, q, o, h):
            h.extend({"source": n, "state": "ok"} for n in names)
            return [obs()] if "crossref" in names else [replace(obs(), authors=())]

        with patch.object(s, "run_sources", side_effect=wave):
            self.assertEqual(
                s.verify({"title": obs().title, "author": "Doe"}, opts(), [])["status"],
                "mismatch",
            )

    def test_r2_network(self):
        with self.assertRaises(s.Skip):
            s.public_cli("v2ex", "--option", 2)
        self.run_cli.assert_not_called()
        with self.assertRaises(s.Skip):
            s.fetch("file:///invalid")
        self.open.assert_not_called()
        self.assertEqual(
            s.clean_url("https://example.org/p/"), "https://example.org/p/"
        )

    def test_r2_output(self):
        with (
            patch.object(Path, "exists", return_value=True),
            patch.object(s, "fulltext", return_value={"status": "unavailable"}) as fn,
            redirect_stdout(io.StringIO()),
            redirect_stderr(io.StringIO()),
        ):
            with self.assertRaises(SystemExit):
                s.main(["fulltext", "github:a/b", "--out", str(s.TMP / "exists")])
            fn.assert_not_called()

    def test_r2_header_values(self):
        for sample in (
            "Authorization: hidden remaining prose",
            "password: hidden123!",
            "token: hidden",
            "Cookie: sid=hidden; auth=hidden",
            "access_token: hidden",
            "token = hidden",
            "Bearer hidden",
            "api_key=hidden",
        ):
            with self.subTest(sample=sample):
                self.assertNotIn("hidden", s.sanitize(sample))
        for query in (
            "Cookie: Web Privacy Survey",
            "Token: Scaling Vision Transformers",
        ):
            with self.subTest(query=query):
                self.assertEqual(s.sanitize(query), query)

        # Treat ambiguous authorization headers conservatively, retaining trailing text.
        self.assertEqual(
            s.sanitize("Authorization: Security Protocols and Design"),
            "Authorization: [redacted] Protocols and Design",
        )

    def test_r2_addresses(self):
        records = [(0, 0, 0, 0, (ip, 443)) for ip in ("8.8.8.8", "1.1.1.1")]
        with (
            patch.object(s.socket, "getaddrinfo", return_value=records),
            patch("http.client.HTTPConnection") as c,
            patch("ssl.create_default_context"),
        ):
            c.return_value.connect.side_effect = [OSError(), None]
            response = c.return_value.getresponse.return_value.__enter__.return_value
            response.status = 200
            response.getheader.return_value = "Text/HTML"
            response.read.return_value = b"<title>Page</title>"
            self.assertEqual(
                s.public_page("https://example.org/doc/").first("title"), "Page"
            )
            self.assertEqual(c.call_args.args[0], "1.1.1.1")
            self.assertEqual(c.return_value.request.call_args.args[1], "/doc/")
        with (
            patch.object(
                s.socket,
                "getaddrinfo",
                return_value=[*records, (0, 0, 0, 0, ("127.0.0.1", 443))],
            ),
            patch("http.client.HTTPConnection") as c,
            self.assertRaises(s.Skip),
        ):
            s.public_page("https://example.org/")
        c.assert_not_called()

    def test_r2_tmp_and_circuit(self):
        temp = Path(self.enterContext(tempfile.TemporaryDirectory(dir=s.TMP))) / "tmp"
        with (
            patch.object(s, "TMP", temp),
            patch.object(s.shutil, "which", return_value="unicli"),
        ):
            self.run_cli.return_value = Mock(stdout=b"[]", returncode=0)
            self.assertEqual(s.cli("unicli", "v2ex"), [])
            self.assertTrue(temp.is_dir())
        s.strikes["example.org"] = 1
        self.open.side_effect = HTTPError(
            "https://example.org", 429, "", {"Retry-After": "9"}, None
        )
        with self.assertRaises(s.Unavailable):
            s.fetch("https://example.org")
        self.assertEqual(self.open.call_count, 1)
        self.assertNotIn(9, [c.args[0] for c in s.time.sleep.call_args_list])

    def test_r2_malformed_envelopes(self):
        for n, data in (
            ("semantic-scholar", {"total": 5}),
            ("semantic-scholar", {"total": 0, "error": "blocked"}),
            ("crossref", {"message": {"items": [{}]}}),
            ("openalex", {"results": None}),
            ("bluesky", {"posts": {}}),
        ):
            with self.subTest(n=n), patch.object(s, "api", return_value=data):
                rc, report = self.command("search", "query", "--sources", n)
                self.assertEqual(
                    (rc, report["sources"][0]["error_class"]), (3, "parse_error")
                )

    def test_r2_real_lookup_path(self):
        with patch.object(
            s, "fetch", return_value='<meta name="citation_title" content="Legacy">'
        ) as fetch:
            result = s.verify({"eprint": "cs/0112017v1", "title": "Legacy"}, opts(), [])
            self.assertEqual(result["status"], "verified")
            self.assertEqual(
                fetch.call_args.args[0], "https://arxiv.org/abs/cs/0112017v1"
            )
        with patch.object(
            s,
            "api",
            return_value={
                "message": {
                    "title": ["A paper"],
                    "URL": "https://doi.org/10.1234/x",
                    "DOI": "10.1234/x",
                }
            },
        ):
            result = s.verify(
                {"doi": "https://doi.org/10.1234/x", "title": "A paper"}, opts(), []
            )
            self.assertEqual(result["status"], "verified")

    def invalid(self, *args):
        with (
            redirect_stdout(io.StringIO()) as out,
            redirect_stderr(io.StringIO()) as err,
            self.assertRaises(SystemExit) as raised,
        ):
            s.main(list(args))
        self.assertEqual(raised.exception.code, 2)
        self.assertEqual(err.getvalue(), "")
        data = json.loads(out.getvalue())
        self.assertEqual(
            (
                data["schema"],
                data["schema_version"],
                data["tool"],
                data["exit_code"],
                data["ok"],
            ),
            ("research.scout/1", 1, "scout", 2, False),
        )
        self.assertEqual((data["sources"], data["answered_sources"]), ([], []))
        self.assertIn("summary", data)
        self.assertIn("retrieved_at", data)
        return data

    def test_online_target_only(self):
        entry = {
            "title": obs().title,
            "url": "https://example.org/private",
            "type": "online",
        }
        with (
            patch.object(s, "run_sources", return_value=[obs()]) as search,
            patch.object(
                s, "public_page", return_value=s.Page("<title>Other</title>")
            ) as page,
        ):
            result = s.verify(entry, opts(), [])
            page.assert_called_once_with(entry["url"])
            self.assertEqual(
                (
                    result["status"],
                    result["input_url"],
                    result["reachable"],
                    result["title_match"],
                ),
                ("web", entry["url"], True, False),
            )
            page.side_effect = s.Skip("unsafe URL")
            self.assertEqual(s.verify(entry, opts(), [])["status"], "unchecked")
            search.assert_not_called()

    def test_multi_id_conflict(self):
        entry = {"doi": "10.1234/x", "arxiv": "2402.14207"}
        a = s.asdict(obs("crossref", doi=entry["doi"], arxiv="2402.14208"))
        b = s.asdict(obs(arxiv=entry["arxiv"]))
        with patch.object(s, "lookup", side_effect=[("ok", a), ("ok", b)]) as lookup:
            result = s.verify(entry, opts(), [])
            self.assertEqual(lookup.call_count, 2)
            self.assertEqual(result["status"], "mismatch")
            self.assertIn("arxiv", result["diff_details"])

    def test_multi_id_partial_and_disjoint(self):
        entry = {"doi": "10.1234/x", "arxiv": "2402.14207"}
        a = s.asdict(obs("crossref", doi=entry["doi"]))
        b = dict(s.asdict(obs(arxiv=entry["arxiv"])), title="Other paper")
        with patch.object(
            s,
            "lookup",
            side_effect=[("ok", a), ("uncertain", {}), ("ok", a), ("ok", b)],
        ):
            result = s.verify(entry, opts(), [])
            self.assertEqual(
                (result["status"], result["unchecked_ids"]),
                ("unchecked", ["arxiv:2402.14207"]),
            )
            self.assertEqual(s.verify(entry, opts(), [])["status"], "mismatch")

    def test_conflicting_strong_ids(self):
        for k in s.LOOKUP:
            with self.subTest(kind=k):
                a, b = obs(**{k: "1"}), obs("crossref", **{k: "2"})
                groups = s.fuse([a, b, obs("dblp")])
                self.assertEqual({g["ids"][k] for g in groups}, {"1", "2"})
                self.assertTrue(all(len(g["sources"]) < 3 for g in groups))

    def test_vor_authority(self):
        from dataclasses import replace

        a = obs(arxiv="2402.14207v1", venue="arXiv")
        b = replace(
            obs("crossref", arxiv="2402.14207", doi="10.1234/X", venue="NeurIPS"),
            published_at="2025",
        )
        for rows in ([a, b], [b, a]):
            (r,) = s.fuse(rows)
            self.assertEqual(
                (r["venue"], r["published_at"], r["ids"]["doi"]),
                ("NeurIPS", "2025", "10.1234/x"),
            )

    def test_false_formal_venue(self):
        for venue in ("arXiv", "ICLR", ""):
            r = s.asdict(obs(arxiv="2402.14207", venue=venue))
            self.assertIn("venue", s.compare({"booktitle": "ICML"}, r))
            self.assertIn("year", s.compare({"year": 2030, "journal": "Nature"}, r))

    def test_nonfinite_year(self):
        for year in [float("inf"), float("nan"), "-inf"]:
            self.assertIn("year", s.compare({"year": year}, s.asdict(obs())))

    def test_retractions(self):
        paper = {"title": "Work", "id": "https://example.org/1"}
        for name, data in [
            ("openalex", {"results": [dict(paper, is_retracted=True)]}),
            (
                "europepmc",
                {
                    "resultList": {
                        "result": [dict(paper, source="MED", isRetracted="Y")]
                    }
                },
            ),
            (
                "crossref",
                {
                    "message": {
                        "items": [
                            {
                                "title": ["Work"],
                                "URL": paper["id"],
                                "updated-by": [{"type": "retraction"}],
                            }
                        ]
                    }
                },
            ),
        ]:
            with self.subTest(name=name), patch.object(s, "api", return_value=data):
                row = next(s.academic(name, "test", opts()))
                self.assertTrue(row["is_retracted"])
                self.assertEqual(row["pub_status"], "retracted")
                self.assertIn("pub_status", s.compare({}, row))

    def test_crossref_relation_correction(self):
        paper = {
            "title": ["Work"],
            "URL": "https://example.org",
            "relation": {"is-preprint-of": [{"id": "10.1234/x"}]},
        }
        with patch.object(s, "api", return_value={"message": {"items": [paper]}}):
            row = next(s.academic("crossref", "test", opts()))
            self.assertEqual(
                (row["vor_doi"], row["pub_status"]), ("10.1234/x", "preprint")
            )
            paper["updated-by"] = [{"type": "correction"}]
            self.assertEqual(
                next(s.academic("crossref", "test", opts()))["pub_status"], "corrected"
            )

    def test_review_status(self):
        for status in ("Rejected", "Withdrawn", "Submitted"):
            r = {
                "id": "x",
                "content": {"title": "Work", "venueid": {"value": "ICLR/" + status}},
            }
            with patch.object(s, "api", return_value={"notes": [r]}):
                self.assertEqual(
                    next(s.academic("openreview", "x", opts()))["pub_status"],
                    status.lower(),
                )

    def test_single_source_not_found(self):
        with patch.object(s.Adapter, "fetch", side_effect=s.NotFound):
            for kind, value in (
                ("github", "org/repo"),
                ("openreview", "bad"),
                ("hf", "org/model"),
                ("cik", "123"),
            ):
                with (
                    self.subTest(kind=kind),
                    patch.object(s, "entries", return_value=[{kind: value}]),
                ):
                    self.assertEqual(
                        s.lookup(kind + ":" + value, opts(), [])[0], "not-found"
                    )
                    rc, d = self.command("cite-check", "in.json", "--no-cache")
                    self.assertEqual((rc, d["items"][0]["status"]), (4, "unresolved"))
            self.assertEqual(
                s.lookup("10.1234/x", opts(sources=["crossref"]), [])[0], "not-found"
            )
            self.assertEqual(
                s.lookup("arxiv:2402.14207", opts(sources=["arxiv-abs", "arxiv"]), [])[
                    0
                ],
                "uncertain",
            )

    def test_default_bib_link(self):
        root = s.TMP / "project"
        root.mkdir()
        tex = root / "draft.tex"
        tex.write_text(r"\cite{x}")
        outside = s.TMP / "outside.bib"
        outside.write_text("@article{x,title={private}}")
        tex.with_suffix(".bib").symlink_to(outside)
        with (
            patch.object(s, "verify") as verify,
            patch.object(s.os, "fdopen", wraps=os.fdopen) as opened,
        ):
            self.assertEqual(
                self.invalid("cite-check", str(tex), "--format=json")["error"]["code"],
                "UNSAFE_PATH",
            )
            self.assertEqual(opened.call_count, 1)
            verify.assert_not_called()
            self.open.assert_not_called()

    def test_parent_link(self):
        (s.TMP / "alias").symlink_to(s.TMP, target_is_directory=True)
        tex = s.TMP / "file.tex"
        tex.write_text(r"\input{alias/file}")
        self.assertEqual(
            self.invalid("cite-check", str(tex), "--format=json")["error"]["code"],
            "UNSAFE_PATH",
        )

    def test_duplicate_keys(self):
        tex = s.TMP / "draft.tex"
        tex.write_text(r"\cite{x}\bibliography{a,b}")
        for name in ("a", "b"):
            (s.TMP / (name + ".bib")).write_text("@article{x,title={" + name + "}}")
        with patch.object(s, "verify") as verify:
            rc, d = self.command("cite-check", str(tex), "--no-cache")
            item = d["items"][0]
            self.assertEqual(
                (rc, item["status"], item["reason"]),
                (3, "unchecked", "duplicate_bib_key"),
            )
            verify.assert_not_called()

    def test_abbreviations_and_redaction(self):
        private = "/" + "Users/example/hidden"
        for flag in ("--lim", "--for", "--profile", "--timeout"):
            data = self.invalid("search", "query", flag, private, "--format", "json")
            self.assertEqual(data["error"]["code"], "CLI_ARGUMENT_ERROR")
            self.assertNotIn("hidden", json.dumps(data))
        with redirect_stderr(io.StringIO()) as err, self.assertRaises(SystemExit):
            s.main(["search", "test", "--limit", "token=hidden"])
        self.assertNotIn("hidden", err.getvalue())

    def test_error_codes(self):
        for args, code in [
            (["get", "bogus"], "INVALID_REF"),
            (["search", "token=hidden"], "UNSAFE_QUERY"),
            (["cite-check", str(s.TMP / "missing.json")], "INPUT_NOT_FOUND"),
            (["cite-check", "a.md", "--bib", "hidden"], "INCOMPATIBLE_OPTION"),
            (
                ["fulltext", "github:a/b", "--out", "/" + "Users/example/hidden"],
                "UNSAFE_PATH",
            ),
        ]:
            d = self.invalid(*args, "--format=json")
            self.assertEqual(d["error"]["code"], code)
            self.assertNotIn("hidden", json.dumps(d))
        self.assertIn(
            "between 1 and 100",
            self.invalid("search", "q", "--limit", "0", "--format=json")["error"][
                "message"
            ],
        )

    def test_custom_profile(self):
        with patch.object(s.Adapter, "fetch", return_value=[]):
            rc, d = self.command("search", "test", "--sources", "hn")
            self.assertEqual(
                (d["profile"], d["exit_code"], d["ok"], len(d["sources"][0])),
                (None, rc, True, 7),
            )

    def test_no_cache(self):
        with (
            patch.object(s, "entries", return_value=[{}]),
            patch.object(s, "checked_path") as check,
            patch.object(s, "cache_key") as key,
            patch.object(Path, "mkdir") as mkdir,
        ):
            self.command(
                "cite-check", "x.json", "--no-cache", "--cache-dir", "/outside"
            )
            for mock in (check, key, mkdir):
                mock.assert_not_called()

    def test_cache_integrity(self):
        entry = {"url": "https://example.org", "title": "Example"}
        with (
            patch.object(s, "entries", return_value=[entry]),
            patch.object(
                s, "public_page", return_value=s.Page("<title>Example</title>")
            ) as page,
        ):
            first = self.command("cite-check", "a.json")[1]["items"][0]
            second = self.command("cite-check", "a.json")[1]["items"][0]
            self.assertTrue(second["cached"])
            self.assertEqual(first["verified_at"], second["verified_at"])
            self.assertEqual(second["checked_sources"], ["web"])
            self.assertEqual(page.call_count, 1)
            path = opts().cache_dir / (s.cache_key(entry) + ".json")
            valid = json.loads(path.read_text())
            page.side_effect = s.Skip("blocked")
            for raw in [
                "{",
                json.dumps(dict(valid, status="bogus")),
                json.dumps(dict(valid, status="unchecked")),
                json.dumps(dict(valid, differences=[{"bad": "type"}])),
                json.dumps(dict(valid, schema="unknown")),
            ]:
                path.write_text(raw)
                rc, d = self.command("cite-check", "a.json")
                self.assertEqual((rc, d["items"][0]["cached"]), (3, False))

                self.assertNotIn("cache", d["answered_sources"])

    def test_temp_root(self):
        os.environ["TMPDIR"] = str(s.TMP)
        self.assertEqual(s.temp_root(), s.TMP)
        link = s.TMP / "link"
        link.symlink_to(s.TMP)
        os.environ["TMPDIR"] = str(link)
        self.assertEqual(s.temp_root(), Path.home() / "tmp")
        with self.assertRaises(ValueError):
            s.checked_path(link / "file")

    def test_markdown_masks(self):
        fake = "[skip](https://example.org/skip)"
        tick = chr(96)
        raw = "\n".join(
            [
                tick * 3 + "md",
                fake,
                tick * 3,
                "~~~",
                fake,
                "~~~",
                tick + fake + tick,
                "<!--",
                fake,
                "-->",
                "[" * 100000,
                "[real](https://example.org/a_(b))",
            ]
        )
        self.assertEqual(
            list(s.markdown_links(raw)),
            [{"title": "real", "url": "https://example.org/a_(b)", "type": "online"}],
        )

    def test_bom_and_invalid_utf8(self):
        path = s.TMP / "data.json"
        path.write_text('[{"title":"Example"}]', encoding="utf-8-sig")
        self.assertEqual(s.bibliography(path), [{"title": "Example"}])
        path.write_bytes(b"\xff")
        self.assertEqual(
            self.invalid("cite-check", str(path), "--format=json")["error"]["code"],
            "INVALID_REF",
        )

    def test_retry_after_budget(self):
        for i, value in enumerate(("120", "Wed, 21 Oct 2099 07:28:00 GMT", "invalid")):
            url = f"https://example{i}.org/"
            self.open.side_effect = HTTPError(
                url, 429, "", {"Retry-After": value}, None
            )
            self.assertEqual(
                s.attempt(str(i), lambda url=url: s.fetch(url), 1),
                ("unavailable", "rate_limited"),
            )
            self.assertEqual(self.open.call_count, i + 1)

    def test_arxiv_shared_clock(self):
        self.open.return_value.__enter__.return_value.read.return_value = b"ok"
        s.fetch("https://arxiv.org/abs/2402.14207")
        first = s.last["arxiv.org"]
        s.fetch("https://export.arxiv.org/api/query")
        self.assertGreaterEqual(s.last["arxiv.org"] - first, 3)

    def test_empty_and_corrupt_pulse(self):
        args = (
            "search",
            "query",
            "--sources",
            "local-pulse",
            "--local-pulse",
            str(s.TMP),
        )
        self.assertEqual(self.command(*args)[1]["sources"][0]["state"], "skipped")
        (s.TMP / "2026-12-27.json").write_text("{")
        (s.TMP / "catalog.sqlite").write_bytes(b"broken")
        self.assertEqual(self.command(*args)[1]["sources"][0]["state"], "unavailable")

    def test_comment_article(self):
        with (
            patch.object(s, "fetch", return_value="<!-- <article> -->" + "x" * 3000),
            patch.object(s, "lookup", return_value=("uncertain", {})),
        ):
            self.assertEqual(
                s.fulltext(opts(query="arxiv:2402.14207"), [])["status"], "unavailable"
            )

    def test_id_lookup_diff_and_provenance(self):
        entry = {
            "ids": {"doi": "10.1234/x"},
            "journal": "Nature",
            "year": 2035,
            "title": "Example",
        }
        row = obs("crossref", doi="10.1234/x", venue="arXiv")
        with (
            patch.object(s, "entries", return_value=[entry]),
            patch.object(s.Adapter, "fetch", return_value=[row]),
        ):
            rc, d = self.command("cite-check", "x.json", "--no-cache")
            item = d["items"][0]
            self.assertEqual(rc, 4)
            self.assertFalse(item["cached"])
            self.assertEqual(item["checked_sources"], ["crossref"])
            self.assertEqual(
                item["diff_details"]["year"], {"input": 2035, "matched": "2024"}
            )
            self.assertEqual(item["diff_details"]["venue"]["matched"], "arXiv")

    def test_http_date_retry(self):
        from email.utils import format_datetime

        url = "https://example.org/"
        date = format_datetime(
            s.datetime.now(s.UTC) + s.timedelta(seconds=8), usegmt=True
        )
        response = self.open.return_value
        response.__enter__.return_value.read.return_value = b"ok"
        self.open.side_effect = [
            HTTPError(url, 503, "", {"Retry-After": date}, None),
            response,
        ]
        self.assertEqual(s.fetch(url), "ok")
        self.assertTrue(
            any(6 < call.args[0] <= 8 for call in s.time.sleep.call_args_list)
        )

    def test_pmid_lookup(self):
        paper = {"source": "MED", "id": "1234", "title": "Paper", "isRetracted": "N"}
        with patch.object(
            s, "api", return_value={"resultList": {"result": [paper]}}
        ) as api:
            self.assertEqual(
                s.verify({"pmid": "1234"}, opts(), [])["status"], "verified"
            )
            self.assertEqual(api.call_args.args[1]["query"], "EXT_ID:1234 AND SRC:MED")

    def test_invalid_cache_path(self):
        with patch.object(s, "entries", return_value=[{}]):
            data = self.invalid(
                "cite-check",
                "a.json",
                "--cache-dir",
                str(s.TMP.parent),
                "--format=json",
            )
            self.assertEqual(data["error"]["code"], "UNSAFE_PATH")

    def test_distinct_sources_summary(self):
        with (
            patch.object(
                s,
                "entries",
                return_value=[
                    {"url": "https://example.org/a"},
                    {"url": "https://example.org/b"},
                ],
            ),
            patch.object(
                s,
                "public_page",
                side_effect=[
                    s.Page("<title>Example</title>"),
                    s.Unavailable("timeout"),
                ],
            ),
        ):
            rc, data = self.command("cite-check", "refs.json", "--no-cache")
            summary = data["summary"]
            self.assertEqual(
                (
                    rc,
                    summary["total_sources"],
                    summary["answered"],
                    summary["unavailable"],
                ),
                (0, 1, 1, 0),
            )
            self.assertEqual([len(source) for source in data["sources"]], [7, 7])

    def test_title_alert_in_either_order(self):
        clean = obs("semantic-scholar", venue="ICML")
        for status in ("retracted", "withdrawn", "rejected"):
            bad = obs("openalex", pub_status=status)
            for rows in ([clean, bad], [bad, clean]):
                with (
                    self.subTest(status=status, first=rows[0].source),
                    patch.object(s, "run_sources", side_effect=[[], rows]),
                ):
                    result = s.verify({"title": clean.title}, opts(), [])
                    self.assertEqual(result["status"], "mismatch")
                    self.assertIn("pub_status", result["differences"])
                    self.assertEqual(
                        result["diff_details"]["pub_status"]["matched"], status
                    )

    def test_title_retraction_across_waves(self):
        for first in (obs(), obs("crossref", is_retracted=False)):
            with patch.object(
                s,
                "run_sources",
                side_effect=[[first], [obs("openalex", is_retracted=True)]],
            ) as search:
                result = s.verify({"title": first.title}, opts(), [])
                self.assertEqual(search.call_count, 2)
                self.assertTrue(result["is_retracted"])
                self.assertEqual(result["status"], "mismatch")

    def test_title_near_preserves_alert(self):
        with patch.object(
            s,
            "run_sources",
            side_effect=[[obs("crossref", is_retracted=True)], [obs("dblp")]],
        ):
            result = s.verify({"title": obs().title, "journal": "Nature"}, opts(), [])
            self.assertEqual(set(result["differences"]), {"venue", "pub_status"})
            self.assertEqual(result["pub_status"], "retracted")

    def test_preprint_without_retraction_source(self):
        with patch.object(
            s, "run_sources", side_effect=[[obs("hf-papers")], []]
        ) as search:
            result = s.verify({"title": obs().title}, opts(), [])
            self.assertEqual(search.call_count, 2)
            self.assertEqual(result["status"], "unchecked")

    def test_academic_authority(self):
        from dataclasses import replace

        preprint = obs(venue="arXiv")
        paper = obs("semantic-scholar", venue="NeurIPS")
        for rows in ([paper, preprint], [preprint, paper]):
            (best,) = s.fuse(rows)
            self.assertEqual(
                (best["source"], best["venue"], best["pub_status"]),
                ("semantic-scholar", "NeurIPS", "published"),
            )
        hn = replace(
            obs("hn"), platform_group="community", url=preprint.url, title="Show HN"
        )
        hub = obs("hf-papers", code="https://github.com/org/repo")
        repo = replace(
            obs("github", github="org/repo"), platform_group="code", title="org/repo"
        )
        for first, second in ((hn, preprint), (repo, hub)):
            (best,) = s.fuse([first, second])
            self.assertEqual(best["source"], second.source)
        rows = [
            obs("openreview", pub_status="withdrawn"),
            hn,
            hub,
            obs("dblp"),
            paper,
            obs("crossref", venue="ICML"),
        ]
        self.assertEqual(list(map(s.authority, rows)), [0, 1, 2, 3, 5, 6])

    def test_preserve_correction(self):
        a = obs("openalex", venue="ICML", pub_status="published")
        b = obs("crossref", venue="ICML", pub_status="corrected")
        for rows in ([a, b], [b, a]):
            self.assertEqual(s.fuse(rows)[0]["pub_status"], "corrected")

    def test_openreview_decision_priority(self):
        for decision, status in (
            ("Poster", "published"),
            ("Accept", "published"),
            ("Oral", "published"),
            ("Rejected Poster", "rejected"),
            ("Withdrawn Oral", "withdrawn"),
        ):
            content = {
                "title": "Paper",
                "venueid": "ICLR/Submission",
                "decision": {"value": decision},
            }
            with patch.object(
                s, "api", return_value={"notes": [{"id": "paper", "content": content}]}
            ):
                self.assertEqual(
                    next(s.academic("openreview", "x", opts()))["pub_status"], status
                )

    def test_private_file_queries(self):
        with patch.object(s, "run_sources") as search:
            for user, prefix in (
                ("alice", "file://"),
                ("张三", "file://"),
                ("张三", ""),
            ):
                value = prefix + "/" + "Users/" + user + "/secret"
                self.assertNotIn(user, s.sanitize(value))
                data = self.invalid("search", value, "--sources", "hn", "--format=json")
                self.assertEqual(data["error"]["code"], "UNSAFE_QUERY")
            search.assert_not_called()

    def test_auth_requires_named_target(self):
        with patch.object(s, "run_sources", return_value=[]) as search:
            for flags in (
                ["--profile", "all"],
                ["--profile", "community"],
                ["--profile", "cn"],
                ["--sources", "hn"],
            ):
                data = self.invalid(
                    "search", "topic", "--include-auth-sources", *flags, "--format=json"
                )
                self.assertEqual(data["error"]["code"], "INCOMPATIBLE_OPTION")
            search.assert_not_called()
            self.command(
                "search",
                "topic",
                "--include-auth-sources",
                "--profile",
                "all",
                "--sources",
                "hn,unicli-x",
            )
            self.assertEqual(search.call_args.args[0], ["hn", "unicli-x"])

    def test_auth_adapter_rejects_unlisted_source(self):
        with self.assertRaises(s.Skip):
            s.Adapter(s.registry["unicli-reddit"]).fetch(
                "topic", opts(include_auth_sources=True, sources=["unicli-x"])
            )
        self.run_cli.assert_not_called()

    def test_disjoint_ids_check_author_and_year(self):
        e = {"doi": "10.1234/x", "arxiv": "2402.14207"}
        a = dict(s.asdict(obs("crossref", doi=e["doi"])), title="Retrieval")
        b = dict(s.asdict(obs(arxiv=e["arxiv"])), title="Retrieval")
        for changed in (dict(b, authors=["Bob Jones"]), dict(b, published_at="2019")):
            with patch.object(s, "lookup", side_effect=[("ok", a), ("ok", changed)]):
                result = s.verify(e, opts(), [])
                self.assertEqual(result["status"], "mismatch")
                self.assertIn("identifier", result["differences"])

    def test_paper_with_code_url(self):
        paper = s.asdict(obs("crossref", doi="10.1234/x"))
        repo = dict(s.asdict(obs("github", github="org/repo")), title="org/repo")
        with patch.object(
            s, "lookup", side_effect=[("ok", paper), ("ok", repo)]
        ) as lookup:
            result = s.verify(
                {
                    "doi": "10.1234/x",
                    "url": "https://github.com/org/repo",
                    "title": paper["title"],
                },
                opts(),
                [],
            )
            self.assertEqual(lookup.call_count, 2)
            self.assertEqual(result["status"], "verified")

    def test_secondary_retraction_wins(self):
        first = s.asdict(obs("openreview", venue="ICLR", pub_status="withdrawn"))
        second = s.asdict(obs("crossref", is_retracted=True))
        with patch.object(s, "lookup", side_effect=[("ok", second), ("ok", first)]):
            result = s.verify({"doi": "10.1234/x", "openreview": "note"}, opts(), [])
            self.assertEqual(
                result["diff_details"]["pub_status"]["matched"], "retracted"
            )
            self.assertEqual(result["status"], "mismatch")

    def test_inline_code_comment_precedence(self):
        fake = "[fake](https://example.org/fake)"
        real = "[real](https://example.org/real)"
        for code in (
            "```" + fake + "```",
            "`<!--`",
            "``a ` b ` " + fake + "``",
            "<!-- ` " + fake + " -->",
        ):
            with self.subTest(code=code):
                self.assertEqual(
                    [r["title"] for r in s.markdown_links(code + "\n" + real)], ["real"]
                )

    def test_standalone_duplicate_bib(self):
        path = s.TMP / "refs.bib"
        path.write_text("@article{x,title={A}}\n@article{x,title={B}}")
        with patch.object(s, "verify") as verify:
            rc, data = self.command("cite-check", str(path), "--no-cache")
            (item,) = data["items"]
            self.assertEqual(
                (rc, item["status"], item["reason"]),
                (3, "unchecked", "duplicate_bib_key"),
            )
            verify.assert_not_called()

    def test_web_without_title(self):
        with patch.object(
            s, "public_page", return_value=s.Page("<body>Example</body>")
        ):
            result = s.verify(
                {"url": "https://example.org", "title": "Example"}, opts(), []
            )
            self.assertIsNone(result["title_match"])
            self.assertNotIn("title", result.get("differences", []))

    def test_nested_id_prefixes(self):
        for doi, aid in (
            ("https://doi.org/", "https://arxiv.org/abs/"),
            ("DOI:", "arXiv:"),
        ):
            nested = {"doi": doi + "10.1234/x", "arxiv": aid + "2402.14207"}
            self.assertEqual(
                list(s.references({"ids": nested}, "")),
                [("doi", "10.1234/x"), ("arxiv", "2402.14207")],
            )

    def test_preprint_venues(self):
        for venue in (
            "SSRN",
            "ChemRxiv",
            "TechRxiv",
            "Research Square",
            "medRxiv",
            "bioRxiv",
        ):
            self.assertFalse(s.formal(venue))

    def test_deep_bib_fields(self):
        path = s.TMP / "deep.bib"
        path.write_text("@article{x,title={A {B {C {D}}} End},year=2024}")
        (row,) = s.bibliography(path)
        self.assertEqual((row["title"], row["year"]), ("A {B {C {D}}} End", "2024"))
