# 来源与许可目录

本技能为 100% 独立的单技能包。原创整合正文、参考文档、模板、`scripts/notes_guard.py` v2 与离线测试套件依根目录 `LICENSE`（MIT）发布；直接改编的两项 MIT 上游完整版权与许可全文保留于根目录 `NOTICE`。各外部链接指向的原作品保留其各自权利。

- **在线核验快照日期**：`2026-12-25`（UTC）。引用具体条款或外部规范前请复核目标页面最新修订与许可说明。
- **许可与复用红线**：除 `SRC-001`、`SRC-002`（MIT 上游改编，已在根目录 `NOTICE` 署名）外，其余条目均仅作方法论、术语定义或 CLI 参数规格参考，**未复制原文、模板或代码**；“未见开放许可”或“版权归出版方/厂商”均表示未核得再分发授权；付费墙论文与纸质出版物仅核验 DOI、书目或索引记录，未在线复核全文，均已显式标明。

## 一、直接改编上游（MIT，完整版权见根目录 `NOTICE`）

以下两项为本技能的直接 MIT 改编来源；查阅本技能原始演进脉络或核对再分发归属时读取。

- `SRC-001` [WncFht/agent-maintenance（DeepSeek，commit `527af880f6feb0e352cae42b2c7601dc443b2b70`，2026）](https://github.com/WncFht/agent-maintenance) — **MIT**（Copyright 2026 DeepSeek）｜直接上游（`maintain-decision-notes`、`decision-notes.md`、`archived/AGENTS.md`、`scripts/notes_guard.py` v1）：支撑 `SKILL.md`、`references/lifecycle-and-archiving.md`、`assets/note-proposed.md`、`assets/note-implemented.md`、`assets/archived-agents.md`、`scripts/notes_guard.py` 的四态生命周期、查重取代、逐项验收转正与内容外分、功能移除、时空写作、五步安全封存、冻结历史不变量与追加式 SHA-256 封存机制；v2 重构并加固参数注入、基线目录防篡改与跨模式校验，移除与决策记录无关的文档字数预算逻辑。
- `SRC-002` [mattpocock/skills（Matt Pocock，commit `d65391149dbb5fe76478e76fa8d5122b2aa5a70e`，2026）](https://github.com/mattpocock/skills) — **MIT**（Copyright 2026 Matt Pocock）｜直接上游（`skills/engineering/domain-modeling`：`SKILL.md`、`ADR-FORMAT.md`、`GLOSSARY-FORMAT.md`）：支撑 `SKILL.md`、`references/admission-and-tiers.md`、`references/glossary-and-notation.md`、`assets/adr-minimal.md`、`assets/glossary-minimal.md` 的入库三门槛合取、7 类典型达标决策、1–3 句极简 ADR 格式、四项主动术语建模动作与极简 `GLOSSARY.md`/`GLOSSARY-MAP.md` 规范；本技能将其改造为零默认税可选分支并扩展至科研符号表。

## 二、ADR 与架构决策经典规范及学术奠基

查阅轻量 ADR 起源、MADR 可选结构、Y-Statement 权衡表达、反稻草人理由与四态演进模型出处时读取。

- `SRC-003` [Documenting Architecture Decisions（Michael Nygard，Cognitect Blog，2011-11-15）](https://www.cognitect.com/blog/2011/11/15/documenting-architecture-decisions) — **CC0-1.0**（页面显式声明；仅作方法参考）｜支撑 `SKILL.md`、`references/admission-and-tiers.md`、`references/lifecycle-and-archiving.md`、`assets/adr-minimal.md` 的轻量 ADR 默认路由、`NNNN-slug.md` 命名惯例、不可变决策日志原则与 Context/Decision/Consequences 最小核心。
- `SRC-004` [MADR — Markdown Architectural Decision Records v4.0.0（Oliver Kopp et al.，2024-09-17）](https://adr.github.io/madr/) — **MIT OR CC0-1.0**（上游 `adr/madr` 仓库 `LICENSE` 核验；仅作方法与结构参考）｜支撑 `SKILL.md`、`references/admission-and-tiers.md`、`references/lifecycle-and-archiving.md`、`assets/adr-minimal.md`、`scripts/notes_guard.py` 的可选 YAML frontmatter（`status`、`archived`）、渐进式可选章节（`Considered Options`、`Consequences`）与按需裁剪反打卡机制。
- `SRC-005` [Architectural Decision Records GitHub Organization（`adr.github.io`）](https://adr.github.io/) — **MIT**（上游 `adr/adr.github.io` 仓库核验；仅作方法参考）｜支撑 `SKILL.md`、`references/admission-and-tiers.md`、`scripts/notes_guard.py` 的根下标准 ADR 目录探测约定（`docs/adr/`、`docs/decisions/`、`decisions/`）与社区多态状态词表兼容性。
- `SRC-006` [Architectural Decisions — The Making Of（Olaf Zimmermann，2020-04-27）](https://ozimmer.ch/practices/2020/04/27/ArchitectureDecisionMaking.html) — **Copyright Olaf Zimmermann（All rights reserved，未见开放许可；仅作方法参考）**｜支撑 `references/admission-and-tiers.md`（§三）与 `assets/adr-minimal.md` 的 Y-Statements 极简表达与“良性 vs. 劣质理由（Good and Bad Justifications）”判准，奠定真实备选三问门禁与反稻草人规则。
- `SRC-007` [Design Practice Repository — Architectural Decision Capturing（Olaf Zimmermann / socadk，2020–2024）](https://socadk.github.io/design-practice-repository/activities/DPR-ArchitecturalDecisionCapturing.html) — **CC-BY-4.0**（上游 `socadk/design-practice-repository` 仓库 `LICENSE` 核验；仅作方法参考，未复制模板原文）｜支撑 `references/admission-and-tiers.md`（§二–§三）与 `assets/adr-minimal.md` 的投入产出权衡（When to Use / When not to Use）、Y-Statement 六段权衡结构与反官僚书写陷阱清单。
- `SRC-008` [Architectural Decision Guidance Across Projects（Olaf Zimmermann, Lukas Wegmann, Heiko Koziolek & Tobias Goldschmidt，WICSA 2015，IEEE）](https://doi.org/10.1109/WICSA.2015.29) — **Copyright IEEE（DOI 与书目元数据已核验，付费全文未在线复核；仅作方法参考）**｜支撑 `references/admission-and-tiers.md`（§一–§二）的问题空间与解空间分离及跨周期决策指导复用理念。
- `SRC-009` [Architecture Decisions: Demystifying Architecture（Jeff Tyree & Art Akerman，*IEEE Software* 22(2)，pp. 19–27，2005）](https://doi.org/10.1109/MS.2005.27) — **Copyright IEEE（DOI 与书目元数据已核验，付费全文未在线复核；仅作方法参考）**｜支撑 `references/admission-and-tiers.md`（§二）与 `references/lifecycle-and-archiving.md`（§二）的显式架构前提、约束条件、备选立场、论证依据与下游影响记录模型。
- `SRC-010` [An Ontology of Architectural Design Decisions in Software-Intensive Systems（Philippe Kruchten，2nd Groningen Workshop on SVM，pp. 54–61，2004）](https://api.semanticscholar.org/CorpusID:1529640) — **版权归作者（未见开放许可；书目与 Semantic Scholar 记录已核验，原会议 PDF 未在线复核；仅作方法参考）**｜支撑 `SKILL.md` 与 `references/lifecycle-and-archiving.md`（§一、§三–§四）的架构决策生命周期状态图、取代/约束/互斥关系及“被拒方案从未生效”语义边界。
- `SRC-011` [Lightweight Architecture Decision Records（Thoughtworks Technology Radar，Adopt，May 2018–）](https://www.thoughtworks.com/radar/techniques/lightweight-architecture-decision-records) — **Copyright Thoughtworks（未见开放许可；仅作方法参考）**｜支撑 `SKILL.md` 与 `references/admission-and-tiers.md`（§一、§三）的轻量 ADR 随源码入版本控制（Docs-as-Code）与演化式架构低摩擦留痕原则。

## 三、云厂商与工业界 ADR 工程实践指南

查阅团队共治决策日志、存量仓库渐进纳管及 ADR 与常规当前文档职责分流的工业界参考时读取。

- `SRC-012` [Architectural decision record process（AWS Prescriptive Guidance）](https://docs.aws.amazon.com/prescriptive-guidance/latest/architectural-decision-records/adr-process.html) — **Copyright AWS（All rights reserved；仅作方法参考）**｜支撑 `SKILL.md`、`references/admission-and-tiers.md`（§二）、`references/lifecycle-and-archiving.md`（§一、§五）的不可变决策日志共治、防范“无理由拍板导致反复重议”反模式及以 `Superseded` 取代而非抹除历史。
- `SRC-013` [Maintain an architecture decision record (ADR)（Microsoft Azure Well-Architected Framework，2026-04-13 更新）](https://learn.microsoft.com/en-us/azure/well-architected/architect-role/architecture-decision-record) — **Microsoft Learn 使用条款（公开页面未显式声明 CC 许可；仅作方法参考）**｜支撑 `SKILL.md`、`references/admission-and-tiers.md`（§一）、`references/lifecycle-and-archiving.md`（§一、§四）的追加式决策日志、存量仓库渐进纳管与显式记录前提不确定性及重审触发条件。
- `SRC-014` [Architecture decision records overview（Google Cloud Architecture Center，2024-08-16 更新）](https://docs.cloud.google.com/architecture/architecture-decision-records) — **CC-BY-4.0（文档）/ Apache-2.0（代码示例）**（页面核验；仅作方法参考）｜支撑 `SKILL.md`、`references/admission-and-tiers.md`（§一–§二）、`references/lifecycle-and-archiving.md`（§二）的 Markdown ADR 同仓演进、聚焦驱动约束/真实选项/最终决定与权衡后果，以及 ADR 与常规当前参考文档职责分流。

## 四、领域统一语言与限界上下文（可选术语轨）

查阅术语表入表门槛、禁用近义词漂移与跨作用域合法同形词隔离的理论出处时读取。

- `SRC-015` Eric Evans, *Domain-Driven Design: Tackling Complexity in the Heart of Software*（Addison-Wesley，2003，ISBN `0-321-12521-5` / `978-0-321-12521-7`） — **Copyright Pearson / Addison-Wesley（印刷专著仅核验书目元数据，无公开全文链接；仅作概念溯源）**｜支撑 `SKILL.md`、`references/glossary-and-notation.md`、`assets/glossary-minimal.md` 的通用语言（Ubiquitous Language）与限界上下文（Bounded Context）核心理论。
- `SRC-016` [Domain-Driven Design Reference: Definitions and Pattern Summaries（Eric Evans，Domain Language，2015）](https://www.domainlanguage.com/ddd/reference/) — **CC-BY-4.0**（页面核验；仅作方法参考，未复制正文）｜支撑 `references/glossary-and-notation.md`（§二–§五）与 `assets/glossary-minimal.md` 的通用语言、限界上下文与上下文映射（Context Mapping）精炼定义及跨作用域接口边界表达。
- `SRC-017` [Ubiquitous Language（Martin Fowler，2006-10-31）](https://martinfowler.com/bliki/UbiquitousLanguage.html) — **Copyright Martin Fowler（未见开放许可；仅作方法参考）**｜支撑 `references/glossary-and-notation.md`（§二–§三）的统一代码、文档与讨论口径、收敛近义词（`_Avoid_`）及代码/正文双向核验。
- `SRC-018` [Bounded Context（Martin Fowler，2014-01-15）](https://martinfowler.com/bliki/BoundedContext.html) — **Copyright Martin Fowler（未见开放许可；仅作方法参考）**｜支撑 `references/glossary-and-notation.md`（§一、§二、§四）与 `assets/glossary-minimal.md` 的跨作用域合法同形词（Intentional Homonyms）保护与 `GLOSSARY-MAP.md` 索引规范。

## 五、确定性校验脚本与受保护 CI 基线安全规范

查阅 `scripts/notes_guard.py` 的原子落盘、防软链遍历与受保护 CI 基线隔离依据时读取。

- `SRC-019` [Python 3 Standard Library Documentation — `os`（Python Software Foundation）](https://docs.python.org/3/library/os.html) — **PSF-2.0（文档与标准库）/ 0BSD（文档示例）**（Python 官方文档核验；仅作原子写与目录安全遍历参考）｜支撑 `SKILL.md`、`references/lifecycle-and-archiving.md`（§五）、`assets/archived-agents.md`、`scripts/notes_guard.py` 的 `os.replace()` 原子替换、`os.fsync()` 落盘同步与 `os.scandir(follow_symlinks=False)` 防软链遍历机制。
- `SRC-020` [Secure use reference for GitHub Actions（GitHub Docs）](https://docs.github.com/en/actions/reference/security/secure-use) — **CC-BY-4.0（文档）/ MIT（代码）**（`github/docs` 仓库核验；仅作安全参考）｜支撑 `SKILL.md`、`references/lifecycle-and-archiving.md`（§七）、`assets/archived-agents.md`、`scripts/notes_guard.py` 的受保护 CI 信任边界隔离——禁止采信 PR 内自选 `--base`、禁止 CI 自动 `--seal`、显式逐一指定每个受保护目录。

## 六、规则—来源速查矩阵

| 本技能文档 / 构件 | 核心决策法则与工程机制 | 对应来源编号 |
|---|---|---|
| `SKILL.md` | 双档路由、三门槛合取、时空写作、四态工作流、受保护 CI 与术语零默认税 | `SRC-001`–`SRC-005`, `SRC-010`–`SRC-015`, `SRC-019`–`SRC-020` |
| `references/admission-and-tiers.md` | 布局探测、双档升档、30 秒准入判定、真实备选三问门禁、反机械清理红线 | `SRC-002`–`SRC-009`, `SRC-011`–`SRC-014` |
| `references/lifecycle-and-archiving.md` | 查重取代、转正外分、功能移除、拒绝重审、时空锚定、五步封存与可信 `--base` | `SRC-001`, `SRC-003`–`SRC-004`, `SRC-009`–`SRC-010`, `SRC-012`–`SRC-014`, `SRC-019`–`SRC-020` |
| `references/glossary-and-notation.md` | 路径无关探测、入表三门槛、反过矫五红线、主动建模四动作、同形词隔离 | `SRC-002`, `SRC-015`–`SRC-018` |
| `assets/*` | 轻量 ADR、四态提案/已实施、冻结声明与术语表最小脚手架 | `SRC-001`–`SRC-004`, `SRC-006`–`SRC-007`, `SRC-015`–`SRC-016`, `SRC-018`–`SRC-020` |
| `scripts/notes_guard.py` | 双模结构校验、原子落盘与防软链遍历、追加式 SHA-256 封存、防候选树劫持基线目录 | `SRC-001`, `SRC-004`–`SRC-005`, `SRC-019`–`SRC-020` |

## 七、外部工具 CLI 规格查阅说明与许可排除记录

为保持单技能 MIT 许可与正式来源目录（`SRC-001`–`SRC-020`）零 GPL、零非商业（NC）污染，以下资源均**未纳入正式吸收目录**，本技能零复制其任何正文、模板或代码：

- **外部 CLI 参数规格查阅（零复制）**：`git-rev-parse`（`https://git-scm.com/docs/git-rev-parse`，上游 Git 为 **GPL-2.0-only**）——`scripts/notes_guard.py` 与受保护 CI 命令仅按 Git 命令行接口规格调用 `--end-of-options`、`--verify` 与 `^{commit}` 校验提交对象，未吸收或复制任何文档原文与代码。
- **明确排除的社区项目**：
  - `npryce/adr-tools`（`https://github.com/npryce/adr-tools`）：上游 `LICENSE.txt` 为 **GPL-3.0-or-later**，排除吸收与代码/模板复用。
  - `joelparkerhenderson/architecture-decision-record`（`https://github.com/joelparkerhenderson/architecture-decision-record`）：原创正文与模板采用 **CC-BY-NC-SA-4.0 / OGL-UK-3.0** 且混含多源许可模板，排除吸收与正文/模板复用。
