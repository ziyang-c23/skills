# Verification and citations

- [Evidence tiers](#evidence-tiers)
- [Fulltext and tiers](#fulltext-and-tiers)
- [Cite-check rules](#cite-check-rules)
- [Report template](#report-template)

## Evidence tiers

| Tier | Material | Supports |
| --- | --- | --- |
| T1 | Official specification, original paper, tagged source or filing | Exact claims within the cited version and scope |
| T2 | Peer review, reproducible benchmark or independent replication | Confidence and limits under the stated conditions |
| T3 | Engineering blog or community discussion | Attributed experience and candidate failure modes |
| T4 | Snippet, abstract or secondary summary | Leads for further checking |

Locate the original for each material claim. Record disagreements with dates and versions.
An official announcement can establish what was announced. Test performance claims independently.
Two indexes pointing to one paper count as one underlying piece of evidence.
Rank fusion adds each source's weight divided by 60 plus its best rank.
Inspect aliases before treating similarly titled works as the same publication.

## Fulltext and tiers

Use `fulltext` for a passage after checking the identifier.
Inspect tried, extractor, char_count and truncated in JSON.
Papers and Hub cards must exceed 2,000 characters before clipping. GitHub accepts short nonempty files. Length alone cannot prove completeness.
Check the heading, version, passage boundaries and whether the extract includes the relevant table.

| Identifier | Attempt order |
| --- | --- |
| arXiv | HTML, optional arxiv and scholar readers, then abstract metadata |
| DOI | Look for an open copy via Europe PMC, OpenAlex or Crossref. Try PMC XML or open HTML, optional scholar and unpaywall readers, then available abstract. |
| GitHub | README and latest release notes. Inspect the tagged code separately. |
| HF | Raw model, dataset or space card on main. Record the revision independently. |

The default cap is 80,000 characters. Set `--max-chars` up to 200,000.
Optional readers receive `--last-page` with a default of 60.
Use `--out` with a fresh file under `$HOME/tmp` for long text.
Read only relevant passages. Mark a short or blocked extract as unavailable.
For abstract_only, attribute only claims in the abstract. Keep experimental details pending.

## Cite-check rules

Supply a BibTeX file, a TeX document, a JSON list or Markdown links.
Use ordinary braced or quoted BibTeX values. Expand macros and complex nesting first.
For TeX resolve nested includes relative to the main document directory and keep them inside it. Use `--bib` to select a bibliography.
Check the extracted keys against the original list, especially custom citation commands.
For JSON use key, title, author, year, doi, arxiv, openreview, github, type and url as applicable.
Use a list of author names or a BibTeX string with case-insensitive AND separators. Markdown links represent online items.

1. Resolve a supplied identifier first. Require two independent explicit misses before falling back.
   One miss plus a timeout remains unchecked. Multiple routes to arXiv count once.
2. Search titles in two waves, then add the first surname if needed.
   Crossref, HF Papers and arXiv lead. OpenAlex, Semantic Scholar, DBLP, OpenReview and Europe PMC follow.
3. Compare folded titles at 0.88 similarity. Prefixes of at least 25 folded characters qualify.
   Match the first surname within the first three candidate authors.
   Allow one year either way. A later formal publication may follow an arXiv preprint by more.
4. For negative title decisions require three distinct answers from Crossref, OpenAlex,
   Semantic Scholar and DBLP. Missing evidence remains unchecked.
5. For web-only references check the page title or reachability over public HTTPS.
   Redirects and private destinations require separate review.

| State | Interpretation and action |
| --- | --- |
| verified | Supplied metadata matched. Check the passage separately. |
| web | A page responded. Inspect its content and provenance. |
| unchecked | Evidence insufficient. Retry only after the restriction clears. |
| mismatch | Inspect conflicting fields and versions before suggesting a correction. |
| unresolved | No qualifying match in the responding indexes. Report their scope. |
| missing | A cited key lacks a bibliography entry. Reconcile the input. |

Fulltext exits 3 when no extract or abstract is available, even if metadata queries answered.
Exit 4 flags the last three states. Review unchecked counts even on exit 0.
Cache keys hash the script and normalized input. Unchecked outcomes are never cached.
Use `--no-cache` for a fresh check. The default cache is `$HOME/tmp/research-scout-cache`.

## Report template

Copy this outline and replace every placeholder. Keep unsupported claims out of the conclusion.

```markdown
# Question and answer
Decision, date checked, version, denominator, time window and scope.

## Findings
| Claim | Original URL or ID | Section or commit | Tier | Counterexample | Status |
| --- | --- | --- | --- | --- | --- |
| Observation | Primary record | Locator | T1 | Conflicting version | Verified |

## Source health
| Source | State | Count | Reason | Fallback |
| --- | --- | --- | --- | --- |
| Provider | skipped | 0 | Contact missing | Official site |

## Coverage
Entries supplied and checked, unresolved keys, unread passages and restrictions.
Separate observed results, author statements, community opinions and inference.
```

Before delivery reconcile all counts, inspect links and flag every contradiction.
Before a neon-brief handoff remove private paths, credentials, internal names and run history.
Hold the draft if any sensitive item or sharing permission remains unresolved.
