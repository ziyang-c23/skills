# 来源与许可目录

本技能为完全独立的单技能包，原创整合内容、参考文档、模板、`scripts/notes_guard.py` v2 与离线测试套件采用 MIT 许可（见根部 `LICENSE`），上游 MIT 版权声明完整保留于 `NOTICE`。下表按独立连续编号记录核心方法与上游来源（快照日期：2026-12）。

| 编号 | 来源与仓库/文献 | 版本 / 提交 | 许可 | 吸收内容与边界说明 |
|---|---|---|---|---|
| `SRC-001` | [WncFht/agent-maintenance](https://github.com/WncFht/agent-maintenance)（`maintain-decision-notes`、`decision-notes.md`、`archived/AGENTS.md`、`scripts/notes_guard.py` v1） | `527af880f6feb0e352cae42b2c7601dc443b2b70` | MIT（Copyright 2026 DeepSeek） | 四态生命周期、取代/转正/功能移除规则、冻结历史不变量与追加式 SHA-256 封存机制；v2 重构并修复 8+ 缺陷且剔除冗余文档预算拷贝 |
| `SRC-002` | [mattpocock/skills](https://github.com/mattpocock/skills)（`skills/engineering/domain-modeling`：`SKILL.md`、`ADR-FORMAT.md`、`GLOSSARY-FORMAT.md`） | `d65391149dbb5fe76478e76fa8d5122b2aa5a70e` | MIT（Copyright 2026 Matt Pocock） | ADR 入库三门槛、极简 ADR 格式、7 类典型达标决策、主动术语建模四动作、`GLOSSARY.md` 与 `GLOSSARY-MAP.md` 规范 |
| `SRC-003` | Michael Nygard, *Documenting Architecture Decisions*（Cognitect Blog, 2011） | 2011-11-15 | 方法参考 | 轻量不可变架构决策记录（ADR）基本结构与状态演进思想 |
| `SRC-004` | [MADR — Markdown Architectural Decision Records](https://adr.github.io/madr/) | v3 / v4 规范 | CC0-1.0 / MIT（方法参考） | 可选 YAML frontmatter、`Considered Options` 与 `Consequences` 渐进章节参考 |
| `SRC-005` | Eric Evans, *Domain-Driven Design: Tackling Complexity in the Heart of Software*（Addison-Wesley, 2003） | 2003 | 方法参考 | Ubiquitous Language（通用语言）与 Bounded Context（限界上下文）词汇隔离原则 |
| `SRC-006` | [Git `rev-parse` 文档](https://git-scm.com/docs/git-rev-parse) 与 [GitHub Actions Security Guides — Secure Use](https://docs.github.com/en/actions/reference/security/secure-use) | 2026-12 核验 | 公开技术参考 | `--end-of-options` 防参数注入、提交对象强校验与受保护 CI 可信 `--base` 隔离原则 |
