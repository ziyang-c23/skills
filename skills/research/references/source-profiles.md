# 数据源配置、限流与合规边界

先按问题选最窄数据源集合，在发起首次外发前核对授权、脱敏边界与提供方限流条款。

## Profile 路由与检索参数

使用 `scout.py search` 时默认 `--profile academic`；传入 `--sources crossref,openalex` 可覆盖默认 profile（`get` 同样支持 `--sources` 限定适配该标识符的查询源）。单个源返回 0 条且状态为 `ok` 属合法应答，须与覆盖范围分开解读。

- **`academic`**（默认）：`arxiv`、`openalex`、`semantic-scholar`、`crossref`、`hf-papers`、`openreview`、`dblp`、`europepmc`。各库在索引延迟、摘要完整性与学科覆盖上存在差异。
- **`code`**：`github`、`hf-hub`、`modelscope`。查代码仓与模型/数据集卡片；可通过 `--hub models|datasets|spaces` 指定 Hugging Face Hub 类型。
- **`community`**：`hn`、`bluesky`、`lobsters`（及可选外部客户端源）。用于搜集实践经验与故障线索；直连 Lobsters 仅在本地筛近期标题。
- **`cn`**：中文社区可选外部客户端与受限站点（须满足下文可选本地扩展的授权条件）。
- **`regulatory`**：`sec-edgar`、`federal-register`。美国监管申报与联邦公报，须在正文原文复核生效日。
- **`tech`**：`academic` + `code` + `community`，用于对照论文方法、开源实现与真实社区反馈。
- **`all`**：覆盖全部五组；仅在跨领域问题下启用，认证站点门禁依然生效。

**工具选择与精确标识查询**：已知官方规范、定价、发版历史、公告与变更记录优先用宿主网络搜索直达签发方页面；需要多库题录聚合或精确实体查询时再调用 `scout.py`：
- 精确查询示例：`get cik:320193`、`get github:owner/repo`、`get hf:owner/model`、`get hf:datasets:owner/name`、`get arxiv:2402.14207v2`、`get doi:10.1000/xyz`、`get openreview:FORUM_ID`、`get pmid:12345678`、`get pmcid:PMC7839230`（以上为语法示意，查实仅用真实目标 ID）。
- 通用与搜索参数：`--format md|json`、`--timeout`（每次尝试秒数，`(0, 300]`，默认 25）、`--limit`（每源 `1..100`，默认 10）、`--days N`（`1..36500`；仅 HN 走服务端时间过滤，其余多对单页结果本地后筛，缺日或仅有年份的记录可能被过滤，且仓库日期常反映更新时间，绝不据此推断发布总量）。

## 工程供应链与依赖取证路径

面向依赖版本、安全漏洞与许可核查的工程调研，遵循固定证据链，严禁把未核实的本地锁文件原文整段外发：

1. **锁定精确消费版本**：在授权范围内从目标模块的锁文件取得生态、公开包名与精确解析版本（区分声明范围、锁定版本、补丁与部署制品），仅用公开标识发起外查。
2. **追溯传递依赖与许可**：对照 `deps.dev` API v3（SRC-068）核查包版本、传递依赖图与上游登记许可，并回到对应发布标签的 `LICENSE`/`NOTICE` 复核例外。
3. **安全通告去重核验**：对照 OSV.dev（SRC-070）与 GitHub Advisory Database（SRC-069），按 CVE/GHSA 别名去重，区分已审阅记录、撤回通告与受影响版本区间，再回查维护者 Release Notes 与修复提交/标签确认是否已进入目标发行包。零命中仅报告截至核查日未查到公开通告。

## 限流保护与环境变量

以下为客户端内置节流底线，重复运行前须复核提供方现行条款；每个进程独立计数，**严禁多进程并发绕过限流**。环境变量中的凭据或联系邮箱仅在用户明确授权使用该账户或礼貌池时启用，未授权时保持匿名：

- **arXiv**：跨 arXiv 域遵守最小 3 秒发车间隔；已知 ID 优先查摘要页。
- **OpenAlex**：按 2026 Credits 预算规划，单页上限 25 条、间隔 2 秒；可选 `OPENALEX_API_KEY`；限流时切换 Crossref 或 Europe PMC。
- **Semantic Scholar**：间隔 2 秒；可选 `SEMANTIC_SCHOLAR_API_KEY` 或 `S2_API_KEY`。
- **Crossref**：可选 `RESEARCH_CONTACT_EMAIL` 进入礼貌池（仅在获准公开该联系邮箱时设置）。
- **GitHub**：检索优先调用本地 `gh`（若未安装自动回退 REST，REST 间隔 6 秒）；可选 `GH_TOKEN` 或 `GITHUB_TOKEN`。注意本地 `gh` 可能继承本机登录会话，匿名约束下先确认授权态。
- **Hugging Face**：单页 Papers 或 Hub 请求；可选 `HF_TOKEN`，外发前核对模型/数据集公开可见性。
- **ModelScope**：优先 OpenAPI，遇访问控制立即停手。
- **Bluesky**：匿名公共接口单次最多 50 条且无游标，超范围时缩窄问题或直查公开帖链接。
- **SEC EDGAR**：须带联系信息的 User-Agent（每主机间隔 0.15 秒），未设置 `RESEARCH_CONTACT_EMAIL` 时自动跳过。

