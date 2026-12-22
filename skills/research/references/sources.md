# Sources and prior art

Snapshot for every row — 2026-12-22. All 90 URLs returned HTTP 200 in the recorded checks. Availability does not establish accuracy or permission to reuse.
Copyright stays with the respective owners. Unconfirmed means no reuse grant was verified. Check terms before copying, including exceptions for third-party content.
Repository licenses cover their stated files only. Metadata licenses do not extend to papers. An arXiv distribution license grants rights to arXiv. See NOTICE for code provenance.

[Skill design](#a-skill-design) · [Literature reviews](#b-literature-reviews) · [Fact checking](#c-fact-checking) · [Research architectures](#d-research-architectures) · [Evaluation and failure modes](#e-evaluation-and-failure-modes) · [Provider contracts](#f-provider-contracts) · [Peer tools](#g-peer-tools)

## A Skill design

| ID | Source | Rights | Use |
| --- | --- | --- | --- |
| SRC-001 | [Agent Skills Specification (`specification.mdx`)](https://github.com/agentskills/agentskills/blob/main/docs/specification.mdx) | CC BY 4.0 (docs), Apache-2.0 (code) | Portable metadata |
| SRC-002 | [Effective Context Engineering for AI Agents (Anthropic, 2025)](https://www.anthropic.com/research/effective-context-engineering-for-ai-agents) | Unconfirmed | Context budgets |
| SRC-003 | [Equipping Agents for the Real World with Agent Skills (Anthropic, 2025)](https://www.anthropic.com/research/equipping-agents-for-the-real-world-with-agent-skills) | Unconfirmed | Selective loading |
| SRC-004 | [Skill Authoring Best Practices (Claude Platform Docs)](https://platform.claude.com/docs/en/agents-and-tools/agent-skills/best-practices) | Unconfirmed | Discovery wording |
| SRC-005 | [Anthropic Official Skills Repository (`anthropics/skills`)](https://github.com/anthropics/skills) | Apache-2.0 (per-skill notice) | Package layout |
| SRC-006 | [AGENTS.md Specification Repository (`agentsmd/agents.md`)](https://github.com/agentsmd/agents.md) | MIT | Instruction scope |
| SRC-007 | [OpenAI Skills Catalog (`openai/skills`)](https://github.com/openai/skills) | Per-skill `LICENSE.txt` | UI metadata |
| SRC-008 | [AGENTS.md Outperforms Skills in Our Agent Evals (Vercel, 2026)](https://vercel.com/blog/agents-md-outperforms-skills-in-our-agent-evals) | Unconfirmed | Trigger tests |
| SRC-009 | [SkillsBench: Benchmarking How Well Agent Skills Work Across Diverse Tasks (Li et al., 2026)](https://arxiv.org/abs/2602.12670) | CC BY 4.0 | Skill evaluation |

## B Literature reviews

| ID | Source | Rights | Use |
| --- | --- | --- | --- |
| SRC-010 | [PRISMA 2020 Statement (Page et al., 2021, *PLOS Medicine*)](https://journals.plos.org/plosmedicine/article?id=10.1371/journal.pmed.1003583) | CC BY 4.0 | Screening counts |
| SRC-011 | [PRISMA-S: Extension for Reporting Literature Searches (Rethlefsen et al., 2021, *Systematic Reviews*)](https://link.springer.com/article/10.1186/s13643-020-01542-z) | CC BY 4.0 | Search log |
| SRC-012 | [Cochrane Handbook Ch. 4: Searching for and Selecting Studies](https://www.cochrane.org/authors/handbooks-and-manuals/handbook/current/chapter-04) | Copyright Cochrane (free online) | Database coverage |
| SRC-013 | [Guidelines for Snowballing in Systematic Literature Studies (Wohlin, 2014, EASE '14)](https://www.wohlin.eu/ease14.pdf) | Unconfirmed (author PDF) | Citation expansion |
| SRC-014 | [Guidelines for Performing Systematic Literature Reviews in SE v2.3 (Kitchenham & Charters, 2007)](https://legacyfileshare.elsevier.com/promis_misc/525444systematicreviewsguide.pdf) | Unconfirmed (open tech report PDF) | PICOC criteria |
| SRC-015 | [PICO, PICOS and SPIDER: Specificity & Sensitivity Comparison (Methley et al., 2014, *BMC HSR*)](https://link.springer.com/article/10.1186/s12913-014-0579-0) | Open Access (BMC, exact CC unconfirmed) | Qualitative search |
| SRC-016 | [PRESS 2015 Checklist for Search Strategies (Karolinska Institutet Library, implementing McGowan et al. 2016)](https://kib.ki.se/en/search-evaluate/systematic-reviews/press-2015-checklist-search-strategies) | Unconfirmed | Query review |
| SRC-017 | [Guidelines for Including Grey Literature & Multivocal Literature Reviews in SE (Garousi et al., 2019 / arXiv:1707.02553)](https://arxiv.org/abs/1707.02553) | CC0 1.0 | Grey evidence |
| SRC-018 | [ICMJE Recommendations: Overlapping Publications & Preprints](https://www.icmje.org/recommendations/browse/publishing-and-editorial-issues/overlapping-publications.html) | Copyright ICMJE (free online) | Publication status |
| SRC-019 | [Crossref Crossmark Service](https://www.crossref.org/services/crossmark/) | CC BY 4.0 | Update notices |
| SRC-020 | [Crossref & Retraction Watch Open Retraction Data Integration (2023)](https://www.crossref.org/blog/news-crossref-and-retraction-watch/) | CC BY 4.0 | Retraction checks |

## C Fact checking

| ID | Source | Rights | Use |
| --- | --- | --- | --- |
| SRC-021 | [Lateral Reading and the Nature of Expertise (Wineburg & McGrew, 2017/2019, Stanford Digital Repository)](https://purl.stanford.edu/yk133ht8603) | CC BY-NC-ND 3.0 | Publisher checks |
| SRC-022 | [SIFT: The Four Moves (Mike Caulfield, 2019)](https://hapgood.us/2019/06/19/sift-the-four-moves/) | CC BY 4.0 | SIFT sequence |
| SRC-023 | [Bellingcat Online Investigation Toolkit](https://bellingcat.gitbook.io/toolkit) | Unconfirmed | Provenance tools |
| SRC-024 | [Verification Handbook, 3rd Edition (Craig Silverman / EJC, 2020)](https://datajournalism.com/read/handbook/verification-3) | Copyright EJC/DataJournalism.com | Corroboration |
| SRC-025 | [IFCN Code of Principles — The Commitments (Poynter)](https://ifcncodeofprinciples.poynter.org/the-commitments) | Copyright Poynter/IFCN | Conflict disclosure |
| SRC-026 | [Oxford 2011 Levels of Evidence v2.1 (OCEBM Working Group)](https://www.cebm.net/wp-content/uploads/2014/06/CEBM-Levels-of-Evidence-2.1.pdf) | Unconfirmed (official PDF) | Question-specific levels |
| SRC-027 | [GRADE Handbook: Grading Quality of Evidence & Strength of Recommendations (Schünemann et al.)](https://gdt.gradepro.org/app/handbook/handbook.html) | Unconfirmed (official handbook) | Certainty factors |
| SRC-028 | [Dismantling the Evaluation Framework: CRAAP Critique (Bull, MacMillan & Head, 2021)](https://www.inthelibrarywiththeleadpipe.org/2021/dismantling-evaluation/) | CC BY 4.0 | Surface cues |
| SRC-029 | [Psychology of Intelligence Analysis — ACH (Richards J. Heuer, Jr., 1999, CIA CSI)](https://www.cia.gov/resources/csi/static/Psychology-of-Intelligence-Analysis.pdf) | U.S. Public Domain (17 U.S.C. § 105) | Rival explanations |
| SRC-030 | [Confirmation Bias: A Ubiquitous Phenomenon in Many Guises (Nickerson, 1998)](https://pages.ucsd.edu/~mckenzie/nickersonConfirmationBias.pdf) | Unconfirmed (university PDF) | Counterqueries |

## D Research architectures

| ID | Source | Rights | Use |
| --- | --- | --- | --- |
| SRC-031 | [How We Built Our Multi-Agent Research System (Anthropic, 2025)](https://www.anthropic.com/research/multi-agent-research-system) | Unconfirmed | Effort limits |
| SRC-032 | [Introducing Deep Research (OpenAI, 2025)](https://openai.com/index/introducing-deep-research/) | Unconfirmed | Iterative browsing |
| SRC-033 | [Build with Gemini Deep Research (Google, Dec 2025)](https://blog.google/innovation-and-ai/technology/developers-tools/deep-research-agent-gemini-api/) | Unconfirmed | Plan review |
| SRC-034 | [STORM: Assisting in Writing Wikipedia-like Articles From Scratch (Shao et al., NAACL 2024)](https://arxiv.org/abs/2402.14207) | arXiv non-exclusive 1.0 | Perspective sampling |
| SRC-035 | [Co-STORM: Into the Unknown Unknowns (Jiang et al., EMNLP 2024)](https://arxiv.org/abs/2408.15232) | arXiv non-exclusive 1.0 | Missing concepts |
| SRC-036 | [Stanford STORM / Co-STORM Reference Implementation (`stanford-oval/storm`)](https://github.com/stanford-oval/storm) | MIT | Outline implementation |
| SRC-037 | [Search-R1: Training LLMs to Reason and Leverage Search Engines with RL (Jin et al., 2025)](https://arxiv.org/abs/2503.09516) | arXiv non-exclusive 1.0 | Query revision |
| SRC-038 | [DeepResearcher: Scaling Deep Research via RL in Real-World Environments (Zheng et al., 2025)](https://arxiv.org/abs/2504.03160) | arXiv non-exclusive 1.0 | Evidence gaps |
| SRC-039 | [WebThinker: Empowering Large Reasoning Models with Deep Research Capability (Li et al., NeurIPS 2025)](https://arxiv.org/abs/2504.21776) | arXiv non-exclusive 1.0 | Draft verification |
| SRC-040 | [WebDancer: Towards Autonomous Information Seeking Agency (Wu et al., Alibaba Tongyi Lab, 2025)](https://arxiv.org/abs/2505.22648) | CC0 1.0 | Browsing traces |
| SRC-041 | [WebSailor: Navigating Super-Human Reasoning for Web Agent (Li et al., Alibaba Tongyi Lab, 2025)](https://arxiv.org/abs/2507.02592) | CC0 1.0 | Multi-hop search |
| SRC-042 | [Tongyi DeepResearch Technical Report (Tongyi Lab, Oct 2025)](https://arxiv.org/abs/2510.24701) | arXiv non-exclusive 1.0 (Code: Apache-2.0) | Agent architecture |
| SRC-043 | [LangChain `open_deep_research`](https://github.com/langchain-ai/open_deep_research) | MIT | Iteration bounds |
| SRC-044 | [GPT Researcher (`assafelovic/gpt-researcher`)](https://github.com/assafelovic/gpt-researcher) | Apache-2.0 | Parallel planning |
| SRC-045 | [ByteDance DeerFlow (`bytedance/deer-flow`)](https://github.com/bytedance/deer-flow) | MIT | Persistent state |
| SRC-046 | [Deep Research Agents: A Systematic Examination and Roadmap (Huang et al., Jun 2025)](https://arxiv.org/abs/2506.18096) | arXiv non-exclusive 1.0 | Architecture taxonomy |
| SRC-047 | [Deep Research: A Systematic Survey (Shi et al., Nov 2025)](https://arxiv.org/abs/2512.02038) | arXiv non-exclusive 1.0 | Pipeline stages |

## E Evaluation and failure modes

| ID | Source | Rights | Use |
| --- | --- | --- | --- |
| SRC-048 | [BrowseComp: A Simple Yet Challenging Benchmark for Browsing Agents (Wei et al., OpenAI, 2025)](https://arxiv.org/abs/2504.12516) | arXiv non-exclusive 1.0 (Code: MIT) | Hard retrieval |
| SRC-049 | [SimpleQA: Measuring Short-Form Factuality in LLMs (Wei et al., OpenAI, 2024)](https://arxiv.org/abs/2411.04368) | arXiv non-exclusive 1.0 (Code: MIT) | Abstention |
| SRC-050 | [GAIA: A Benchmark for General AI Assistants (Mialon et al., 2023)](https://arxiv.org/abs/2311.12983) | arXiv non-exclusive 1.0 | Tool selection |
| SRC-051 | [FRAMES: Fact, Fetch, and Reason Unified RAG Evaluation (Krishna et al., Google, NAACL 2025)](https://arxiv.org/abs/2409.12941) | CC BY 4.0 | Cross-document joins |
| SRC-052 | [DeepResearch Bench (Du et al., Jun 2025)](https://arxiv.org/abs/2506.11763) | CC BY 4.0 | Long reports |
| SRC-053 | [DeepResearchGym (Coelho et al., CMU, May 2025)](https://arxiv.org/abs/2505.19253) | arXiv non-exclusive 1.0 | Retrieval fixtures |
| SRC-054 | [ALCE: Enabling LLMs to Generate Text with Citations (Gao et al., EMNLP 2023)](https://aclanthology.org/2023.emnlp-main.398/) | CC BY 4.0 | Citation coverage |
| SRC-055 | [CiteME: Can Language Models Accurately Cite Scientific Claims? (Press et al., NeurIPS 2024)](https://arxiv.org/abs/2407.12861) | CC BY 4.0 | Claim attribution |
| SRC-056 | [Evaluating Verifiability in Generative Search Engines (Liu, Zhang & Liang, EMNLP 2023)](https://aclanthology.org/2023.findings-emnlp.467/) | CC BY 4.0 | Link precision |
| SRC-057 | [FActScore: Fine-Grained Atomic Evaluation of Factual Precision (Min et al., EMNLP 2023)](https://aclanthology.org/2023.emnlp-main.741/) | CC BY 4.0 | Atomic claims |
| SRC-058 | [Long-Form Factuality in LLMs — LongFact & SAFE (Wei et al., DeepMind, NeurIPS 2024)](https://arxiv.org/abs/2403.18802) | CC0 1.0 | Long answers |
| SRC-059 | [Fabrication and Errors in Bibliographic Citations Generated by ChatGPT (Walters & Wilder, 2023, *Sci. Rep.*)](https://www.nature.com/articles/s41598-023-41032-5) | CC BY 4.0 | Invented records |
| SRC-060 | [Lost in the Middle: How Language Models Use Long Contexts (Liu et al., TACL 2024)](https://aclanthology.org/2024.tacl-1.9/) | CC BY 4.0 | Context loss |
| SRC-061 | [Tug-of-War Between Knowledge: Knowledge Conflicts in RALMs (Jin et al., LREC-COLING 2024)](https://arxiv.org/abs/2402.14409) | CC BY 4.0 | Prior beliefs |
| SRC-062 | [DRAGged into Conflicts: Conflicting Sources in Search-Augmented LLMs (Cattan et al., 2025)](https://arxiv.org/abs/2506.08500) | CC BY 4.0 | Source conflict |

## F Provider contracts

| ID | Source | Rights | Use |
| --- | --- | --- | --- |
| SRC-063 | [arXiv API User's Manual](https://info.arxiv.org/help/api/user-manual.html) | Unconfirmed (Cornell/arXiv docs) | Atom queries |
| SRC-064 | [arXiv API Terms of Use](https://info.arxiv.org/help/api/tou.html) | Unconfirmed | Attribution |
| SRC-065 | [OpenAlex API Authentication & 2026 Credits Model](https://help.openalex.org/api/authentication/) | CC0 / OpenAlex docs | Credit limits |
| SRC-066 | [Semantic Scholar Academic Graph API Documentation](https://api.semanticscholar.org/api-docs/) | Unconfirmed (AI2 docs) | Shared quotas |
| SRC-067 | [Crossref REST API & Polite Pool Documentation](https://www.crossref.org/documentation/retrieve-metadata/rest-api/) | CC BY 4.0 | Polite access |
| SRC-068 | [Europe PMC RESTful Web Service Spec (EMBL-EBI)](https://www.ebi.ac.uk/europepmc/webservices/rest/fields) | Unconfirmed (EMBL-EBI open docs) | Open copies |
| SRC-069 | [DBLP Dedicated API v1 Migration Announcement (2026-12-16)](https://blog.dblp.org/2026/12/16/introducing-our-new-dedicated-home-for-automated-api-access-to-dblp/) | Unconfirmed (DBLP blog) | Endpoint migration |
| SRC-070 | [DBLP Dedicated API v1 Schema (`api.dblp.org/v1/`)](https://api.dblp.org/v1/) | CC0 (DBLP metadata) | JSON schema |
| SRC-071 | [OpenReview API v2 Documentation](https://docs.openreview.net/) | Unconfirmed (OpenReview docs) | Forum records |
| SRC-072 | [Hugging Face Hub & Papers API Documentation](https://huggingface.co/docs/hub/api) | Unconfirmed (HF docs) | Hub quotas |
| SRC-073 | [GitHub REST API — Search Endpoints](https://docs.github.com/en/rest/search/search) | Unconfirmed (GitHub docs) | Search limits |
| SRC-074 | [GitHub REST API — Rate Limits](https://docs.github.com/en/rest/using-the-rest-api/rate-limits-for-the-rest-api) | Unconfirmed (GitHub docs) | Core quotas |
| SRC-075 | [Hacker News Algolia Search API](https://hn.algolia.com/api) | Unconfirmed (Algolia docs) | Date filtering |
| SRC-076 | [Official Hacker News Firebase API (`HackerNews/API`)](https://github.com/HackerNews/API) | MIT | Story identity |
| SRC-077 | [Bluesky / ATProto Rate Limits & HTTP Reference](https://bsky.network/docs/rate-limits/) | Unconfirmed (Bluesky docs) | Public access |
| SRC-078 | [SEC EDGAR Fair Access Policy](https://www.sec.gov/search-filings/edgar-search-assistance/accessing-edgar-data) | U.S. Public Domain (SEC) | Contact policy |
| SRC-079 | [Federal Register API v1 Documentation](https://www.federalregister.gov/developers/documentation/api/v1) | U.S. Public Domain (NARA/OFR) | Date slicing |
| SRC-080 | [IETF RFC 9309 — Robots Exclusion Protocol (2022)](https://datatracker.ietf.org/doc/html/rfc9309) | IETF Trust (BSD/RFC rules) | Crawler rules |

## G Peer tools

| ID | Source | Rights | Use |
| --- | --- | --- | --- |
| SRC-081 | [Matt Pocock Skills (`mattpocock/skills`)](https://github.com/mattpocock/skills) | MIT | Original brief |
| SRC-082 | [Paper Search MCP (`openags/paper-search-mcp`)](https://github.com/openags/paper-search-mcp) | MIT | Academic connectors |
| SRC-083 | [Exa MCP Server (`exa-labs/exa-mcp-server`)](https://github.com/exa-labs/exa-mcp-server) | MIT | Semantic search |
| SRC-084 | [Tavily MCP Server (`tavily-ai/tavily-mcp`)](https://github.com/tavily-ai/tavily-mcp) | MIT | Page extraction |
| SRC-085 | [Firecrawl MCP Server (`firecrawl/firecrawl-mcp-server`)](https://github.com/firecrawl/firecrawl-mcp-server) | MIT (MCP) / AGPL-3.0 (Core) | Crawl costs |
| SRC-086 | [Jina Reader (`jina-ai/reader`)](https://github.com/jina-ai/reader) | Apache-2.0 | Rendering limits |
| SRC-087 | [Perplexity Sonar & Search API Docs](https://docs.perplexity.ai/docs/getting-started/overview) | Proprietary SaaS | Paid synthesis |
| SRC-088 | [MCP Reference Servers (`modelcontextprotocol/servers`)](https://github.com/modelcontextprotocol/servers) | MIT | Tool interfaces |
| SRC-089 | [Weizhena `Deep-Research-skills`](https://github.com/Weizhena/Deep-Research-skills) | MIT | Workflow comparison |
| SRC-090 | [Brave Search MCP Server (`brave/brave-search-mcp-server`)](https://github.com/brave/brave-search-mcp-server) | MIT | Search credentials |
