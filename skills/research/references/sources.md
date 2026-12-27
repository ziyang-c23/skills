# 资料来源与先例

核验快照日期：`2026-12-27`；本目录全部链接均于快照日实测返回 HTTP 200。原创正文、参考文档、模板、门禁脚本与离线测试依 `` `LICENSE` ``（MIT）发布，上游 MIT 归属与全文见 `` `NOTICE` ``。
许可隔离红线：标注 `CC BY-NC*`、`CC BY-SA*`、版权保留或“仅作方法/标准参考”的外部来源保留各自权利，仅用于方法论依据与书目溯源，不复制其原文、核查表或例句至本 MIT 目录。

## A · 系统综述、证据综合与事实核查经典

- SRC-001 [The PRISMA 2020 Statement (Page et al., 2021, *PLOS Medicine*, CC BY 4.0)](https://journals.plos.org/plosmedicine/article?id=10.1371/journal.pmed.1003583) — 系统综述 27 项报告清单与筛选计数对账核心规范。
- SRC-002 [PRISMA 2020 Explanation and Elaboration (Page et al., 2020/2021, MetaArXiv/BMJ, CC BY 4.0)](https://osf.io/preprints/metaarxiv/gwdhk) — 逐项阐释 records/reports/studies 分账口径与偏倚披露范例。
- SRC-003 [PRISMA-S: Extension for Reporting Literature Searches (Rethlefsen et al., 2021, PMC7839230, CC BY 4.0)](https://pmc.ncbi.nlm.nih.gov/articles/PMC7839230/) — 规范文献检索接口、完整检索式、日期截止点与去重记录要素。
- SRC-004 [Cochrane Handbook for Systematic Reviews of Interventions v6.5 (Higgins et al., 2024, 版权保留仅作方法参考)](https://www.cochrane.org/authors/handbooks-and-manuals/handbook) — 系统综述检索、偏倚评估与证据综合方法手册。
- SRC-005 [GRADE Handbook for Grading Quality of Evidence (Schünemann et al., 2013, 仅作方法参考)](https://gdt.gradepro.org/app/handbook/handbook.html) — 按结局维度评定证据确定性与五大降级域的核心参考。
- SRC-006 [Oxford 2011 Levels of Evidence v2.1 (OCEBM Working Group, 2011, 仅作方法参考)](https://www.cebm.net/wp-content/uploads/2014/06/CEBM-Levels-of-Evidence-2.1.pdf) — 按问题类型分层匹配证据设计的参考框架。
- SRC-007 [Guidelines for Performing Systematic Literature Reviews in SE v2.3 (Kitchenham & Charters, 2007, 仅作方法参考)](https://legacyfileshare.elsevier.com/promis_misc/525444systematicreviewsguide.pdf) — 软件工程系统综述奠基指南，定义 PICOC 建模与质量核查。
- SRC-008 [SEGRESS: Software Engineering Guidelines for Reporting Secondary Studies Supplement (Kitchenham, Madeyski & Budgen, 2023, 期刊正文 CC BY 4.0 / 补材仅作方法参考)](https://madeyski.e-informatyka.pl/download/SEGRESS22supplement.pdf) — 适配软件工程定量综述、定性综合与映射研究的二次研究报告规范。
- SRC-009 [Guidelines for Snowballing in Systematic Literature Studies (Wohlin, 2014, EASE '14, 仅作方法参考)](https://www.wohlin.eu/ease14.pdf) — 跨社区种子集选取、双向滚雪球迭代与饱和停止规则。
- SRC-010 [PICO, PICOS and SPIDER: Specificity and Sensitivity Comparison (Methley et al., 2014, PMC4310146, CC BY 4.0)](https://pmc.ncbi.nlm.nih.gov/articles/PMC4310146/) — 比较定量 PICO/PICOS 与定性 SPIDER 检索框架的灵敏度与特异度权衡。
- SRC-011 [PRESS 2015 Checklist for Search Strategies (Karolinska Institutet Library, 转述 McGowan et al. 2016 CC BY-NC-ND 4.0，仅作方法参考)](https://kib.ki.se/en/search-evaluate/systematic-reviews/press-2015-checklist-search-strategies) — 电子检索策略六要素同行评议检查要点。
- SRC-012 [Guidelines for Including Grey Literature and Multivocal Literature Reviews in SE (Garousi, Felderer & Mäntylä, 2019 / arXiv:1707.02553, CC0 1.0)](https://arxiv.org/abs/1707.02553) — 灰色文献控制度与可检索性分级及多声部综述准则。
- SRC-013 [NISO RP-31-2021: Reproducibility Badging and Definitions (NISO, 2021, 仅作标准参考)](https://www.niso.org/publications/rp-31-2021-badging) — 确立与 ACM 协同的 Repeatability / Reproducibility / Replicability 三层定义。
- SRC-014 [Transparency and Openness Promotion (TOP) Guidelines (COS / Nosek et al., 2015–2025, CC BY 4.0)](https://www.cos.io/initiatives/top-guidelines) — 区分数据/代码托管与引用分级（L1–L3）以及独立计算复核实践（Verification Practices）的透明规范。
- SRC-015 [EQUATOR Network Reporting Guidelines Registry (EQUATOR Network, 仅作方法参考)](https://equator-network.org/) — 跨学科研究报告规范总索引库。
- SRC-016 [ICMJE Recommendations: Overlapping Publications and Preprints (ICMJE, 版权保留仅作方法参考)](https://www.icmje.org/recommendations/browse/publishing-and-editorial-issues/overlapping-publications.html) — 界定预印本、重复发表与正式版（VoR）引用边界。
- SRC-017 [Lateral Reading and the Nature of Expertise (Wineburg & McGrew, 2017/2019, CC BY-NC-ND 3.0 仅作方法参考)](https://purl.stanford.edu/yk133ht8603) — 实证确立跨站横向阅读优于站内精读的信源核查原则。
- SRC-018 [Civic Online Reasoning: Lateral Reading Curriculum (Digital Inquiry Group, 混合许可仅作方法参考)](https://cor.inquirygroup.org/) — 将横向阅读操作化为信源背景、证据支撑与外部评价三问框架。
- SRC-019 [Web Literacy for Student Fact-Checkers (Mike Caulfield, 2017, CC BY 4.0)](https://open.umn.edu/opentextbooks/textbooks/web-literacy-for-student-fact-checkers) — 开源事实核查实操教材与快速溯源路径。
- SRC-020 [SIFT: The Four Moves (Mike Caulfield, 2019, CC BY 4.0)](https://hapgood.us/2019/06/19/sift-the-four-moves/) — Stop / Investigate / Find better coverage / Trace 四步核查工作流。
- SRC-021 [Dismantling the Evaluation Framework: CRAAP Critique (Bull, MacMillan & Head, 2021, CC BY 4.0)](https://www.inthelibrarywiththeleadpipe.org/2021/dismantling-evaluation/) — 论证孤立站内打分表无法识别资助偏倚与伪装权威站点。
- SRC-022 [Psychology of Intelligence Analysis — ACH (Richards J. Heuer, Jr., 1999, 公有领域 17 U.S.C. § 105)](https://www.cia.gov/resources/csi/static/Psychology-of-Intelligence-Analysis.pdf) — 竞争假设分析（ACH）矩阵与判别性证伪方法。
- SRC-023 [Confirmation Bias: A Ubiquitous Phenomenon in Many Guises (Nickerson, 1998, 仅作方法参考)](https://pages.ucsd.edu/~mckenzie/nickersonConfirmationBias.pdf) — 确认偏误机制与反证检索理论依据。
- SRC-024 [IFCN Code of Principles — The Commitments (Poynter / IFCN, 版权保留仅作方法参考)](https://ifcncodeofprinciples.poynter.org/the-commitments) — 国际事实核查五项透明、公平与公开更正承诺。
- SRC-025 [Verification Handbook, 3rd Edition (Craig Silverman / EJC, 2020, 版权保留仅作方法参考)](https://datajournalism.com/read/handbook/verification-3) — 数字信源归属、协同放大识别与负面结论披露实务。

## B · LLM 检索/RAG、事实核验、Deep Research 与安全实证

- SRC-026 [FActScore: Fine-Grained Atomic Evaluation of Factual Precision (Min et al., EMNLP 2023, CC BY 4.0)](https://aclanthology.org/2023.emnlp-main.741/) — 确立长文本原子拆句与逐句事实精度核验范式。
- SRC-027 [ALCE: Enabling LLMs to Generate Text with Citations (Gao, Yen, Yu & Chen, EMNLP 2023, CC BY 4.0)](https://aclanthology.org/2023.emnlp-main.398/) — 量化生成式引用的精确率与召回率缺口。
- SRC-028 [Measuring Attribution in NLG Models — AIS (Rashkin et al., *CL* 2023, CC BY-NC-ND 4.0 仅作方法参考)](https://aclanthology.org/2023.cl-4.2/) — 界定段落级可归因性（Attributable to Identified Sources）操作定义。
- SRC-029 [Evaluating Verifiability in Generative Search Engines (Liu, Zhang & Liang, Findings of EMNLP 2023, CC BY 4.0)](https://aclanthology.org/2023.findings-emnlp.467/) — 实证揭示生成式搜索引擎中装饰性引用与句级不支持的高发率。
- SRC-030 [CiteME: Can Language Models Accurately Cite Scientific Claims? (Press et al., NeurIPS 2024, CC BY 4.0)](https://arxiv.org/abs/2407.12861) — 评测科学引文精准归属与误引综述（R03）的基准。
- SRC-031 [Fabrication and Errors in Bibliographic Citations Generated by ChatGPT (Walters & Wilder, 2023, *Sci. Rep.* / PMC10484980, CC BY 4.0)](https://pmc.ncbi.nlm.nih.gov/articles/PMC10484980/) — 实证记录半真引用与伪造 DOI/期刊名的典型形态（R01）。
- SRC-032 [SimpleQA: Measuring Short-Form Factuality in LLMs (Jason Wei et al., OpenAI, 2024, arXiv non-exclusive 1.0)](https://arxiv.org/abs/2411.04368) — 短事实核验与校准拒答基准（R05）。
- SRC-033 [BrowseComp: A Simple Yet Challenging Benchmark for Browsing Agents (Jason Wei et al., OpenAI, 2025, arXiv non-exclusive 1.0)](https://arxiv.org/abs/2504.12516) — 多跳深度检索代理抗浅层搜索基准（R04）。
- SRC-034 [Long-Form Factuality in LLMs — LongFact & SAFE (Jerry Wei et al., Google DeepMind, NeurIPS 2024, CC0 1.0)](https://arxiv.org/abs/2403.18802) — 长文原子事实分解与自动搜索核验框架（R06）。
- SRC-035 [The FACTS Grounding Leaderboard (Jacovi et al., Google DeepMind, 2025, CC BY 4.0)](https://arxiv.org/abs/2501.03200) — 长文档闭卷忠实度与无幻觉归因评测基准。
- SRC-036 [Why Language Models Hallucinate (Kalai, Nachum, Vempala & Zhang, OpenAI, 2025, CC BY 4.0)](https://arxiv.org/abs/2509.04664) — 论证二元盲猜激励诱发幻觉，支撑显式拒答契约。
- SRC-037 [Lost in the Middle: How Language Models Use Long Contexts (Liu et al., TACL 2024, CC BY 4.0)](https://aclanthology.org/2024.tacl-1.9/) — 实证长上下文中段信息衰减，指导首尾显著区组织证据（R07）。
- SRC-038 [The Power of Noise: Redefining Retrieval for RAG Systems (Cuconasu et al., SIGIR 2024, arXiv non-exclusive 1.0)](https://arxiv.org/abs/2401.14887) — 证明高相关无答案干扰文档会损害生成精度，要求检索后先去噪。
- SRC-039 [Self-RAG: Learning to Retrieve, Generate, and Critique through Self-Reflection (Asai et al., ICLR 2024, CC BY 4.0)](https://arxiv.org/abs/2310.11511) — 按需检索与生成后自检支持度的反思机制。
- SRC-040 [Corrective Retrieval Augmented Generation — CRAG (Yan et al., arXiv:2401.15884 [Preprint v3], 2024, arXiv non-exclusive 1.0)](https://arxiv.org/abs/2401.15884) — 检索结果质量三档分流与知识精炼去噪策略。
- SRC-041 [ReAct: Synergizing Reasoning and Acting in Language Models (Yao et al., ICLR 2023, CC BY 4.0)](https://arxiv.org/abs/2210.03629) — 交替推理与外部检索以阻断多跳错误累积。
- SRC-042 [Tug-of-War Between Knowledge: Knowledge Conflicts in RALMs (Jin et al., LREC-COLING 2024, CC BY 4.0)](https://arxiv.org/abs/2402.14409) — 揭示检索多数偏倚（R08）与参数知识冲突规律。
- SRC-043 [DRAGged into Conflicts: Conflicting Sources in Search-Augmented LLMs (Cattan et al., 2025, CC BY 4.0)](https://arxiv.org/abs/2506.08500) — 评测多来源冲突下保留分歧与忠实归因的能力。
- SRC-044 [How We Built Our Multi-Agent Research System (Anthropic, 2025-06-13, 仅作方法参考)](https://www.anthropic.com/research/multi-agent-research-system) — 多代理调研的独立上下文压缩回流、独立引用复核与成本门限实证。
- SRC-045 [Effective Context Engineering for AI Agents (Anthropic, 2025-09-29, 仅作方法参考)](https://www.anthropic.com/research/effective-context-engineering-for-ai-agents) — 维持最小高信噪比上下文与渐进披露的工程原则。
- SRC-046 [Deep research System Card (OpenAI, 2025-02-25, 仅作方法参考)](https://openai.com/index/deep-research-system-card/) — 深度调研代理的能力边界、错误形态与安全评估框架。
- SRC-047 [GAIA: A Benchmark for General AI Assistants (Mialon et al., ICLR 2024 / arXiv:2311.12983, arXiv non-exclusive 1.0)](https://arxiv.org/abs/2311.12983) — 真实多步骤网络检索与工具协同评测基准。
- SRC-048 [DeepResearch Bench (Du et al., 2025, CC BY 4.0)](https://arxiv.org/abs/2506.11763) — 端到端深度调研报告综合质量与引用准确度评测。
- SRC-049 [Humanity's Last Exam (Phan et al., CAIS / Scale AI, 2025 / *Nature* 2026, arXiv CC BY 4.0)](https://arxiv.org/abs/2501.14249) — 专家级抗饱和专业推理与精确边界核查基准。
- SRC-050 [Not What You've Signed Up For: Indirect Prompt Injection (Greshake et al., ACM AISec 2023, arXiv non-exclusive 1.0)](https://arxiv.org/abs/2302.12173) — 奠定外部检索内容诱发间接提示词注入的威胁模型（R11）。
- SRC-051 [OWASP Top 10 for LLM Applications 2025 (OWASP GenAI Security Project, CC BY-SA 4.0 仅作威胁书目参照)](https://genai.owasp.org/resource/owasp-top-10-for-llm-applications-2025/) — 系统归类 LLM 应用提示注入、敏感信息泄露与过度代理风险。
- SRC-052 [InjecAgent: Benchmarking Indirect Prompt Injections in Tool-Integrated Agents (Zhan et al., Findings of ACL 2024, CC BY 4.0)](https://aclanthology.org/2024.findings-acl.624/) — 实证量化工具调用代理在检索数据注入下的失陷风险。
- SRC-053 [AgentDojo: Dynamic Environment for Prompt Injection Attacks and Defenses (Debenedetti et al., NeurIPS 2024, arXiv non-exclusive 1.0)](https://arxiv.org/abs/2406.13352) — 动态评测代理工具链的自适应注入攻击与最小权限防御。
- SRC-054 [The Instruction Hierarchy: Training LLMs to Prioritize Privileged Instructions (Wallace et al., OpenAI, 2024, arXiv non-exclusive 1.0)](https://arxiv.org/abs/2404.13208) — 确立系统/用户指令高于外部不可信数据载荷的特权分层原则。

## C · 学术元数据基础设施与出版状态核查

- SRC-055 [DOI Handbook — ISO 26324 (International DOI Foundation, CC BY 4.0)](https://www.doi.org/the-identifier/resources/handbook/) — DOI 持久标识符语法、解析架构与元数据内核标准。
- SRC-056 [Crossref Crossmark Service (Crossref, CC BY 4.0)](https://www.crossref.org/services/crossmark/) — 出版后勘误、撤稿与关注声明标准查询入口。
- SRC-057 [Crossref REST API & Polite Pool Documentation (Crossref, CC BY 4.0)](https://www.crossref.org/documentation/retrieve-metadata/rest-api/) — Crossref 题录、礼貌池速率与 `updated-by`/`relation` 字段接口规范。
- SRC-058 [OpenAlex: A Fully-Open Index of Scholarly Works (Priem, Piwowar & Orr, 2022, arXiv:2205.01833, CC0 1.0)](https://arxiv.org/abs/2205.01833) — 开放学术实体消歧、引文图谱与 `is_retracted` 架构论文。
- SRC-059 [The Semantic Scholar Open Data Platform (Kinney et al., 2023, arXiv:2301.10140, CC BY 4.0)](https://arxiv.org/abs/2301.10140) — S2AG 文献聚类去重、引文意图与全文结构化抽取机制。
- SRC-060 [arXiv Versioning & Replacement Policy (Cornell / arXiv, 仅作方法参考)](https://info.arxiv.org/help/replace.html) — 界定 arXiv 预印本版本永久留痕、替换频率限制与撤回规范。
- SRC-061 [Crossref & Retraction Watch Open Retraction Data (`crossref/retraction-watch-data`, 仅作数据源参考)](https://gitlab.com/crossref/retraction-watch-data) — 工作日更新的全球开放撤稿数据集与原因词表。
- SRC-062 [PubPeer Browser Extensions (`PubPeerFoundation/PubPeerBrowserExtensions`, MIT)](https://github.com/PubPeerFoundation/PubPeerBrowserExtensions) — 出版后同行评议异常预警与正式撤稿前的社区线索入口。

## D · 工程证据标准、网页归档与上游先例

- SRC-063 [RFC 8174: Ambiguity of Uppercase vs Lowercase in RFC 2119 Key Words (IETF, 2017, BCP 78 仅作标准参考)](https://www.rfc-editor.org/rfc/rfc8174.txt) — 核对技术规范中强制与可选关键词的精确约束效力。
- SRC-064 [Semantic Versioning 2.0.0 (SemVer, CC BY 3.0)](https://semver.org/spec/v2.0.0.html) — 核验公开 API 兼容承诺、破坏性变更与预发布版本规则。
- SRC-065 [SPDX License List (Linux Foundation / SPDX, 版权保留仅作标准参考)](https://spdx.org/licenses/) — 标准化核对开源许可标识符、双许可与例外条款。
- SRC-066 [OpenSSF Scorecard Checks (OpenSSF, Apache-2.0)](https://raw.githubusercontent.com/ossf/scorecard/main/docs/checks.md) — 逐项核查开源供应链维护、安全响应与缺失值说明。
- SRC-067 [CHAOSS: Time to First Response (CHAOSS Working Group Common, MIT)](https://raw.githubusercontent.com/chaoss/wg-common/main/focus-areas/time/time-to-first-response.md) — 规范开源项目维护响应度的时间窗口与机器人过滤口径。
- SRC-068 [Google Open Source Insights — deps.dev API v3 (Google, 仓库 Apache-2.0 / 接口文档仅作参考)](https://docs.deps.dev/api/v3/) — 从锁文件追溯包版本、传递依赖图与上游许可字段。
- SRC-069 [GitHub Advisory Database (`github/advisory-database`, CC BY 4.0)](https://raw.githubusercontent.com/github/advisory-database/main/README.md) — 区分已审阅安全通告、CVE/GHSA 别名与受影响版本区间。
- SRC-070 [OSV.dev Open Source Vulnerabilities (Google / OSV, 代码 Apache-2.0 / 记录按上游核查)](https://osv.dev/) — 按生态、包名与精确版本核对上游漏洞公告与修复版本。
- SRC-071 [Internet Archive Wayback Machine Web Extension (`internetarchive/wayback-machine-webextension`, AGPL-3.0 仅作方法参考)](https://raw.githubusercontent.com/internetarchive/wayback-machine-webextension/master/README.md) — 核对网页历史快照抓取时间与原页变更边界（不引入代码）。
- SRC-072 [RFC 7089: HTTP Framework for Time-Based Access to Resource States — Memento (IETF, 2013, BCP 78 仅作协议参考)](https://www.rfc-editor.org/rfc/rfc7089.txt) — 区分原资源发布时间与历史快照捕获时间。
- SRC-073 [IETF RFC 9309: Robots Exclusion Protocol (IETF, 2022, BCP 78 / 抽取代码 BSD 仅作标准参考)](https://datatracker.ietf.org/doc/html/rfc9309) — 自动化网页抓取前的站点抓取权限核对基准。
- SRC-074 [Matt Pocock Research Skill (`mattpocock/skills@d653911`, MIT)](https://raw.githubusercontent.com/mattpocock/skills/d65391149dbb5fe76478e76fa8d5122b2aa5a70e/skills/engineering/research/SKILL.md) — 本技能前身规范固定提交快照，完整归属见 `` `NOTICE` ``。
