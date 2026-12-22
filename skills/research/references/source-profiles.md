# Source profiles

- [Profile routing](#profile-routing)
- [Rate limits and env](#rate-limits-and-env)
- [Optional clients](#optional-clients)
- [Local pulse hook](#local-pulse-hook)

## Profile routing

Start with the smallest group that can answer the question.
Use `--sources crossref,openalex` to replace the profile with a specific list.
A source may answer successfully with zero rows. Inspect counts and coverage separately.

| Profile | Sources | Coverage limits |
| --- | --- | --- |
| academic | arxiv, openalex, semantic-scholar, crossref, hf-papers, openreview, dblp, europepmc | Default. Indexes differ in lag, fields and disciplinary coverage. |
| code | github, hf-hub, modelscope | Repository search and model metadata. Select datasets or spaces with `--hub`. |
| community | hn, bluesky, lobsters, unicli-lobsters, unicli-x, unicli-reddit | Discussion leads. Direct Lobsters filters recent titles locally. |
| cn | unicli-36kr, unicli-juejin, unicli-v2ex, unicli-zhihu, unicli-xiaohongshu | Optional public clients and gated sites. |
| regulatory | sec-edgar, federal-register | US filings and notices. Confirm the effective date on the document itself. |
| tech | academic, code, community | Compare published methods with implementations and user reports. |
| all | All five groups | Use only if the question spans all groups. Login gates still apply. |

Use host search for official specifications, news, changelogs and historical discussion outside these feeds.
For a known issuer use `get cik:320193`. For a repository use `get github:owner/repo`.
For a card use `get hf:datasets:owner/name` or `get hf:owner/model`.
Other lookups accept arXiv, DOI and OpenReview identifiers.

Search requests use one page per provider. Set `--limit` from 1 to 100.
With `--days N`, HN applies a server filter. Other providers filter the returned page locally.
Unknown or imprecise dates can be excluded. Repository dates may indicate updates.
Never infer publication volume from these samples.

## Rate limits and env

These are client safeguards. Check current provider terms before planning repeated runs.
Each process starts with fresh counters. Do not parallelize processes to evade limits.

| Service | Local control | Action on restriction |
| --- | --- | --- |
| arXiv | Three seconds per host between starts | Prefer the abstract page for known identifiers. |
| OpenAlex | Budget for the 2026 Credits model. One page of at most 25, two seconds between starts. | Optional `OPENALEX_API_KEY`. Switch to Crossref on throttling. |
| Semantic Scholar | Two seconds between starts | Optional `SEMANTIC_SCHOLAR_API_KEY` or `S2_API_KEY`. |
| Crossref | Optional contact for polite access | Set `RESEARCH_CONTACT_EMAIL` only if sharing that address is authorized. |
| GitHub | Local gh first for search, then REST. Six seconds between REST starts. | Optional `GH_TOKEN` or `GITHUB_TOKEN`. |
| Hugging Face | Single-page papers or Hub requests | Optional `HF_TOKEN`. Check visibility before sharing results. |
| ModelScope | OpenAPI first | Public client fallback for endpoint changes. Stop on access controls. |
| Bluesky | Anonymous public endpoint, at most 50 posts, no cursor | Reduce scope or use public links. |
| SEC EDGAR | Custom agent and contact, 0.15 seconds between starts per host | Skipped without `RESEARCH_CONTACT_EMAIL`. |

The client retries 429 or 503 once after at most ten seconds.
A second consecutive 429 opens a host circuit. Transport failures cool the source for 300 seconds.
A challenge, access denial or parser failure leaves the result unknown.
The deadline covers an attempt. DNS and blocking reads can take longer on some systems.

## Optional clients

Use a trusted executable search path. Keep secrets in an approved local environment.
The Python client needs no packages. Missing gh selects the REST fallback.
Missing unicli skips its standalone sources. Its calls run serially without automatic retry.
Public search clients cover Lobsters, 36kr, Juejin and V2EX.
Use a public site query through the host if a client is unavailable.

X, Reddit, Zhihu and Xiaohongshu require explicit approval and an existing compliant session.
Only then specify the individual source and `--include-auth-sources`.
If a login or browser challenge appears, stop and report skipped coverage.
Avoid broad authenticated profiles. A client can inherit local account access.

## Local pulse hook

Set `--local-pulse DIR` or `RESEARCH_LOCAL_PULSE_DIR` to include local leads.
A missing directory skips an explicit local-pulse request with a reason.
Profile searches silently omit absent directories. An explicit source list never adds extra sources. Public searches still receive the query.
Keep private strings out of the query. Select `--sources local-pulse` for local-only work.

The read-only probe accepts these inputs in order.

1. `pulse/latest.json` containing an array or an object with items or entries.
2. Up to 366 recent `YYYY-MM-DD.json` snapshots within the requested window.
3. `catalog.sqlite` opened read-only and immutable on a stable snapshot.
   It inspects up to 1,000 rows each from works and unified_observations.

Provide title and HTTP(S) URL. Optional fields include summary, tags and published_at.
Matches count query terms in the title, summary and tags.
Review local-pulse records separately and follow the primary URL before citing them.
