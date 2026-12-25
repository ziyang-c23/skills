# 来源与许可目录

本包原创部分按根目录 `LICENSE` 发布。直接改编与上游溯源见 SRC-023、SRC-024，版权与 MIT 许可全文见根目录 `NOTICE`。
统一核验快照为 2026-12-25。未标版本的持续更新页面以该日为准。外链作品各自保留权利。
前三组只作方法参考，未复制原文、模板或代码。未确认开放许可的材料仅供查证。项目实现和实测决定具体行为。

## A · 工程文档信息架构与写法

- SRC-001 [Diátaxis Documentation Framework (Daniele Procida, 2017–2026)](https://diataxis.fr/) — CC BY-SA 4.0（核验仓库 `evildmp/diataxis-documentation-framework` `LICENSE.rst`）。支撑 `SKILL.md` 模式 A、`references/pages-and-ia.md`（Tutorial / How-to / Reference / Explanation 四象限分工与混合边界）、`assets/tutorial.md`、`assets/module-readme.md`。
- SRC-002 [Google Developer Documentation Style Guide (Google)](https://developers.google.com/style) — CC BY 4.0（正文）/ Apache-2.0（代码示例）。支撑 `SKILL.md`（读者任务导向、关键警告贴近危险操作）、`references/pages-and-ia.md`（入口与结构组织）、`references/verification-and-sync.md`（命令与输出分离、脱敏样例）。
- SRC-003 [Write the Docs: Software Documentation Guide (Write the Docs Community)](https://www.writethedocs.org/guide/) — CC BY-NC-SA 4.0（仅作方法参考）。支撑 `references/pages-and-ia.md`（从实际入口核查阅读路径、多包/混合仓页面维护与收缩）、`references/verification-and-sync.md`（随变更同步与人工抽核）。
- SRC-004 [Write the Docs: Docs as Code (Write the Docs Community)](https://www.writethedocs.org/guide/docs-as-code/) — CC BY-NC-SA 4.0（仅作方法参考）。支撑 `SKILL.md` 模式 C（按差异追踪消费者、先改权威源再生成）、`references/verification-and-sync.md`（单源维护与自动检查器分工）、`scripts/doc_guard.py`。
- SRC-005 [Docs Like Code (Anne Gentle, 1st ed. 2017 / 3rd ed. 2022)](https://www.docslikecode.com/) — Copyright Anne Gentle（正文未确认开放复用许可；站点主题模板 MIT 不覆盖书籍正文；仅作方法参考）。支撑 `references/verification-and-sync.md`（文档与代码同仓评审、按变更追踪文档漂移与发布前校验）。
- SRC-006 [GitHub Flavored Markdown Spec (GitHub, 0.29-gfm)](https://github.github.com/gfm/) — CC BY-SA 4.0（基于 John MacFarlane CommonMark Spec）。支撑 `references/verification-and-sync.md`（检查器解析边界）、`scripts/doc_guard.py` 与 `tests/test_doc_guard.py`（围栏代码块、HTML 注释、行内链接与标题语法，平台锚点仅作近似匹配）。

## B · 代码注释、契约与诊断文案

- SRC-007 [Google C++ Style Guide — Comments (Google)](https://google.github.io/styleguide/cppguide.html#comments) — CC BY 3.0（核验 `google/styleguide` `LICENSE`）。支撑 `SKILL.md` 模式 B（实现注释保留不变量、反直觉理由与误用后果，删除纯复述）、`references/comments-and-residue.md`（接口注释与实现注释分工、所有权与生命周期）。
- SRC-008 [Google Python Style Guide — Comments and Docstrings (Google)](https://google.github.io/styleguide/pyguide.html#38-comments-and-docstrings) — CC BY 3.0（核验 `google/styleguide` `LICENSE`）。支撑 `references/comments-and-residue.md`（公共说明首句直述行为、参数/返回/异常契约与调用约束）。
- SRC-009 [Rust API Guidelines — Documentation (The Rust Project Developers, 2017–2025)](https://rust-lang.github.io/api-guidelines/documentation.html) — Apache-2.0 OR MIT（核验 `rust-lang/api-guidelines` `LICENSE-APACHE` 与 `LICENSE-MIT`）。支撑 `references/comments-and-residue.md`（前置条件、异常/panic、副作用、所有权与文档测试保护）、`assets/module-readme.md`（最小用例与调用约束）。
- SRC-010 [The Rustdoc Book (The Rust Project Contributors)](https://doc.rust-lang.org/rustdoc/) — Apache-2.0 OR MIT（核验 `rust-lang/rust` `COPYRIGHT`）。支撑 `references/comments-and-residue.md`（保护文档测试与注释语法边界）、`references/verification-and-sync.md`（源码内联定义作为派生文档的权威源）。
- SRC-011 [PEP 257 — Docstring Conventions (David Goodger & Guido van Rossum, 2001)](https://peps.python.org/pep-0257/) — Public Domain。支撑 `references/comments-and-residue.md`（公共说明首句简明祈使描述行为与副作用，不复述类型与签名）。
- SRC-012 [numpydoc Style Guide (Stefan van der Walt, Pauli Virtanen & NumPy Community, 2008–2026)](https://numpydoc.readthedocs.io/en/latest/format.html) — BSD-2-Clause（核验 `numpy/numpydoc` `LICENSE.txt`）。支撑 `references/comments-and-residue.md`（结构化接口契约分段及行为契约与非契约元数据的边界）。
- SRC-013 [TSDoc Specification (Microsoft)](https://tsdoc.org/) — MIT（核验 `microsoft/tsdoc` `LICENSE`）。支撑 `SKILL.md` 模式 B 与 `references/comments-and-residue.md`（只补类型系统无法表达的语义限制，保护标签、参数名与工具解析语法）。
- SRC-014 [JSDoc 3 Documentation (Michael Mathews & JSDoc Contributors)](https://jsdoc.app/) — CC BY-SA 3.0（文档站点 `jsdoc/jsdoc.github.io`）/ Apache-2.0（工具源码 `jsdoc/jsdoc`）。支撑 `SKILL.md` 模式 B 与 `references/comments-and-residue.md`（沿用项目标签约定，明示异常、回调生命周期与返回差异）。
- SRC-015 [Command Line Interface Guidelines (Aanand Prasad, Ben Firshman, Carl Tashian & Eva Parish, 2020–2026)](https://clig.dev/) — CC BY-SA 4.0（核验 `cli-guidelines/cli-guidelines` `LICENSE`）。支撑 `SKILL.md` 模式 B、`references/comments-and-residue.md`（“可见字符串”：退出码、输出流、可解析格式、管道消费者兼容与可行下一步）、`references/upgrades-and-postmortems.md`（CLI 选项与退出码兼容面）。
- SRC-016 [Google Technical Writing: Error Messages (Google)](https://developers.google.com/tech-writing/error-messages) — CC BY 4.0（正文）/ Apache-2.0（代码示例）。支撑 `references/comments-and-residue.md`（“可见字符串”：写明失败对象、违反规则与确定可行的修正，不凭猜测建议重试，不泄露敏感值）。
- SRC-017 [RFC 2119 — Key words for use in RFCs to Indicate Requirement Levels (Scott Bradner, IETF BCP 14, 1997)](https://www.rfc-editor.org/rfc/rfc2119) — IETF RFC（unlimited distribution；受 IETF Trust / BCP 78 约束）。支撑 `references/comments-and-residue.md`（“义务与确定性”：必须/建议/可以/可能严格区分，保留合法标准号引用）、`tests/test_doc_guard.py`（`test_advisory` 保留例）。

## C · 实验复现、升级指南与事故复盘

- SRC-018 [Improving Reproducibility in Machine Learning Research: A Report from the NeurIPS 2019 Reproducibility Program (Joelle Pineau et al., JMLR Vol. 22, No. 164, 2021)](https://jmlr.org/papers/v22/20-303.html) — CC BY 4.0。支撑 `references/experiments.md`（可证伪问题、运行条件/随机源/重复次数/数据划分、完整失败分母及原始观测与汇总分离）。
- SRC-019 [NeurIPS Paper Checklist Guidelines (NeurIPS Organizing Committee, 2023–2026)](https://neurips.cc/public/guides/PaperChecklist) — Copyright NeurIPS Organizing Committee（页面未声明开放许可，仅作方法参考）。支撑 `references/experiments.md`（误差条与波动口径、统计检验前提、局限性与负结果披露、计算资源与受限数据访问边界）。
- SRC-020 [Keep a Changelog 1.1.0 (Olivier Lacan, 2014–2026)](https://keepachangelog.com/en/1.1.0/) — MIT（核验 `olivierlacan/keep-a-changelog` `LICENSE`）。支撑 `references/upgrades-and-postmortems.md`（面向人类读者的版本变更分级、弃用警告、破坏性变更与未发布草稿归并）。
- SRC-021 [Semantic Versioning 2.0.0 (Tom Preston-Werner, 2013)](https://semver.org/spec/v2.0.0.html) — CC BY 3.0。支撑 `references/upgrades-and-postmortems.md`（公开兼容契约边界、破坏性变更与相邻受支持升级区间）、`assets/upgrade-guide.md`（起始版本到目标版本的迁移核对）。
- SRC-022 [Google SRE Book Ch. 15: Postmortem Culture — Learning from Failure (John Lunney & Sue Lueder, O'Reilly / Google, 2016)](https://sre.google/sre-book/postmortem-culture/) — CC BY-NC-ND 4.0（仅作方法参考）。支撑 `references/upgrades-and-postmortems.md`（“复盘只写有证据的因果”：无责文化、统一时区时间线、事实与推断分离、防检恢可验证行动项）、`assets/postmortem.md`。

## D · 改编与上游溯源

- SRC-023 [WncFht/agent-maintenance (`maintain-docs` & `maintain-prose`, commit `527af880f6feb0e352cae42b2c7601dc443b2b70`, 2026-10-29)](https://github.com/WncFht/agent-maintenance/tree/527af880f6feb0e352cae42b2c7601dc443b2b70) — MIT（`Copyright (c) 2026 DeepSeek`，已核验根 `LICENSE` 与 `来源与取舍.md`）。本包直接改编上游：支撑 `SKILL.md`（三模式整合框架原型）、`references/pages-and-ia.md`、`references/comments-and-residue.md`、`references/experiments.md`、`references/upgrades-and-postmortems.md`、`references/verification-and-sync.md` 及 4 份 `assets/*.md` 骨架。
- SRC-024 [deepseek-ai/deepseek-harness (`docs/AGENTS.md`, `dsh-doc`, `dsh-prose-standard`, `dsh-create-upgrade-guide`, pinned commit `571902028a75c64c1d767f4ae5fd099485f0ddf0`, 2026)](https://github.com/deepseek-ai/deepseek-harness/tree/571902028a75c64c1d767f4ae5fd099485f0ddf0) — MIT（`Copyright (c) 2026 DeepSeek`）。`WncFht/agent-maintenance` 规则原始上游：奠定“一项事实一个权威归属（one home per fact）”、文档层级与篇幅预算、注释契约守恒、思维链残留清理及外部破坏性变更升级指南核心方法论。
