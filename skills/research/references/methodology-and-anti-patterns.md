# Methodology and anti-patterns

[Query design](#query-design) · [Snowballing](#snowballing) · [Lateral reading](#lateral-reading) · [Competing hypotheses](#competing-hypotheses) · [Failure checks](#failure-checks)

## Query design

Write down what would change the decision before searching. Keep the same outcome definition for all candidates.
For technical comparisons use PICOC (SRC-014). For experiences and qualitative questions try SPIDER (SRC-015).

| PICOC element | Example scope | SPIDER element | Example scope |
| --- | --- | --- | --- |
| Population | Public issue trackers | Sample | First-time maintainers |
| Intervention | Automated triage | Phenomenon of interest | Correcting mistaken labels |
| Comparison | Manual assignment | Design | Interviews |
| Outcomes | Time to first correct assignment | Evaluation | Perceived effort |
| Context | Small volunteer projects | Research type | Qualitative or mixed methods |

Search population and intervention first. Screen outcomes manually if adding outcome terms hides relevant studies.
For SPIDER widen by dropping design restrictions first. Record which change recovered a known relevant study.
Translate terms into the language of the population and preserve the original spelling of products and identifiers.

Run a PRESS-style check before spending the first round (SRC-016).

1. Map each concept to a decision criterion. Remove unrelated requirements.
2. Group alternatives with OR and join concepts with AND only where supported.
3. Check controlled vocabulary and broader or narrower headings in each index.
4. Add synonyms, historical names and abbreviations.
5. Test punctuation, phrase syntax and spelling against a known record.
6. Justify language, date and document filters. Check which records they exclude.

For example, try “issue triage” and “bug assignment” separately on a plain-text endpoint.
Keep the literal public queries and the intended relationship between them.
A failed control search calls for checking syntax and coverage before interpreting an empty set.

## Snowballing

For a review, specify eligibility before screening (SRC-010 through SRC-013).
Record dates, databases and exact filters for PRISMA-S reporting.
Distinguish records, reports and studies. Two papers may report one trial.

1. Select seeds from different authors, venues and years. Include a negative result if available.
2. Trace references backward to find the earliest mechanism, original data and baseline.
3. Follow citing works forward through OpenAlex or Semantic Scholar for corrections and replication.
4. Log seed, direction, candidate identifier, inclusion decision and reason.
5. Collapse identical identifiers and compare versions manually. Keep changed outcomes visible.
6. Count new eligible mechanisms or distinct claims after both directions.

Stop at zero new mechanisms or claims in a completed round, or at the mode ceiling.
If a citation graph is blocked, mark the direction incomplete. Saturation requires a completed pass.
When one research group dominates, use the next permitted query for another venue or terminology.

## Lateral reading

Apply SIFT to an unfamiliar publisher, benchmark or vendor (SRC-021 through SRC-025, SRC-028).
A CRAAP checklist based on the page alone cannot verify ownership or independence.

| Move | Action | Evidence to keep |
| --- | --- | --- |
| Stop | Isolate the consequential statement before reading commentary | Exact claim and publication date |
| Investigate | Search outside the site for ownership, funding and author affiliations | Sponsor and shared interests |
| Find better coverage | Seek independent tests or issuing authorities | Independent method and date |
| Trace | Follow a graph or quote to its original dataset or paragraph | Locator, units and omitted qualifiers |

For a reposted chart compare axis labels, sample period and exclusions with the original.
If all coverage traces to one press release, record one attributed announcement.

## Competing hypotheses

Use Analysis of Competing Hypotheses (ACH) for comparisons and contested claims (SRC-029, SRC-030).
State two explanations and predict an observation that separates them.
Search for “tool limitations”, “method failure mode” and “claim replication” with actual names and versions.

| Hypothetical observation | H1 · Faster algorithm | H2 · Smaller workload |
| --- | --- | --- |
| Lower reported runtime | Consistent | Consistent |
| Fewer examples in the timed run | Inconclusive | Consistent |
| Advantage disappears on equal inputs | Weakens | Consistent |

Discard nondiagnostic evidence from the choice between explanations.
Check the strongest inconsistency against the primary method and seek a result that could reverse the ranking.
If workload data are missing, withhold the speed ranking and name the matched test needed.

## Failure checks

Run these tests on the evidence map. The SRC numbers identify design motivations, not expected performance on a new task.

| Risk | Diagnostic | Repair and completion test |
| --- | --- | --- |
| R01 Invented metadata (059) | Does the DOI resolve to another title? | Run get or cite-check. Compare author, year and title with the publisher before proposing a correction. |
| R02 Decorative links (054, 056) | Does a citation cover only half the sentence? | Split the assertion and point each clause to supporting text or remove it. |
| R03 Misattribution (055) | Did the survey merely quote the result? | Follow the citation until the reporting experiment and authors are identified. |
| R04 Shallow search (048, 050, 051) | Is an entity join implicit? | Resolve each name, version and date separately. Verify the connecting identifier. |
| R05 Overconfidence (038, 049) | Is a plausible number filling a gap? | Assign Verified, Conflicted or Unverified. Abstain where evidence is missing. |
| R06 Fact dilution (057, 058) | Is a score missing its denominator? | Check each metric, unit, population and version as a separate fact. |
| R07 Context loss (060) | Did a caveat vanish during synthesis? | Reduce extracts to claim, locator and caveat rows. Read back each exception. |
| R08 Majority bias (061, 062) | Do several accounts share one source? | Group by origin, reconcile dates and preserve remaining conflicts. |
| R09 Search spam (031) | Do top results lack first-hand evidence? | Search by issuer and document identifier. Retain aggregators only as leads. |
| R10 Runaway search (031, 043) | Does another query repeat the same claim? | Check remaining rounds and marginal evidence. Stop or pivot to a named missing test. |
