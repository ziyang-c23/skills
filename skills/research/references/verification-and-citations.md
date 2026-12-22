# Verification and citations

- [Evidence tiers](#evidence-tiers)
- [Certainty](#certainty)
- [Publication status](#publication-status)
- [Full-text extraction](#full-text-extraction)
- [Cite-check rules](#cite-check-rules)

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
Rank fusion adds weight / (60 + best rank) for each source.
Inspect aliases before treating similarly titled works as the same publication.

Use question-specific evidence levels in the spirit of OCEBM (SRC-026).
A release note can establish the announced version. A comparative effect needs a controlled experiment.
For grey literature record editorial control and retrievability separately (Garousi, SRC-017).

| Grey tier | Examples | Check |
| --- | --- | --- |
| First | Institutional white paper or technical report | Named authors, methods and archived edition |
| Second | Annual report, presentation or project release notes | Issuer, revision and independent checks on promotional claims |
| Third | Blog, forum post or informal exchange | Original author and context, then seek reproducible evidence |

## Certainty

Use a GRADE-inspired judgment per outcome (SRC-027). This compact assessment cannot substitute for formal GRADE review.
Start with the strongest relevant design. Give matched independent replication more weight than indirect testimony.
Record every serious limitation and explain how it changes the conclusion.

| Downgrade | Example | Check before retaining confidence |
| --- | --- | --- |
| Risk of bias | Vendor chose all baselines | Independent matched comparison |
| Inconsistency | Replications disagree | Comparable protocol and versions |
| Indirectness | Other hardware or dataset | Target workload evidence |
| Imprecision | Tiny sample or missing denominator | Counts and uncertainty interval |
| Publication bias | Only successful cases published | Registered outcomes and null findings |

Use High for robust direct support, Moderate when a limitation may change the estimate,
Low when substantial uncertainty remains and Very Low when the direction itself is uncertain.
With no supporting passage, abstain. A low rating still requires evidence.

## Publication status

1. Tag an unreviewed manuscript `[Preprint]` with its revision. Search by title and first author for a Version of Record (VoR).
2. Compare methods, sample sizes and conclusions across editions. Cite the version actually supporting the claim.
3. For essential results check the publisher, Crossmark and available Retraction Watch updates by DOI (SRC-018 through SRC-020).
4. Record check date and notice locator. An absent Crossmark badge leaves status open.
5. Exclude retracted findings from positive support. For corrections use the amended passage and describe the change.
   Flag expressions of concern or unavailable checks and seek independent replication.

## Full-text extraction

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
Use the extractor field to distinguish a metadata abstract from a complete passage.

## Cite-check rules

NotFound is an explicit negative answer for an identifier. Unavailable means the request could not settle identity.
For example, a 404 plus a 429 cannot establish absence. Record the affected key and the restricted provider.
A successful title query with zero hits counts toward index coverage only.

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

For a suspected DOI mismatch compare title, first author and year with the registration and publisher.
For arXiv compare revision dates before treating a later publication year as an error.
Keep suggested BibTeX changes in the report with original value, candidate value and supporting field.
Preserve unresolved items under their original keys. A matching record cannot establish sentence-level support.

Cache keys hash the script and normalized input. Unchecked outcomes are never cached.
Treat cached verdicts as historical leads. Use `--no-cache` for a fresh check. The default cache is `$HOME/tmp/research-scout-cache`.
