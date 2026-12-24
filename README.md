# Agent Skills

## Active

### Agent Meta & Collaboration

- [writing-for-agents](skills/writing-for-agents/SKILL.md) — Write, audit and trim instructions for agents.
- [agent-instructions](skills/agent-instructions/SKILL.md) — 编写与审计分层代理指令，排查规则冲突和技能误触发。

### Writing & Documentation

- [repo-docs](skills/repo-docs/SKILL.md) — 编写和维护仓库文档、代码注释与诊断文案。
- [decision-memory](skills/decision-memory/SKILL.md) — 用 ADR 和决策笔记记录取舍与重审条件，维护领域术语表。
- [zh-deai-language](skills/zh-deai-language/SKILL.md) — 润色中文，保留原意和作者语气。
- [zh-academic-style](skills/zh-academic-style/SKILL.md) — 校订学术中文，核对术语与证据边界。

### Research & Discovery

- [research](skills/research/SKILL.md) — Verify claims, compare technologies, review literature and audit citations.

## In Progress / 待整理技能池（40 套）

### Research & Discovery

[grill-me](in-progress/grill-me/SKILL.md) · [grilling](in-progress/grilling/SKILL.md) · [grill-with-docs](in-progress/grill-with-docs/SKILL.md) · [to-questionnaire](in-progress/to-questionnaire/SKILL.md) · [to-spec](in-progress/to-spec/SKILL.md) · [to-tickets](in-progress/to-tickets/SKILL.md) · [domain-modeling](in-progress/domain-modeling/SKILL.md)

### Software Engineering

[codebase-design](in-progress/codebase-design/SKILL.md) · [improve-codebase-architecture](in-progress/improve-codebase-architecture/SKILL.md) · [implement](in-progress/implement/SKILL.md) · [implement-spec](in-progress/implement-spec/SKILL.md) · [tdd](in-progress/tdd/SKILL.md) · [prototype](in-progress/prototype/SKILL.md) · [diagnosing-bugs](in-progress/diagnosing-bugs/SKILL.md) · [triage](in-progress/triage/SKILL.md) · [code-review](in-progress/code-review/SKILL.md) · [pr](in-progress/pr/SKILL.md) · [wayfinder](in-progress/wayfinder/SKILL.md) · [wizard](in-progress/wizard/SKILL.md) · [setup-pre-commit](in-progress/setup-pre-commit/SKILL.md) · [git-guardrails-claude-code](in-progress/git-guardrails-claude-code/SKILL.md) · [setup-ts-deep-modules](in-progress/setup-ts-deep-modules/SKILL.md) · [software-factory](in-progress/software-factory/SKILL.md)

### Writing & Documentation

[maintain-prose](in-progress/maintain-prose/SKILL.md) · [maintain-docs](in-progress/maintain-docs/SKILL.md) · [maintain-decision-notes](in-progress/maintain-decision-notes/SKILL.md) · [writing-beats](in-progress/writing-beats/SKILL.md) · [writing-fragments](in-progress/writing-fragments/SKILL.md) · [writing-shape](in-progress/writing-shape/SKILL.md)

### Agent Meta & Collaboration

[handoff](in-progress/handoff/SKILL.md) · [retro](in-progress/retro/SKILL.md) · [teach](in-progress/teach/SKILL.md) · [wait-what](in-progress/wait-what/SKILL.md) · [chief-of-staff](in-progress/chief-of-staff/SKILL.md) · [claude-handoff](in-progress/claude-handoff/SKILL.md) · [loop-me](in-progress/loop-me/SKILL.md)

### Vendor-Specific

[ask-matt](in-progress/ask-matt/SKILL.md) · [setup-matt-pocock-skills](in-progress/setup-matt-pocock-skills/SKILL.md) · [migrate-to-shoehorn](in-progress/migrate-to-shoehorn/SKILL.md) · [scaffold-exercises](in-progress/scaffold-exercises/SKILL.md)

## Install

Keep the checkout intact for links between skills. From the repository root, set PROJECT to a project that supports skill symlinks and choose an active skill.

```sh
name=writing-for-agents
mkdir -p "${PROJECT:?}/.agents/skills"
dest="$PROJECT/.agents/skills/$name"
if [ ! -e "$dest" ] && [ ! -L "$dest" ]; then
  ln -s "$PWD/skills/$name" "$dest"
fi
```

## Attribution and licensing

[来源清单 / Provenance](UPSTREAM.json) records revisions and local edits.
39 skills come from [Matt Pocock](https://github.com/mattpocock/skills) under the [MIT license](LICENSE).
[Research attribution](skills/research/NOTICE) records the original brief and retrieval code provenance.
The three maintain-* skills come from [agent-maintenance](https://github.com/WncFht/agent-maintenance) and retain their own MIT notices.
子目录许可优先。The local license in each skill takes precedence.

感谢 Matt Pocock、WncFht、DeepSeek、维基百科贡献者及两份来源表中列出的作者。
[中文润色](skills/zh-deai-language/LICENSE)与[学术校订](skills/zh-academic-style/LICENSE)的原创正文和原创教学例句均采用 MIT。参见[润色资料](skills/zh-deai-language/references/sources.md)和[学术资料](skills/zh-academic-style/references/sources.md)。外部参考作品保留各自权利，PolyForm-Noncommercial-1.0.0 项目仅供方法参考。

The original Chinese guides and their original examples use MIT. The [bilingual index](skills/zh-deai-language/references/wikipedia-signs-en-zh.md) is a separate adaptation under [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/). It translates and reorganizes material by Wikipedia contributors from the [English](https://en.wikipedia.org/w/index.php?oldid=1392665522) and [Chinese](https://zh.wikipedia.org/w/index.php?oldid=96170373) revisions. Retain attribution and share adaptations alike.
