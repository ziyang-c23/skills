# 来源与许可目录

本技能为独立单技能包。原创正文、参考文档、模板、`scripts/notes_guard.py` v2 与离线测试套件依根目录 `LICENSE`（MIT）发布；直接改编的两项 MIT 上游（`SRC-001`、`SRC-002`）完整版权与许可全文保留于根目录 `NOTICE`。各外链作品保留其各自权利。

在线核验快照为 `2026-12-25`（UTC）。除 `SRC-001`、`SRC-002` 外，其余条目均仅作方法论、术语规范与工程边界参考，未复制原文、模板或代码；未见开放许可、版权归出版方/厂商、付费标准与印刷专著条目均已明示边界。`npryce/adr-tools`（GPL-3.0-or-later）、`joelparkerhenderson/architecture-decision-record`（CC-BY-NC-SA-4.0）及 `git-rev-parse` 手册页（GPL-2.0-only）不纳入正式目录，零复制其任何正文、模板或代码。

## 直接改编上游与归档先例

- `SRC-001` [WncFht/agent-maintenance（DeepSeek，commit `527af880f6feb0e352cae42b2c7601dc443b2b70`，2026，MIT，直接改编）](https://github.com/WncFht/agent-maintenance)
- `SRC-002` [mattpocock/skills — domain-modeling（Matt Pocock，commit `d65391149dbb5fe76478e76fa8d5122b2aa5a70e`，2026，MIT，直接改编）](https://github.com/mattpocock/skills)
- `SRC-003` [deepseek-ai/deepseek-harness — dsh-archive-agent-notes（DeepSeek，2026，MIT，归档先例）](https://github.com/deepseek-ai/deepseek-harness/blob/master/.agents/skills/dsh-archive-agent-notes/SKILL.md)

## ADR 奠基与标准格式

- `SRC-004` [Documenting Architecture Decisions（Michael Nygard，Cognitect Blog，2011，CC0-1.0）](https://www.cognitect.com/blog/2011/11/15/documenting-architecture-decisions)
- `SRC-005` [MADR — Markdown Architectural Decision Records v4.0.0（Oliver Kopp et al.，2024，MIT OR CC0-1.0）](https://adr.github.io/madr/)
- `SRC-006` [Architectural Decision Records GitHub Organization（adr.github.io，2017–，MIT）](https://adr.github.io/)
- `SRC-007` [Markdown Architectural Decision Records: Format and Tool Support（Oliver Kopp, Anita Armbruster & Olaf Zimmermann，ZEUS 2018，CEUR-WS Vol-2072，仅作方法参考）](https://ceur-ws.org/Vol-2072/paper9.pdf)
- `SRC-008` [Architectural Decisions — The Making Of（Olaf Zimmermann，2020，未见开放许可，仅作方法参考）](https://ozimmer.ch/practices/2020/04/27/ArchitectureDecisionMaking.html)
- `SRC-009` [Design Practice Repository: Architectural Decision Capturing（Olaf Zimmermann / socadk，2020–2024，CC-BY-4.0）](https://socadk.github.io/design-practice-repository/activities/DPR-ArchitecturalDecisionCapturing.html)
- `SRC-010` [Lightweight Architecture Decision Records（Thoughtworks Technology Radar，Adopt，2018–，未见开放许可，仅作方法参考）](https://www.thoughtworks.com/radar/techniques/lightweight-architecture-decision-records)
- `SRC-011` A Pattern Language: Towns, Buildings, Construction（Christopher Alexander, Sara Ishikawa, Murray Silverstein et al.，Oxford University Press，1977，ISBN `978-0-19-501919-3`，印刷专著仅核书目元数据）

## 架构决策学术经典与国际标准

- `SRC-012` [ISO/IEC/IEEE 42010:2022 — Software, systems and enterprise — Architecture description（2nd ed.，2022，付费标准仅核 DOI 与书目元数据）](https://doi.org/10.1109/IEEESTD.2022.9938446)
- `SRC-013` [An Ontology of Architectural Design Decisions in Software-Intensive Systems（Philippe Kruchten，2nd Groningen Workshop on SVM，2004，仅核 Semantic Scholar 书目记录）](https://api.semanticscholar.org/CorpusID:1529640)
- `SRC-014` [Architecture Decisions: Demystifying Architecture（Jeff Tyree & Art Akerman，IEEE Software 22(2)，2005，付费论文仅核 DOI 与书目元数据）](https://doi.org/10.1109/MS.2005.27)
- `SRC-015` [Software Architecture as a Set of Architectural Design Decisions（Anton Jansen & Jan Bosch，5th WICSA，2005，付费论文仅核 DOI 与书目元数据）](https://doi.org/10.1109/WICSA.2005.61)
- `SRC-016` [The Decision View's Role in Software Architecture Practice（Philippe Kruchten, Rafael Capilla & Juan Carlos Dueñas，IEEE Software 26(2)，2009，付费论文仅核 DOI 与书目元数据）](https://doi.org/10.1109/MS.2009.52)
- `SRC-017` [Sustainable Architectural Design Decisions（Uwe Zdun, Rafael Capilla, Huy Tran & Olaf Zimmermann，IEEE Software 30(6)，2013，付费论文仅核 DOI 与书目元数据）](https://doi.org/10.1109/MS.2013.97)
- `SRC-018` [Architectural Decision Guidance Across Projects（Olaf Zimmermann, Lukas Wegmann, Heiko Koziolek & Thomas Goldschmidt，12th WICSA，2015，付费论文仅核 DOI 与书目元数据）](https://doi.org/10.1109/WICSA.2015.29)
- `SRC-019` [10 Years of Software Architecture Knowledge Management: Practice and Future（Rafael Capilla, Anton Jansen, Antony Tang, Paris Avgeriou & Muhammad Ali Babar，JSS 116，2016，付费论文仅核 DOI 与书目元数据）](https://doi.org/10.1016/j.jss.2015.08.054)
- `SRC-020` [Decision Making in Software Architecture（Hans van Vliet & Antony Tang，JSS 117，2016，付费论文仅核 DOI 与书目元数据）](https://doi.org/10.1016/j.jss.2016.01.017)

## RFC、Design Doc 与工程提案规范

- `SRC-021` [RFC 2026 (BCP 9): The Internet Standards Process — Revision 3（Scott O. Bradner，IETF，1996，IETF 公开规范）](https://www.rfc-editor.org/info/rfc2026/)
- `SRC-022` [PEP 1 — PEP Purpose and Guidelines（Python Software Foundation，2000–，Public Domain OR CC0-1.0）](https://peps.python.org/pep-0001/)
- `SRC-023` [Rust RFC Process（rust-lang/rfcs，Rust Project，2014–，MIT OR Apache-2.0）](https://github.com/rust-lang/rfcs)
- `SRC-024` [Go Change Proposal Process & Design Documents（golang/proposal，The Go Authors，2014–，BSD-3-Clause）](https://github.com/golang/proposal)
- `SRC-025` [React RFCs（reactjs/rfcs，Meta Platforms，2018–，MIT）](https://github.com/reactjs/rfcs)
- `SRC-026` [Design Docs at Google（Malte Ubl，Industrial Empathy，2020，未见开放许可，仅作方法参考）](https://www.industrialempathy.com/posts/design-docs-at-google/)
- `SRC-027` [RFD 1: Requests for Discussion（Jessie Frazelle & Bryan Cantrill，Oxide Computer Company，2020，未见开放许可，仅作方法参考）](https://rfd.shared.oxide.computer/rfd/0001)

## 云厂商与工程团队 ADR 实践

- `SRC-028` [Architectural decision record process（AWS Prescriptive Guidance，未见开放许可，仅作方法参考）](https://docs.aws.amazon.com/prescriptive-guidance/latest/architectural-decision-records/adr-process.html)
- `SRC-029` [Maintain an architecture decision record (ADR)（Microsoft Azure Well-Architected Framework，2026-04-13，未见开放许可，仅作方法参考）](https://learn.microsoft.com/en-us/azure/well-architected/architect-role/architecture-decision-record)
- `SRC-030` [Architecture decision records overview（Google Cloud Architecture Center，2024-08-16，CC-BY-4.0 / Apache-2.0）](https://docs.cloud.google.com/architecture/architecture-decision-records)
- `SRC-031` [Documenting architecture decisions（UK GDS / The GDS Way，2026，OGL-UK-3.0 / MIT，仅作方法参考）](https://gds-way.digital.cabinet-office.gov.uk/standards/architecture-decisions.html)
- `SRC-032` [When Should I Write an Architecture Decision Record（Josef Blake，Spotify Engineering，2020，未见开放许可，仅作方法参考）](https://engineering.atspotify.com/2020/04/when-should-i-write-an-architecture-decision-record)
- `SRC-033` [Backstage Community Plugins: ADR Workspace（plugin-adr，Backstage Community / CNCF，Apache-2.0）](https://github.com/backstage/community-plugins/tree/main/workspaces/adr)
- `SRC-034` [Kubernetes Enhancement Proposals（kubernetes/enhancements/keps，CNCF，Apache-2.0）](https://github.com/kubernetes/enhancements/tree/master/keps)
- `SRC-035` [Architecture Decision Records (ADRs) in Structurizr DSL（Simon Brown，Structurizr Docs，未见开放许可，仅作方法参考）](https://docs.structurizr.com/dsl/adrs)
- `SRC-036` [Why you should be using architecture decision records to document your project（Heiko W. Rupp，Red Hat Blog，2021，未见开放许可，仅作方法参考）](https://www.redhat.com/en/blog/architecture-decision-records)
- `SRC-037` [Why Write ADRs（Eli Perkins，The GitHub Blog，2020，未见开放许可，仅作方法参考）](https://blog.github.com/engineering/architecture-optimization/why-write-adrs/)
- `SRC-038` [Architecture Design Workflow（The GitLab Handbook，2026-12-09，CC-BY-SA-4.0，仅作方法参考，不抄录正文）](https://handbook.gitlab.com/handbook/engineering/architecture/workflow/)

## 领域统一语言与术语学规范

- `SRC-039` Domain-Driven Design: Tackling Complexity in the Heart of Software（Eric Evans，Addison-Wesley，2003，ISBN `978-0-321-12521-7`，印刷专著仅核书目元数据）
- `SRC-040` [Domain-Driven Design Reference: Definitions and Pattern Summaries（Eric Evans，Domain Language，2015，CC-BY-4.0）](https://www.domainlanguage.com/ddd/reference/)
- `SRC-041` [Ubiquitous Language（Martin Fowler，2006，未见开放许可，仅作方法参考）](https://martinfowler.com/bliki/UbiquitousLanguage.html)
- `SRC-042` [Bounded Context（Martin Fowler，2014，未见开放许可，仅作方法参考）](https://martinfowler.com/bliki/BoundedContext.html)
- `SRC-043` [Who Needs an Architect?（Martin Fowler，IEEE Software 20(5)，2003，未见开放许可，仅作方法参考）](https://martinfowler.com/ieeeSoftware/whoNeedsArchitect.pdf)
- `SRC-044` Implementing Domain-Driven Design（Vaughn Vernon，Addison-Wesley，2013，ISBN `978-0-321-83457-7`，印刷专著仅核书目元数据）
- `SRC-045` [EventStorming（Alberto Brandolini，2025，未见开放许可，仅作方法参考）](https://www.eventstorming.com/)
- `SRC-046` ISO 704:2022（Terminology work — Principles and methods，4th ed.）与 ISO 1087:2019（Terminology work and terminology science — Vocabulary，2nd ed.）（ISO/TC 37 SC 1，付费国际标准仅核官方书目元数据）
- `SRC-047` [QA Framework: Specification Guidelines §2.3.1 Define terms（W3C Recommendation，2005，W3C Document License，仅作方法参考）](https://www.w3.org/TR/qaframe-spec/)
- `SRC-048` [NIST Computer Security Resource Center (CSRC) Glossary（NIST，U.S. Government Work，引用外部词条保留原出处权利）](https://csrc.nist.gov/glossary)

## 设计理由、架构侵蚀与技术债研究

- `SRC-049` [Issues as Elements of Information Systems（Werner Kunz & Horst W. J. Rittel，Working Paper 131，1970，仅作方法参考）](https://www.escholarship.org/content/qt5cj786v8/qt5cj786v8.pdf)
- `SRC-050` [gIBIS: A Hypertext Tool for Exploratory Policy Discussion（Jeff Conklin & Michael L. Begeman，ACM TOIS 6(4)，1988，仅核 DOI 与书目元数据）](https://doi.org/10.1145/58566.59297)
- `SRC-051` [Questions, Options, and Criteria: Elements of Design Space Analysis（Allan MacLean et al.，HCI 6(3–4)，1991，仅核 DOI 与书目元数据）](https://doi.org/10.1207/s15327051hci0603%264_2)
- `SRC-052` [A survey of architecture design rationale（Antony Tang et al.，JSS 79(12)，2006，仅核书目元数据）](https://www.sciencedirect.com/science/article/pii/S0164121206001415)
- `SRC-053` [Software Engineering Using RATionale（Janet E. Burge & David C. Brown，JSS 81(3)，2008，仅核 DOI 与书目元数据）](https://doi.org/10.1016/j.jss.2007.05.004)
- `SRC-054` [The value of design rationale information（Davide Falessi et al.，ACM TOSEM 22(3)，2013，仅核 DOI 与书目元数据）](https://doi.org/10.1145/2491509.2491515)
- `SRC-055` [The supportive effect of patterns in architecture decision recovery – A controlled experiment（Uwe van Heesch et al.，SCP 77(5)，2012，仅核 DOI 与书目元数据）](https://doi.org/10.1016/j.scico.2011.11.008)
- `SRC-056` [Controlling Software Architecture Erosion: A Survey（Lakshitha de Silva & Dharini Balasubramaniam，JSS 85(1)，2012，仅核 DOI 与书目元数据）](https://doi.org/10.1016/j.jss.2011.07.036)
- `SRC-057` [Technical Debt: From Metaphor to Theory and Practice（Philippe Kruchten, Robert L. Nord & Ipek Ozkaya，IEEE Software 29(6)，2012，仅核 DOI 与书目元数据）](https://doi.org/10.1109/MS.2012.167)
- `SRC-058` [A systematic mapping study on technical debt and its management（Zengyang Li, Paris Avgeriou & Peng Liang，JSS 101，2015，仅核 DOI 与书目元数据）](https://doi.org/10.1016/j.jss.2014.12.027)

## 时态归档完整性与受保护 CI 规范

- `SRC-059` [Event Sourcing（Martin Fowler，2005，未见开放许可，仅作方法参考）](https://martinfowler.com/eaaDev/EventSourcing.html)
- `SRC-060` [FIPS 180-4: Secure Hash Standard (SHS)（NIST，2015，U.S. Federal Standard，仅引规范）](https://csrc.nist.gov/pubs/fips/180-4/upd1/final)
- `SRC-061` [RFC 9162: Certificate Transparency Version 2.0（IETF，2021，IETF Trust 条款）](https://www.rfc-editor.org/rfc/rfc9162.html#section-2.1.4)
- `SRC-062` [Python 3 Standard Library — os（Python Software Foundation，PSF-2.0 / 0BSD）](https://docs.python.org/3/library/os.html)
- `SRC-063` [Python 3 Standard Library — json（Python Software Foundation，PSF-2.0 / 0BSD）](https://docs.python.org/3/library/json.html#repeated-names-within-an-object)
- `SRC-064` [Secure use reference for GitHub Actions（GitHub Docs，CC-BY-4.0 / MIT）](https://docs.github.com/en/actions/reference/security/secure-use)
