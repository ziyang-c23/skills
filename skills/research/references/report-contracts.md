# Report contracts

[Fact](#a-fact-or-specification) · [Comparison](#b-comparison) · [Review](#c-literature-review) · [Audit](#d-citation-audit) · [Health](#source-health) · [Gate](#delivery-gate) · [Handoff](#handoff)

Use one primary layout. For mixed requests add only the fields needed for the second decision.
Replace every placeholder. Record an unavailable field with a reason when it matters to interpretation.
End each layout with source health and the highest-priority open question.

## A Fact or specification

Start with an answer qualified by applicable version, date checked, jurisdiction or account tier.
Identify the unit and denominator. Separate a documented rule from an observed response.

| Atomic claim | Primary URL or ID | Section and revision | Countercheck | Verdict |
| --- | --- | --- | --- | --- |
| Applicable rule | Issuing authority | Exact paragraph | Exception or change notice | Verified, conflicted or unverified |

Describe the exception that would change the answer.
For a quota distinguish shared from dedicated capacity and identify the time window.
If the official rule and an observed error differ, give both dates and keep causation open.

## B Comparison

State the decision and any hard exclusion criterion before ranking options.
Define population, intervention, comparator, outcome and operating context.
Use one row per option and outcome with the same units and workload across rows.

| Option and version | Criterion | Value and denominator | Workload | Locator and tier | Certainty and reason |
| --- | --- | --- | --- | --- | --- |
| Candidate | Outcome | Measured range | Platform and dataset | Benchmark table | Rating and limitation |

Identify sponsorship, excluded runs and unavailable baselines.
Show which observation discriminates between the competing explanations.
Keep incomparable measurements in separate rows without ranking them.
Conclude with a conditional recommendation, its failure mode and what evidence would reverse it.

## C Literature review

Lead with the synthesis by mechanism or outcome. Distinguish replication from repeated descriptions.
State whether coverage supports the requested scope and which limits prevented exhaustive retrieval.

### PRISMA-S search record

Use this compact audit trail for reproducibility. Report any missing elements of a requested formal review.

| Field | Required detail |
| --- | --- |
| Eligibility | Question, inclusion and exclusion criteria, language, dates and study designs |
| Search | Database and interface, profile, run date, public query as executed and filters |
| Expansion | Seeds, direction, rounds and incremental yield |
| Deduplication | Identifiers, version decisions and duplicate count |
| Screening | Retrieved records, unique records screened and exclusions by reason |
| Retrieval | Reports sought, inaccessible reports and full texts assessed |
| Inclusion | Full-text exclusions by reason, reports included and distinct study count |
| Stopping | Saturation evidence or budget ceiling and remaining coverage gaps |

Check that retrieved minus duplicates equals screened.
Screened minus early exclusions gives reports sought when each remaining record represents one report.
Explain any many-to-one mappings. Subtract inaccessible reports and full-text exclusions before counting included reports.

### Thematic evidence

| Theme | Study and edition | Design and population | Result and uncertainty | Passage and tier | Status |
| --- | --- | --- | --- | --- | --- |
| Mechanism | Primary record | Sample and setting | Outcome and denominator | Table or section | [Preprint] or VoR and update check |

Identify contradictory results, differences in protocol and open questions.
Keep unread studies outside the full-text synthesis.

## D Citation audit

Inventory original entries before parsing. Account for duplicates, unsupported syntax and missing cited keys.
Map each input occurrence to an audit unit before reconciling counts. Count repeated occurrences separately from distinct keys.
For TeX use distinct cited keys, including missing entries. For a standalone list use one unit per supplied entry.
Add omitted units manually as unchecked and label them separately from tool results.
State how cited keys map to bibliography entries and which population the totals describe.

`Audit units = verified + web + mismatch + unresolved + missing + unchecked`

| Key | State | Input field | Observed difference | Verified candidate and locator | Next action |
| --- | --- | --- | --- | --- | --- |
| Input label | Verdict | Field name | Old and observed values | Record or reason unavailable | Check version or retain uncertainty |

Report passage checks separately from identity matches.
Identify cache-only results and every unavailable index affecting the verdict.
Keep web reachability separate from bibliographic confirmation.

## Source health

Use one row per provider and distinct state, including skipped sources, host searches and cache reads.
Label counts as records, attempts or entries. Count overlapping provider hits before fusion.
Where no count was observable use unknown. Preserve zero for an observed empty response.

| Source and date | State | Count and unit | Reason or error_class | Fallback | Remaining gap |
| --- | --- | --- | --- | --- | --- |
| Provider | skipped | 0 records | Contact unavailable | Public issuer page | Filing unchecked |

## Delivery gate

1. Trace each evidence URL, DOI and identifier to this run and open the cited destination.
2. Check every material number for date, version, unit, denominator and precise locator.
3. Label preprints and document VoR, correction and retraction checks or explicit gaps.
4. Include contrary evidence and disclose sponsor interests.
5. Merge syndicated copies and explain disagreements or mark them unresolved.
6. Match all queried, skipped and degraded sources to the health table.
7. Reconcile supplied, checked and omitted counts for reviews and audits.
8. Inspect the final copy for credentials, private paths, personal data and internal topology.

For failures remove unsupported assertions or narrow and label the conclusion.
Hold sensitive drafts until the exposure is resolved.

## Handoff

Pass only the authorized, sanitized Markdown to the requested downstream workflow.
Preserve qualifications, source locators and unchecked counts when shortening.
Keep raw extracts, local history and access details private.
If sharing or publication lacks authorization, return the draft locally and stop.
