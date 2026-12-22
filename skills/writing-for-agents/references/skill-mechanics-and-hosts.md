# Skill mechanics and hosts

Identify who can discover the skill. Check packaging, invocation and host behavior separately.

## Portable core

Use a directory named for the skill. Put YAML between two lines of three hyphens at the top of SKILL.md.
For portable names use 1–64 lowercase ASCII letters, digits and single internal hyphens. Match the directory exactly.
Write a nonblank description of 1–1024 characters. Name the capability, triggering requests and likely near misses.
Describe it in third person. A workflow summary can invite action before the body loads.
Use real request verbs and objects. Contrast close cases such as running a migration and auditing migration instructions.

The minimal pair is name and description. Optional fields include license, compatibility (up to 500 characters),
metadata (string pairs) and experimental allowed-tools. Check support before relying on extensions.
Keep executable helpers in scripts/, branch guidance in references/ and templates or data in assets/.
Link resources directly from the entry with relative paths. Give long guides a contents list.
Treat fewer than 500 lines and about 5,000 body tokens as planning targets. Measure the actual host budget separately.

## Invocation

| Need | Choice | Verify |
| --- | --- | --- |
| Agent discovery or another skill needs the capability | Model-invoked, with a trigger description | Inspect visible metadata and test explicit human selection too |
| A human must decide when to start | User-invoked, with a brief human description | Check implicit selection is off and explicit invocation works |
| Several skills need the same facts | A reachable reference skill or a plain shared document | Test each caller in its installed package |

Record field presence, model visibility, human selection and resource access independently.
A hidden description can save recurring context while leaving the user responsible for recall.
If two manual skills cannot call each other, neither should own their only shared copy.
Verify a plain shared page can ship with both. For standalone distributions, generate copies from one source.

Split by invocation when a real request uses a distinct leading word or another caller needs independent access.
Pair it with a request that stays at the old entry. If both need the same steps, try a heading first.
When manual names exceed recall, provide a manual **router skill**. Return the matching name, condition and next action.
If two match, ask the distinguishing question. A hint cannot authorize or launch a manual-only action.

## Core–Adapter

Keep common decisions in Markdown. Isolate switches in target-specific configuration or generated editions.
Confirm these examples against the installed host. Mark unavailable behavior unknown.

- Claude Code — check whether `disable-model-invocation: true` hides the description and prevents implicit calls.
  For automatic discovery omit that restriction and check the index. Count eagerly imported text in startup cost.
- Codex — check the effective AGENTS.md chain, override files and configured byte budget together.
  Keep display_name and short_description in agents/openai.yaml. Check policy.allow_implicit_invocation separately.
- Cursor — test a matching and nonmatching path for rule globs before adding a semantic trigger.
- Hosts listing only names, descriptions and paths — verify the path opens and the body is actually read.

In Chinese editions, choose a consistent term for each established English concept. Test that requests in either language reach the same action, exception and stop condition.
Count non-whitespace characters, lines and UTF-8 bytes separately. English word counts miss Chinese density.
