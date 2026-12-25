# 权威来源与工程先例

本技能为 100% 独立的单技能包，本账本集中记录本技能依赖的一手开放标准、宿主机制文档、关键实证研究与开源工程先例。原创正文、规则体系、零依赖静态检查脚本与离线测试依本目录 `LICENSE`（MIT）发布；上游前身方法归属与完整上游 MIT 许可声明见本目录 `NOTICE`。

- **在线核验快照日期**：`2026-12-25`。全表在本技能内从 `SRC-001` 起独立连续编号，外链仅作查证原文之用，所指作品保留各自权利。
- **许可标注口径**：“未确认”表示该官方网页或技术博客未核得开放再分发许可，本技能仅引用客观事实与方法论，未复制原文、模板或代码；仓库许可仅覆盖其声明范围；arXiv 默认分发许可仅授予 arXiv 平台分发权，不等同于 CC 开放许可。
- **版本与实证边界**：宿主行为随客户端版本演进，未在公开文档中稳定固化的版本号与上限值须按 `references/project-scope-and-hosts.md` 的 6 项冒烟自检在目标环境实测确认；实证论文的数值限于各自评测集，不可外推为通用硬阈值。

## A. 官方规范与宿主机制

核对打包字段、跨宿主发现规则与确定性门禁机制时查阅；部署前以本机实装宿主行为为准。