**退避与熔断行为**：429/503 最多按等待时间重试一次（若 `Retry-After` 超出预算直接放弃自动重试并切源）；连续两次 429 触发主机熔断；传输故障冷却 300 秒；反爬质询（CAPTCHA/403/202）、拒访或解析失败一律留作 `unavailable`/`unknown`，绝不绕过。

## 提供方条款规划快照

规划快照提示日期：`2026-12-27`（`SRC-055`–`SRC-060`、`SRC-073` 为架构与协议背景，非各平台实时配额保证）。下表数值仅为易变规划参考，实跑一律以各服务商现行条款页面与实时响应头为准；自动化抓页遵守 RFC 9309（`robots.txt`，SRC-073），权限不明或策略不可达时暂停。

| 提供方 | 匿名范围与主要约束 | 降级与控制策略 |
| --- | --- | --- |
| arXiv | 单连接，跨主机至少间隔 3 秒；须按条款署名 | 优先查摘要页；大批量用授权导出 |
| OpenAlex | 共享 IP 约 $0.10/天，免费 Key 约 $1/天；游标翻页需 Key | 单页采样；限流切 Crossref / Europe PMC |
| Semantic Scholar | 匿名共享池，入门 Key 约 1 req/s | 题录核验回退 Crossref 与出版商原页 |
| Crossref | 公开元数据，授权联系邮箱进礼貌池（约 10 req/s 视响应头） | 限流时直查 DOI 落地页 |
| Europe PMC | 免 Key REST 接口（EMBL-EBI） | 优先结构化记录；HTML 受阻时寻出版商副本 |
| DBLP | `api.dblp.org/v1/search/publ/api` 须带 `Accept: application/json` | 遇 202/406 停该路，改查 Crossref |
| OpenReview | 匿名 API v2 易遇 403 ChallengeRequiredError | 改查公开预印本或 DBLP，显式标未读评审意见 |
| GitHub | 核心 60/h 匿名（认证约 5,000/h）；仓库搜索 10/min（认证 30/min） | 遵守次级限流；搜索受限时直查公开 Release/Tag |
| Hugging Face | 5 分钟窗口：匿名 500、免费认证 1,000 | 仅取公开元数据，门控资产留缺口 |
| HN / Bluesky | HN Algolia 约 10,000/h；Bluesky 公共 CDN 约 3,000/5min | 按条目 ID 核对原帖，声明缺失历史 |
| SEC EDGAR / Federal Register | EDGAR 须联系邮箱且总速率 ≤ 10/s；FR 免 Key 分页上限 2,000 | 分轮按日期窗口收窄；在原文复核生效日 |

## 可选本地扩展（非标准核心依赖）

`scout.py` 核心功能零第三方依赖，缺失可选外部客户端不影响标准学术、代码与监管检索：

- **可选社区客户端（`unicli-*`）**：若本机安装且位于可信 `PATH`，可扩展公共站点（Lobsters、36kr、Juejin、V2EX），缺失时自动跳过并以串行无自动重试方式调用；不可用时改用宿主公开站点查询。
- **认证受限源门禁（`--include-auth-sources`）**：X、Reddit、Zhihu、Xiaohongshu 必须同时具备**用户明确批准**与**已存在的合规登录态**；调用时必须同时传入 `--include-auth-sources` 与显式 `--sources <单个认证源>`（脚本层拒绝未显式指定 `--sources` 的宽 profile 组合，人工层须先核实授权范围与合规会话）；遇登录页或浏览器质询立即停止并记 `skipped`。
- **本地线索钩子（`--local-pulse DIR` / `RESEARCH_LOCAL_PULSE_DIR`）**：用于接入已授权的本地只读摘要目录（按序探测 `pulse/latest.json`、近 366 天 `YYYY-MM-DD.json`、以及以只读 `immutable` 模式打开的 `catalog.sqlite`）。目录缺失时若显式指定 `local-pulse` 则带原因跳过，常规 profile 自动略过。注意普通混合 profile 仍会把查询发往外部公网，纯本地检索须显式传 `--sources local-pulse`；所有本地线索引用前仍须追回一手原始 URL。
