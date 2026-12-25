# 权威来源与工程先例

本技能为独立单技能包，原创正文、规则体系、零依赖静态检查脚本与离线测试依本目录 `LICENSE`（MIT）发布，上游前身方法归属与完整 MIT 声明见 `NOTICE`。链接所指作品保留各自权利。

按 `2026-12-25` 资料快照连续编号列出原始链接。未声明开放许可的官方网页与技术博客、CC BY-NC-SA 4.0（`SRC-029`、`SRC-031`）、arXiv 默认非独占分发预印本及含 GPL-3.0 仓库（`SRC-025`）均仅作客观事实与方法参考，未复制原文、模板或代码；宿主行为随版本演进，实证论文结论限于各自样本与实验设定。

## A. 官方规范与宿主机制

### 开放标准与基金会治理

- SRC-001 [Agent Skills Specification (Agentic AI Foundation / Linux Foundation, 2025–2026, Apache-2.0 / CC BY 4.0)](https://agentskills.io/specification)
- SRC-002 [agentskills/agentskills — skills-ref (Agentic AI Foundation, 2025–2026, Apache-2.0 / CC BY 4.0)](https://github.com/agentskills/agentskills/tree/main/skills-ref)
- SRC-003 [Agentic AI Foundation Announces Four New Projects: Agent Skills, Open Responses, OpenEnv, and OpenSandbox (AAIF, 2026-10-22, 未声明开放许可)](https://aaif.io/news/agentic-ai-foundation-announces-four-new-projects)
- SRC-004 [AGENTS.md Open Format (Agentic AI Foundation / Linux Foundation, 2025–2026, MIT)](https://agents.md/)

### Anthropic 官方文档与工程指南

- SRC-005 [Building effective AI agents (Anthropic, 2024-12-19, 未声明开放许可)](https://www.anthropic.com/research/building-effective-agents)
- SRC-006 [Effective context engineering for AI agents (Anthropic, 2025-09-29, 未声明开放许可)](https://www.anthropic.com/research/effective-context-engineering-for-ai-agents)
- SRC-007 [Equipping agents with Agent Skills (Barry Zhang, Keith Lazuka, Mahesh Murag / Anthropic, 2025-10-16, 未声明开放许可)](https://www.anthropic.com/research/equipping-agents-for-the-real-world-with-agent-skills)
- SRC-008 [Skill authoring best practices (Anthropic / Claude Platform Docs, 2025–2026, 未声明开放许可)](https://platform.claude.com/docs/en/agents-and-tools/agent-skills/best-practices)
- SRC-009 [Improving skill-creator: Test, measure, and refine Agent Skills (Anthropic / Claude Blog, 2026-03-03, 未声明开放许可)](https://claude.com/resources/articles/improving-skill-creator-test-measure-and-refine-agent-skills)
- SRC-010 [How Claude remembers your project (Anthropic / Claude Code Docs, 2025–2026, 未声明开放许可)](https://code.claude.com/docs/en/memory)
- SRC-011 [Extend Claude with skills (Anthropic / Claude Code Docs, 2025–2026, 未声明开放许可)](https://code.claude.com/docs/en/skills)
- SRC-012 [Hooks reference (Anthropic / Claude Code Docs, 2025–2026, 未声明开放许可)](https://code.claude.com/docs/en/hooks)
- SRC-013 [Configure permissions (Anthropic / Claude Code Docs, 2025–2026, 未声明开放许可)](https://code.claude.com/docs/en/permissions)

### OpenAI 官方规范与工程指南

- SRC-014 [Custom instructions with AGENTS.md (OpenAI / ChatGPT Learn, 2025–2026, 文档未声明开放许可，配套客户端 Apache-2.0)](https://learn.chatgpt.com/docs/agent-configuration/agents-md)
- SRC-015 [Build skills (OpenAI / ChatGPT Learn, 2025–2026, 未声明开放许可)](https://learn.chatgpt.com/docs/build-skills)
- SRC-016 [Harness engineering: leveraging Codex in an agent-first world (Ryan Lopopolo / OpenAI, 2026-02-11, 未声明开放许可)](https://openai.com/index/harness-engineering/)
- SRC-017 [OpenAI Model Spec (OpenAI, 2026-10-29, CC0-1.0)](https://model-spec.openai.com/)

### 多宿主生态官方规则与技能文档

- SRC-018 [Rules — Grok Build，原 Cursor Rules (SpaceXSI / Grok Build Docs, 2025–2026, 未声明开放许可)](https://docs.grok.com/build/agents-window/rules)
- SRC-019 [Devin Local Customizations，原 Windsurf Rules 迁移页 (Cognition / Devin Docs, 2025–2026, 未声明开放许可)](https://docs.devin.ai/desktop/devin-local/customizations)
- SRC-020 [Adding repository custom instructions for GitHub Copilot (GitHub Docs, 2025–2026, CC BY 4.0)](https://docs.github.com/en/copilot/how-tos/copilot-on-github/customize-copilot/add-custom-instructions/add-repository-instructions)
- SRC-021 [Provide context with GEMINI.md files (Google / Gemini CLI Docs, 2025–2026, Apache-2.0)](https://geminicli.com/docs/cli/gemini-md/)
- SRC-022 [OpenCode Instructions，原 OpenCode Rules (Anomaly Innovations, 2025–2026, 仓库 MIT，文档未单列许可)](https://opencode.ai/docs/instructions/)
- SRC-023 [Specifying coding conventions (Aider, 2024–2026, Apache-2.0)](https://aider.chat/docs/usage/conventions.html)
- SRC-024 [Cline Rules (Cline, 2025–2026, Apache-2.0)](https://docs.cline.bot/customization/cline-rules)
- SRC-025 [Agent Instructions (Zed Industries, 2025–2026, 客户端含 GPL-3.0 / Apache-2.0，仅作方法参考)](https://zed.dev/docs/ai/instructions)
- SRC-026 [Guidelines and memory (JetBrains Junie, 2025–2026, 未声明开放许可)](https://junie.jetbrains.com/docs/guidelines-and-memory.html)

## B. 关键实证研究

### 上下文长度与注意力退化

- SRC-027 [Lost in the Middle: How Language Models Use Long Contexts (Liu et al., TACL 2024 / arXiv:2307.03172, CC BY 4.0)](https://aclanthology.org/2024.tacl-1.9/)
- SRC-028 [RULER: What's the Real Context Size of Your Long-Context Language Models? (Hsieh et al. / NVIDIA, COLM 2024 / arXiv:2404.06654, CC BY 4.0)](https://arxiv.org/abs/2404.06654)
- SRC-029 [NoLiMa: Long-Context Evaluation Beyond Literal Matching (Modarressi et al., ICML 2025 / arXiv:2502.05167, CC BY-NC-SA 4.0，仅作方法参考)](https://arxiv.org/abs/2502.05167)
- SRC-030 [Context Rot: How Increasing Input Tokens Impacts LLM Performance (Hong, Troynikov & Huber / Chroma Research, 2025-07-14, 未声明开放许可)](https://research.trychroma.com/context-rot)

### 指令数量、组合与权威层级

- SRC-031 [How Many Instructions Can LLMs Follow at Once? — IFScale (Jaroslawicz et al. / Distyl AI, arXiv:2507.11538, CC BY-NC-SA 4.0，仅作方法参考)](https://arxiv.org/abs/2507.11538)
- SRC-032 [Instruction-Following Evaluation for Large Language Models — IFEval (Zhou et al. / Google Research, arXiv:2311.07911, CC BY 4.0)](https://arxiv.org/abs/2311.07911)
- SRC-033 [FollowBench: A Multi-level Fine-grained Constraints Following Benchmark for Large Language Models (Jiang et al., ACL 2024 / arXiv:2310.20410, CC BY 4.0)](https://aclanthology.org/2024.acl-long.257/)
- SRC-034 [Benchmarking Complex Instruction-Following with Multiple Constraints Composition — ComplexBench (Wen et al., NeurIPS 2024 / arXiv:2407.03978, arXiv non-exclusive)](https://arxiv.org/abs/2407.03978)
- SRC-035 [The Instruction Hierarchy: Training LLMs to Prioritize Privileged Instructions (Wallace et al. / OpenAI, arXiv:2404.13208, arXiv non-exclusive)](https://arxiv.org/abs/2404.13208)
- SRC-036 [Control Illusion: The Failure of Instruction Hierarchies in Large Language Models (Geng et al., AAAI 2026 / arXiv:2502.15851, CC BY 4.0)](https://arxiv.org/abs/2502.15851)

### 仓库上下文与 Agent Skills 专项实证

- SRC-037 [Evaluating AGENTS.md: Are Repository-Level Context Files Helpful for Coding Agents? (Gloaguen et al. / ETH Zurich, arXiv:2602.11988, CC BY 4.0)](https://arxiv.org/abs/2602.11988)
- SRC-038 [On the Impact of AGENTS.md Files on the Efficiency of AI Coding Agents (Lulla et al., arXiv:2601.20404, arXiv non-exclusive)](https://arxiv.org/abs/2601.20404)
- SRC-039 [Agent READMEs: An Empirical Study of Context Files for Agentic Coding (Chatlatanagulchai et al., arXiv:2511.12884, CC BY 4.0)](https://arxiv.org/abs/2511.12884)
- SRC-040 [SkillsBench: Benchmarking How Well Agent Skills Work Across Diverse Tasks (Li et al., arXiv:2602.12670, CC BY 4.0)](https://arxiv.org/abs/2602.12670)
- SRC-041 [From Anatomy to Smells: An Empirical Study of SKILL.md in Agent Skills (Hong, Imani & Ahmed / UC Irvine, arXiv:2607.01456, CC BY 4.0)](https://arxiv.org/abs/2607.01456)
- SRC-042 [Report: Progressive Disclosure of Agent Skills (Zhang et al. / Workday AI Research, arXiv:2609.35692, arXiv non-exclusive)](https://arxiv.org/abs/2609.35692)
- SRC-043 [AGENTS.md outperforms skills in our agent evals (Gao / Vercel, 2026-01-27, 未声明开放许可)](https://vercel.com/blog/agents-md-outperforms-skills-in-our-agent-evals)

### 提示词格式敏感性、防注入与编码代理基准

- SRC-044 [Quantifying Language Models' Sensitivity to Spurious Features in Prompt Design — FormatSpread (Sclar et al., ICLR 2024 / arXiv:2310.11324, CC BY 4.0)](https://arxiv.org/abs/2310.11324)
- SRC-045 [Not what you've signed up for: Compromising Real-World LLM-Integrated Applications with Indirect Prompt Injection (Greshake et al., ACM AISec 2023 / arXiv:2302.12173, arXiv non-exclusive)](https://arxiv.org/abs/2302.12173)
- SRC-046 [Benchmarking and Defending Against Indirect Prompt Injection Attacks on Large Language Models — BIPIA (Yi et al., KDD 2025 / arXiv:2312.14197, arXiv non-exclusive)](https://arxiv.org/abs/2312.14197)
- SRC-047 [StruQ: Defending Against Prompt Injection with Structured Queries (Chen et al. / UC Berkeley, USENIX Security 2025 / arXiv:2402.06363, arXiv non-exclusive)](https://arxiv.org/abs/2402.06363)
- SRC-048 [SecAlign: Defending Against Prompt Injection with Preference Optimization (Chen et al., ACM CCS 2025 / arXiv:2410.05451, CC BY 4.0)](https://arxiv.org/abs/2410.05451)
- SRC-049 [SWE-bench: Can Language Models Resolve Real-World GitHub Issues? (Jimenez et al., ICLR 2024 / arXiv:2310.06770, CC BY 4.0)](https://arxiv.org/abs/2310.06770)
- SRC-050 [SWE-agent: Agent-Computer Interfaces Enable Automated Software Engineering (Yang et al., NeurIPS 2024 / arXiv:2405.15793, CC BY 4.0)](https://arxiv.org/abs/2405.15793)

## C. 开源工程先例与归属

### 技能库与工程先例

- SRC-051 [mattpocock/skills (MIT，前身 writing-for-agents 归属见 NOTICE)](https://github.com/mattpocock/skills)
- SRC-052 [anthropics/skills (Apache-2.0，仅 skill-creator 及主要示例，子目录以各自许可为准)](https://github.com/anthropics/skills)
- SRC-053 [anthropics/claude-plugins-official (Apache-2.0，关注 claude-md-management)](https://github.com/anthropics/claude-plugins-official)
- SRC-054 [openai/skills (已弃用，按技能目录 LICENSE.txt，仅 skill-creator 等为 Apache-2.0)](https://github.com/openai/skills)
- SRC-055 [deepseek-ai/deepseek-harness (MIT)](https://github.com/deepseek-ai/deepseek-harness)
- SRC-056 [WncFht/agent-maintenance (MIT)](https://github.com/WncFht/agent-maintenance)
- SRC-057 [obra/superpowers (MIT)](https://github.com/obra/superpowers)
- SRC-058 [vercel-labs/skills (MIT)](https://github.com/vercel-labs/skills)
- SRC-059 [EveryInc/compound-engineering-plugin (MIT)](https://github.com/EveryInc/compound-engineering-plugin)
- SRC-060 [muratcankoylan/Agent-Skills-for-Context-Engineering (MIT)](https://github.com/muratcankoylan/Agent-Skills-for-Context-Engineering)

### 静态检查与行为评测

- SRC-061 [agent-sh/agnix (MIT OR Apache-2.0，跨宿主配置静态检查与 LSP)](https://github.com/agent-sh/agnix)
- SRC-062 [promptfoo/promptfoo (MIT，提示词与代理回归测试)](https://github.com/promptfoo/promptfoo)
- SRC-063 [UKGovernmentBEIS/inspect_ai (MIT，UK AISI 智能体任务评测框架)](https://github.com/UKGovernmentBEIS/inspect_ai)

### 工程文章与实践指南

- SRC-064 [Writing a good CLAUDE.md (Kyle / HumanLayer, 2025, 未声明开放许可)](https://www.humanlayer.dev/blog/writing-a-good-claude-md)
- SRC-065 [Never Run Claude /init (Matt Pocock, 2026, 未声明开放许可)](https://www.aihero.dev/never-run-claude-init)
- SRC-066 [A Complete Guide To AGENTS.md (Matt Pocock, 2026, 未声明开放许可)](https://www.aihero.dev/a-complete-guide-to-agents-md)
- SRC-067 [Context Engineering for Coding Agents (Birgitta Böckeler / Martin Fowler, 2026, 未声明开放许可)](https://martinfowler.com/articles/exploring-gen-ai/context-engineering-coding-agents.html)
- SRC-068 [The lethal trifecta for AI agents: private data, untrusted content, and external communication (Simon Willison, 2025, 未声明开放许可)](https://simonwillison.net/2025/Jun/16/the-lethal-trifecta/)