- SRC-001 [Agent Skills Specification](https://agentskills.io/specification) — Agentic AI Foundation（AAIF / Linux Foundation，Anthropic 于 2026-10-22 捐赠；参考仓库 `agentskills/agentskills`）｜代码与规范 Apache-2.0，非规范文档 CC BY 4.0（依 `GOVERNANCE.md`）｜支撑 `SKILL.md` 路径 C、`references/skill-packaging-and-routing.md`（6 字段便携核、`name`/`description` 约束、可移植性悬崖、三层渐进披露）与 `scripts/check_instructions.py`（`FM-*`/`PKG-*`）。
- SRC-002 [AGENTS.md Open Format](https://agents.md/) — Agentic AI Foundation（AAIF / Linux Foundation；规范仓库 `agentsmd/agents.md`）｜MIT（站点与规范仓库）｜支撑 `SKILL.md` 路径 B、`references/project-scope-and-hosts.md`（Core–Adapter 单一正本架构与跨宿主纯 Markdown 入口公约）。
- SRC-003 [Effective context engineering for AI agents](https://www.anthropic.com/engineering/effective-context-engineering-for-ai-agents) — Anthropic Engineering（2025-09-29）｜未确认（官方专有博客，仅引事实）｜支撑 `SKILL.md` 冲突仲裁顺序与极简原则、`references/controls-and-pathologies.md`（上下文注意力预算与按需加载）。
- SRC-004 [Equipping agents for the real world with Agent Skills](https://www.anthropic.com/research/equipping-agents-for-the-real-world-with-agent-skills) — Barry Zhang, Keith Lazuka, Mahesh Murag / Anthropic（2025-10-16）｜未确认（官方专有博客，仅引事实）｜支撑 `references/skill-packaging-and-routing.md`（文件系统目录化技能包、Tier 1/2/3 三层披露与脚本外包模型）。
- SRC-005 [Skill authoring best practices](https://platform.claude.com/docs/en/agents-and-tools/agent-skills/best-practices) — Anthropic / Claude Platform Docs（2025–2026）｜未确认（官方专有文档，仅引事实）｜支撑 `references/skill-packaging-and-routing.md`（单跳引用、精简写作、`description` 触发写法与脚本运行契约）、`references/controls-and-pathologies.md`（Plan-Validate-Execute）。
- SRC-006 [Improving skill-creator: Test, measure, and refine Agent Skills](https://claude.com/resources/articles/improving-skill-creator-test-measure-and-refine-agent-skills) — Anthropic / Claude Blog（2026-03-03）｜未确认（官方专有博客，仅引事实）｜支撑 `references/verification-and-ablation.md`（60/40 防过拟合触发调优、A/B 基准对比与 Capability Uplift / Encoded Preference 双分型生命周期）。
- SRC-007 [How Claude remembers your project](https://code.claude.com/docs/en/memory) — Anthropic / Claude Code Docs（2025–2026）｜未确认（官方专有文档，仅引事实）｜支撑 `references/project-scope-and-hosts.md`（`CLAUDE.md` 祖先链串联、`@import` 全量展开、`.claude/rules/` `paths:` 规则、`CLAUDE.local.md` 隔离与约 200 行推荐线；具体补丁版本差异须本机实测复核）。
- SRC-008 [Extend Claude with skills](https://code.claude.com/docs/en/skills) — Anthropic / Claude Code Docs（2025–2026）｜未确认（官方专有文档，仅引事实）｜支撑 `references/skill-packaging-and-routing.md`（Claude Code 专有扩展纠偏：`allowed-tools` 非禁用白名单、`context: fork` 隔离语义、`disable-model-invocation` 显式调用、目录预算与压缩截断顺序）。
- SRC-009 [Hooks reference](https://code.claude.com/docs/en/hooks) — Anthropic / Claude Code Docs（2025–2026）｜未确认（官方专有文档，仅引事实）｜支撑 `SKILL.md`（Hook/CI 门禁保存即改变后续会话所需权限为 `Activate`）、`references/controls-and-pathologies.md`（C2 生命周期 Hook 确定性拦截替代纯文本叮嘱）。
- SRC-010 [Custom instructions with AGENTS.md](https://developers.openai.com/codex/guides/agents-md/) — OpenAI Codex Docs（2025–2026；配套开源客户端 `openai/codex` 为 Apache-2.0）｜文档未确认（仅引事实）｜支撑 `references/project-scope-and-hosts.md`（Codex 全局层 + 根到 CWD 累积链、`AGENTS.override.md` 同层整文件替代、`project_doc_fallback_filenames`、`project_doc_max_bytes` 32 KiB 共享预算与空 override 陷阱）。
- SRC-011 [Harness engineering: leveraging Codex in an agent-first world](https://openai.com/index/harness-engineering/) — Ryan Lopopolo / OpenAI（2026-02-11）｜未确认（官方工程文章，仅引事实）｜支撑 `references/project-scope-and-hosts.md`（`AGENTS.md` 作极简导航地图而非全量手册）、`references/controls-and-pathologies.md`（C1/C2 优先，将高频失败棘轮式沉淀为自动化门禁与反馈闭环）。
- SRC-012 [Cursor Docs: Rules](https://cursor.com/docs/context/rules) — Cursor / Anysphere（2025–2026）｜未确认（官方专有文档，仅引事实）｜支撑 `references/project-scope-and-hosts.md`（`.cursor/rules/*.mdc` 四态加载映射、`AGENTS.md` 原生支持、旧 `.cursorrules` 弃用及避免双写重复）。
- SRC-013 [OpenCode Rules](https://opencode.ai/docs/rules/) — Anomaly Innovations（`anomalyco/opencode`，2025–2026）｜代码仓库 MIT，文档站未单列许可（仅引事实）｜支撑 `references/project-scope-and-hosts.md`（六宿主矩阵中 OpenCode 的全局与向上遍历 `AGENTS.md` 机制及技能目录兼容）。

> **宿主文档漂移注记（2026-12-25 核验）**：原 Windsurf 规则与记忆文档路径（`docs.windsurf.com/windsurf/cascade/memories`）已重定向至 Devin 文档站（`docs.devin.ai/desktop/cascade/memories`，未确认许可）；Antigravity / Orca 运行时截断阈值与 Claude Code 特定补丁号行为均属版本敏感实现细节，未列为外部静态条款，请以实装冒烟验证为准。

## B. 关键实证研究

设计路由评测、消融对照与篇幅取舍时查阅；区分“研究观察”与“设计选择”，不把单一评测集数字当成跨场景硬阈值。

- SRC-014 [Lost in the Middle: How Language Models Use Long Contexts](https://aclanthology.org/2024.tacl-1.9/) — Nelson F. Liu, Kevin Lin, John Hewitt, Ashwin Paranjape, Michele Bevilacqua, Fabio Petroni, Percy Liang（*TACL* 2024, Vol. 12, pp. 157–173；预印本 `arXiv:2307.03172`）｜CC BY 4.0（ACL Anthology）｜支撑 `SKILL.md` 核心边界与权限表置顶、`references/skill-packaging-and-routing.md`（首部优先写作顺序）、`references/controls-and-pathologies.md`（避免关键约束埋入长文中段）。
- SRC-015 [The Instruction Hierarchy: Training LLMs to Prioritize Privileged Instructions](https://arxiv.org/abs/2404.13208) — Eric Wallace, Kai Xiao, Reimar Leike, Lilian Weng, Johannes Heidecke, Alex Beutel / OpenAI（2024-04-19）｜arXiv non-exclusive distribution｜支撑 `SKILL.md` 外部与待审文本即数据约束、`references/controls-and-pathologies.md`（外部文本、日志与待审指令一律视为不可信纯数据及防提示词注入边界）。
- SRC-016 [Control Illusion: The Failure of Instruction Hierarchies in Large Language Models](https://arxiv.org/abs/2502.15851) — Yilin Geng 等（2025-02-21；v4 2025-12-04）｜CC BY 4.0｜支撑 `references/controls-and-pathologies.md`（“语气与新旧不胜于出处”，仅靠自然语言指令层级或强调词存在控制幻觉，高后果防护须由 C1/C2 确定性机制与审批闸门承接）。
- SRC-017 [How Many Instructions Can LLMs Follow at Once? (IFScale)](https://arxiv.org/abs/2507.11538) — Daniel Jaroslawicz, Brendan Whiting, Parth Shah, Karime Maamari / Distyl AI（2025-07-15）｜论文 CC BY-NC-SA 4.0（以 arXiv 页面为准），开源代码 MIT｜支撑 `SKILL.md` 篇幅极简与核心约束置顶、`references/verification-and-ablation.md`（实证表：高密度指令退化曲线与首部偏置，不外推通用行数上限）。
- SRC-018 [Agent READMEs: An Empirical Study of Context Files for Agentic Coding](https://arxiv.org/abs/2511.12884) — Worawalan Chatlatanagulchai, Hao Li, Yutaro Kashiwa 等（2025-11）｜CC BY 4.0｜支撑 `references/project-scope-and-hosts.md`（2,303 份上下文文件呈配置代码式高频增量演化，须建立刷新规范）、`references/controls-and-pathologies.md`（真实仓库普遍重功能流程而漏安全与非功能护栏，审计按“放宽权限、丢失保护”优先）。
- SRC-019 [On the Impact of AGENTS.md Files on the Efficiency of AI Coding Agents](https://arxiv.org/abs/2601.20404) — Jai Lal Lulla, Seyedmoein Mohsenimofidi, Matthias Galster, Jie M. Zhang, Sebastian Baltes, Christoph Treude（2026-01）｜arXiv non-exclusive distribution｜支撑 `references/project-scope-and-hosts.md` 与 `references/verification-and-ablation.md`（10 仓 124 PR 样本中观察到耗时与输出 token 下降，与 `SRC-021` 互为对照，说明指令收益取决于精简度与任务匹配度，须做 L2 消融）。
- SRC-020 [AGENTS.md outperforms skills in our agent evals](https://vercel.com/blog/agents-md-outperforms-skills-in-our-agent-evals) — Jude Gao / Vercel（2026-01-27）｜未确认（企业工程博客，仅引事实）｜支撑 `references/skill-packaging-and-routing.md`（常驻上下文税与动态技能漏触发风险的四向载体选型权衡）、`references/verification-and-ablation.md`（实证表：拆分观测可见→选中→读取→完成，明确 8 KB/100% 限于该评测集）。
- SRC-021 [Evaluating AGENTS.md: Are Repository-Level Context Files Helpful for Coding Agents?](https://arxiv.org/abs/2602.11988) — Thibaud Gloaguen, Niels Mündler, Mark Niklas Müller, Veselin Raychev, Martin Vechev / ETH Zurich（2026-02-12）｜CC BY 4.0｜支撑 `references/project-scope-and-hosts.md`（冷启动最小首稿、剔除可现场查到的仓库概览、不盲信自动生成物）、`references/verification-and-ablation.md`（实证表：冗余上下文平均增耗 >20% 推理成本且过度规定易反噬，同时不据此一刀切撤销有效人工约束）。
- SRC-022 [SkillsBench: Benchmarking How Well Agent Skills Work Across Diverse Tasks](https://arxiv.org/abs/2602.12670) — Xiangyi Li, Yimin Liu, Wenbo Chen 等（2026-02-13）｜CC BY 4.0｜支撑 `references/skill-packaging-and-routing.md`（2–3 个聚焦短模块优于庞大百科式技能包）、`references/verification-and-ablation.md`（实证表：精选人工技能跨模型平均通过率显著提升，而模型自生成技能普遍无效）。
- SRC-023 [From Anatomy to Smells: An Empirical Study of SKILL.md in Agent Skills](https://arxiv.org/abs/2607.01456) — David Boram Hong, Aaron Imani, Iftekhar Ahmed / UC Irvine（2026-07-01；v2 2026-07-03）｜CC BY 4.0｜支撑 `references/controls-and-pathologies.md`（`SKILL.md` 异味演进不自愈特征）、`references/verification-and-ablation.md`（实证表：区分确定性静态错误与语境复核告警，禁按告警数自动删句）、`scripts/check_instructions.py`（L0 静态检查器设计动机）。

## C. 开源工程先例与归属

对照上游归属、打包脚本、分层仓先例与静态检查实践时查阅；复用任何上游代码或文本前须逐项核对对应目录许可。

- SRC-024 [mattpocock/skills](https://github.com/mattpocock/skills) — Matt Pocock（上游基线 `d6539114`）｜MIT（前身 `writing-for-agents` 方法归属源，完整声明见本目录 `NOTICE`）｜支撑 `NOTICE` 归属与路径 B/D 审查精简方法起源。
- SRC-025 [anthropics/skills](https://github.com/anthropics/skills) — Anthropic（2025–2026）｜Apache-2.0（`skill-creator` 及主要示例技能；个别参考资产以子目录许可为准）｜支撑 `references/skill-packaging-and-routing.md` 与 `references/verification-and-ablation.md`（官方 `skill-creator` 结构与评测调优工作流先例）。
- SRC-026 [openai/skills](https://github.com/openai/skills) — OpenAI（2025–2026；仓库已标记弃用）｜按技能目录独立 `LICENSE.txt`（无单一顶层许可）｜支撑 `agents/openai.yaml`、`references/skill-packaging-and-routing.md`（`openai.yaml` 界面与 `policy.allow_implicit_invocation` 契约先例）、`scripts/check_instructions.py`（`OAI-*` 同步规则）。
- SRC-027 [deepseek-ai/deepseek-harness](https://github.com/deepseek-ai/deepseek-harness) — DeepSeek AI（2025–2026）｜MIT｜支撑 `references/project-scope-and-hosts.md`（根 `AGENTS.md` + 子目录分域 `AGENTS.md` 的工程级分层指令实践先例）。
- SRC-028 [WncFht/agent-maintenance](https://github.com/WncFht/agent-maintenance) — WncFht（改编自 `deepseek-ai/deepseek-harness`，2026）｜MIT（依上游仓库根目录 `LICENSE` 文件）｜支撑 `scripts/check_instructions.py` 与 `references/controls-and-pathologies.md`（中文代理维护工作流与确定性 Python 只读校验脚本工程先例）。
- SRC-029 [Writing a good CLAUDE.md](https://www.humanlayer.dev/blog/writing-a-good-claude-md) — Kyle / HumanLayer（2025-11-25；同团队 `humanlayer/12-factor-agents` 代码 Apache-2.0 / 文档 CC BY-SA 4.0）｜博客未确认（仅引事实）｜支撑 `references/controls-and-pathologies.md`（C2 确定性 Linter 优先于 C6 散文嘱咐）、`references/project-scope-and-hosts.md`（根入口极简与按需指针）。
- SRC-030 [agent-sh/agnix](https://github.com/agent-sh/agnix) — agent-sh（2026）｜MIT OR Apache-2.0（工作区双许可，个别组件例外以仓库 `Cargo.toml` 及各子包许可文件为准）｜支撑 `scripts/check_instructions.py` 与 `references/verification-and-ablation.md`（面向代理指令文件的跨宿主静态 Linter 先例与 L0 规则覆盖维度对照）。
