# Agent Skills

44 套技能，按任务选择。Select a skill by task and review its instructions and scripts before use.

[工程与文档 · engineering](skills/engineering/)

[写作与校订 · writing](skills/writing/)

[通用效率 · productivity](skills/productivity/)

[工具 · misc](skills/misc/)

[实验性工作流 · in-progress](skills/in-progress/)


## 工程与文档 · engineering

- [ask-matt](skills/engineering/ask-matt/SKILL.md)
- [code-review](skills/engineering/code-review/SKILL.md)
- [codebase-design](skills/engineering/codebase-design/SKILL.md)
- [diagnosing-bugs](skills/engineering/diagnosing-bugs/SKILL.md)
- [domain-modeling](skills/engineering/domain-modeling/SKILL.md)
- [grill-with-docs](skills/engineering/grill-with-docs/SKILL.md)
- [implement](skills/engineering/implement/SKILL.md)
- [implement-spec](skills/engineering/implement-spec/SKILL.md)
- [improve-codebase-architecture](skills/engineering/improve-codebase-architecture/SKILL.md)
- [maintain-decision-notes](skills/engineering/maintain-decision-notes/SKILL.md)
- [maintain-docs](skills/engineering/maintain-docs/SKILL.md)
- [pr](skills/engineering/pr/SKILL.md)
- [prototype](skills/engineering/prototype/SKILL.md)
- [research](skills/engineering/research/SKILL.md)
- [retro](skills/engineering/retro/SKILL.md)
- [setup-matt-pocock-skills](skills/engineering/setup-matt-pocock-skills/SKILL.md)
- [tdd](skills/engineering/tdd/SKILL.md)
- [to-spec](skills/engineering/to-spec/SKILL.md)
- [to-tickets](skills/engineering/to-tickets/SKILL.md)
- [triage](skills/engineering/triage/SKILL.md)
- [wayfinder](skills/engineering/wayfinder/SKILL.md)
- [wizard](skills/engineering/wizard/SKILL.md)

## 写作与校订 · writing

- [maintain-prose](skills/writing/maintain-prose/SKILL.md)
- [zh-academic-style](skills/writing/zh-academic-style/SKILL.md)
- [zh-deai-language](skills/writing/zh-deai-language/SKILL.md)

## 通用效率 · productivity

- [grill-me](skills/productivity/grill-me/SKILL.md)
- [grilling](skills/productivity/grilling/SKILL.md)
- [handoff](skills/productivity/handoff/SKILL.md)
- [teach](skills/productivity/teach/SKILL.md)
- [to-questionnaire](skills/productivity/to-questionnaire/SKILL.md)
- [wait-what](skills/productivity/wait-what/SKILL.md)
- [writing-for-agents](skills/productivity/writing-for-agents/SKILL.md)

## 工具 · misc

- [git-guardrails-claude-code](skills/misc/git-guardrails-claude-code/SKILL.md)
- [migrate-to-shoehorn](skills/misc/migrate-to-shoehorn/SKILL.md)
- [scaffold-exercises](skills/misc/scaffold-exercises/SKILL.md)
- [setup-pre-commit](skills/misc/setup-pre-commit/SKILL.md)

## 实验性工作流 · in-progress

- [chief-of-staff](skills/in-progress/chief-of-staff/SKILL.md)
- [claude-handoff](skills/in-progress/claude-handoff/SKILL.md)
- [loop-me](skills/in-progress/loop-me/SKILL.md)
- [setup-ts-deep-modules](skills/in-progress/setup-ts-deep-modules/SKILL.md)
- [software-factory](skills/in-progress/software-factory/SKILL.md)
- [writing-beats](skills/in-progress/writing-beats/SKILL.md)
- [writing-fragments](skills/in-progress/writing-fragments/SKILL.md)
- [writing-shape](skills/in-progress/writing-shape/SKILL.md)

## 使用方式 / Usage

保留目录结构，避免跨技能链接失效。在仓库根目录执行以下示例前，先确认宿主支持项目级软链，且目标名空闲。实验技能请单独评估。
Keep the checkout intact for cross-skill links. For a host that supports project-local symlinks, set PROJECT to the destination project and run from this repository's root.

```sh
mkdir -p "${PROJECT:?}/.agents/skills"
dest="$PROJECT/.agents/skills/tdd"
if [ ! -e "$dest" ] && [ ! -L "$dest" ]; then
  ln -s "$PWD/skills/engineering/tdd" "$dest"
fi
```

## 来源与许可 / Attribution and licensing

[来源清单 / Provenance](UPSTREAM.json) records revisions and local edits.
39 skills come from [Matt Pocock](https://github.com/mattpocock/skills) under the [MIT license](LICENSE).
The three maintain-* skills come from [agent-maintenance](https://github.com/WncFht/agent-maintenance) and retain their own MIT notices.
子目录许可优先。The local license in each skill takes precedence.

工程类收录开发流程与文档治理。maintain-prose 处理句子和段落，归入写作类，与维护文档的技能交叉链接。效率类用于学习与协作，工具类收录独立操作，实验类供试用评估。

感谢 Matt Pocock、WncFht、DeepSeek、维基百科贡献者及两份来源表中列出的作者。
[中文润色](skills/writing/zh-deai-language/LICENSE)与[学术校订](skills/writing/zh-academic-style/LICENSE)的原创正文和原创教学例句均采用 MIT。参见[润色资料](skills/writing/zh-deai-language/references/sources.md)和[学术资料](skills/writing/zh-academic-style/references/sources.md)。外部参考作品保留各自权利，PolyForm-Noncommercial-1.0.0 项目仅供方法参考。

The original Chinese guides and their original examples use MIT. The [bilingual index](skills/writing/zh-deai-language/references/wikipedia-signs-en-zh.md) is a separate adaptation under [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/). It translates and reorganizes material by Wikipedia contributors from the [English](https://en.wikipedia.org/w/index.php?oldid=1392665522) and [Chinese](https://zh.wikipedia.org/w/index.php?oldid=96170373) revisions. Retain attribution and share adaptations alike.

## 校验 / Verification

For each Chinese guide, sort all files under its directory by UTF-8 bytes of their relative POSIX paths. Concatenate the lowercase hexadecimal SHA-256 digests of their raw bytes without separators. Hash this ASCII string with SHA-256 to reproduce `snapshot_sha256`. The manifest lists file hashes and editorial changes.
