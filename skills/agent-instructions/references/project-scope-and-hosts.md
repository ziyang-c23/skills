# 项目范围、冷启动与多宿主兼容

本参考用于路径 B（新建项目指令、子目录分层、刷新与多宿主适配）及排查“规则为何未生效”。宿主行为随版本演进；标注版本敏感或影响触发边界的条目，部署后须按文末冒烟项实测确认，未测项记为未知。

## 冷启动勘探与首稿

首稿从一个常见改动和一个容易选错入口的改动开始（依据 `SRC-016`、`SRC-037`、`SRC-064`、`SRC-065`）。对每条候选规则追问：**删掉这行，下一位代理会在哪一步做错什么？**说不出具体差别就删掉。默认只建一份根文件，允许短至数行。

### 勘探四步

1. **找入口**：确认目标宿主、启动目录与修改范围。查根到目标路径已有的指令、覆盖文件和生成声明；已有生效文件则增量维护，无写入授权时只交草稿（分支名本身不证明目标未自动加载）。
2. **走两条路径**：一条从实际改动对象反查可编辑源，一条从 CI 作业追到本地脚本与测试收集配置；**非软件仓或无 CI 时**改从启动脚本、编译/测试收集配置与一条历史运行记录互证，仅能确认跳过范围时写清漏测项，不补猜测命令。对照自然直觉，找出容易改错、漏测、覆盖数据或误报成功的分岔。
3. **只写有证据的差异**：每条写成「改什么时，在哪改或跑什么，凭什么判断完成」，必要时紧跟失败后的处理与保留对象。缺乏依据的命令转入待确认项，不写成生效指令。
4. **最小回放**：用一项命中任务和一项相邻任务，分别推演将读的文件、第一步和验收方式，删去不影响选择的行。交付时分开写已读配置、实际运行和未验证项。

### 勘探线索对照

在 Git 仓库可先用 `git ls-files` 看清跟踪结构，再核对路径沿线的本地文件（避免漏掉未跟踪的局部覆盖文件）。只读勘探不安装依赖、不执行破坏性构建。

| 线索 | 重点核对的差异 | 可直接省略的内容 |
|---|---|---|
| 构建脚本、任务别名、锁文件 | 展开包装命令，查前置生成、环境选择与工作目录；绕过包装会缺哪一步？ | 清单已列出的全量命令表、可直接读到的版本号 |
| CI 路径过滤、矩阵、共享作业 | 哪类改动会额外触发检查？追到实际脚本，区分本地入口与仅 CI 可用服务 | 整份流水线顺序、凭证值、把单一矩阵分支强加给全仓 |
| 测试收集配置与夹具 | 默认命令跳过哪些目录或标签？零用例时是否仍返回成功？ | 空泛的“运行测试”、随提交变化的用例总数 |
| 目录边界、生成头、输入输出 | 同名文件谁覆盖谁、哪些生成产物跟踪入库、谁消费它（以脚本/清单为证） | 静态目录树、仅凭文件夹名推断的禁改令 |
| 已有检查与贡献说明 | 哪些决定必须在动手前知道？现有自动检查已稳定拦截的细节可省 | 一次性事故经过、整份风格手册、无依据的个人偏好 |

### 六类仓库极简首稿示范

以下均为虚构示例，落地前须逐项对照目标仓库核实替换（分层仓工程先例见 `SRC-055`）。建议上限仅作删减提醒，无最低配额。

**1. 代码工程（根建议 12 行内）**

```md
# 接口与生成物
- 改客户端接口时编辑 api/spec.yaml；client/gen/ 在构建时重写，勿手改。
- 在仓库根运行 make contract，确认客户端重建且契约用例实际执行；make test 仅覆盖单元测试。
```

**2. Monorepo 父子层（根建议 18 行内，子层 10 行内）**

```md
# 跨包变更
- 改 packages/schema/ 时在仓库根运行 pnpm check:consumers；包内测试不加载下游应用。
- 修改 services/pay/ 前先读 services/pay/AGENTS.md。
```

`services/pay/AGENTS.md`：

```md
# 支付回放
- 改回调处理时在 services/pay/ 运行 pnpm test:replay；默认测试跳过录制样本。
- 新增样本同步更新 fixtures/index.json，确认回放日志列出新增编号；失败时保留现有录制并报差异。
```

**3. 科研与实验复现仓库（根建议 16 行内）**

```md
# 复现实验
- 复算主表时沿用 splits/v3.json 划分；重新抽样的结果单列。
- 每次训练使用新运行编号写入 runs/，复用编号会续训旧检查点。
- 汇总前比对基线与本次清单的划分哈希和随机种子，任一不同即暂停合并并标明差异。
```

**4. 硬件与固件控制仓库（根建议 12 行内）**

```md
# 硬件安全与构建
- 烧录与上电脚本须先核对目标板次（rev-b / rev-c）与引脚映射，禁止自动执行真实烧录命令。
- 改控制环逻辑后在仓库根运行 make sim-test 做离线在环仿真；仅改板级配置须补跑引脚冲突检查。
```

**5. 学术论文手稿仓库（LaTeX / BibTeX，根建议 12 行内）**

```md
# 手稿与主表真源
- 主实验表由 scripts/make_tables.py 从 results/ 原始日志生成，禁止手改 tables/*.tex 中的数值。
- 投稿冻结目录 camera-ready/ 只读；正稿编译用 latexmk -pdf main.tex，校验无未定义引用告警。
```

**6. 博客 / 内容站点与技能仓库（根建议 12 行内）**

```md
# 源稿、构建与独立验收
- 改文章仅编辑 content/，public/ 为构建产物勿手改；线上发布命令须明确授权后执行。
- 技能包修改引用后，单独复制该技能目录到隔离空目录运行校验；改描述后用一正一近邻反例复核路由。
```

## 分层覆盖与生成刷新

### 何时分层判断

| 情形 | 放置策略 |
|---|---|
| 全仓共用，或选择子目录前必须知道 | 根入口保留一次；仅影响某子树的多包规则放最近共同祖先 |
| 只有一条短例外，或十个包仅包名不同 | 在父层写条件句或参数化入口，目录数量不构成拆分理由 |
| 稳定子树有 ≥2 条常一起用的独有动作，他处不用，且能验证宿主按路径加载 | 建子目录规则；父层仅留发现提示，移走旧细节 |
| 单条规则但选错会覆盖数据或触发高代价动作 | 先保操作前可见：在根留触发与止损条件，长流程按需下放 |
| 同一路径仅发布等低频任务需要多步流程 | 按任务条件指向现有操作说明或做成独立技能，勿再增目录层 |
| 准备建第三层目录规则 | 先删重与外移低频流程，禁止仅为缩短父文件而机械拆分 |

父层写清默认范围，子层仅写差异。若父层写“所有包跑 A”，子目录只写“跑 B”，不能凭子目录位置推定豁免，须先核对父层是否授权替代；无法裁决时列出冲突并保留原文。

### Codex 目录加载链与预算陷阱（`SRC-014`）

排查 Codex 规则失效时，先画两条路径：**项目根到启动目录**（预测自动加载链）与**项目根到待改文件父目录**（差集最容易漏读），并分开记录磁盘存在、预计加载、观察加载与实际执行；多目标路径分别裁决，禁止把子目录豁免扩到兄弟目录。

1. **全局层**：取 `CODEX_HOME`（默认 `~/.codex`）中首个非空的 `AGENTS.override.md` 或 `AGENTS.md`。
2. **项目根**：从当前工作目录向上找最近项目标记（默认 `.git`，可由 `project_root_markers` 调整；空数组止于当前目录）。
3. **同层择一与跨层累积**：从根逐层到工作目录，每层依次查 `AGENTS.override.md` → `AGENTS.md` → `project_doc_fallback_filenames`，**同层 override 整文件替代普通文件**（未冲突命令也会随之消失）。
4. **32 KiB 共享预算**：`project_doc_max_bytes` 默认 32,768 字节，沿链共享扣减；超限会被截断或跳过叶层。拆分同链文件不省总字节，应缩短共同前缀并把低频细节外移。
5. **空 override 陷阱**：项目层按文件名选中空的 `AGENTS.override.md` 后，可能把同层普通 `AGENTS.md` 遮住而自身无正文（版本敏感，须按实装核实）。恢复时应按授权移走覆盖文件，勿靠清空内容恢复。

### 生成文件与手写段刷新（`SRC-039`）

- **先判归属**：只要存在生成脚本、清单或历史标记任一托管线索，先核实所有权——**已知受托管却缺标记时禁止自动替换**；仅在确认无托管线索时按手写文件最小修改，首次新建不预埋生成框架。
- **整文件生成**：只改生成源；长期保留的手写规则放到生成器支持的输入或包含文件。若现有输出含来源不明的手改，先与旧源渲染比对保住差异再刷新；无法还原时交差异建议，保留现场。
- **局部生成**：核实同名起止标记各出现一次且顺序正确、无嵌套或示例伪标记后，只替换唯一匹配区间内部；标记缺失、重复、交叉或块内疑似手改时立即停止自动替换，不用标题猜边界，块外字节与换行原样保留。
- **幂等验收**：允许刷新时确认源与副本一致、手写段与换行未漂移、二次刷新差异为空，且自动扇出前核实全部目标均已获批；区分“磁盘已更新”与“重启会话后实际已加载”。

## 多宿主兼容与核心适配

### Core–Adapter 单一正本架构（`SRC-004`）

避免在 `AGENTS.md`、`CLAUDE.md`、`.cursor/rules/`、`.devin/rules/`、`.windsurf/rules/` 之间拷贝同一套规则。既有 `CLAUDE.md` 或生成模板为权威源时，未经授权不迁源、不强建第二份正文；新建且无既有约定时采用**单一核心正本 + 薄适配器（≤15 行）**：

- **Layer 0 核心正本**：全仓通用契约写根 `AGENTS.md`，目录级规则写 `<subdir>/AGENTS.md`，技能正本放 `.agents/skills/<name>/`（目录级分域原生跨主流宿主，优于私有 glob）。
- **公共预算提醒**：根 `AGENTS.md` 建议同时保持 **≤200 行** 与 **≤8–10 KB**（行数、UTF-8 字节与字符数分别统计、不互相换算），既留足 Claude Code 约 200 行注意力推荐线与 Devin Local / Antigravity 单文件上限余量，又为子目录链留出 Codex 32 KiB 空间。
- **Layer 1/2 薄适配器**：当目标宿主不原生发现正本、需跨目录按扩展名匹配或存在独立调用策略时，采用薄导入（如 1 行 `@AGENTS.md`）或确定性同步脚本并在产物顶部标注来源；若目标宿主不支持等价路径限定，保留前置保护并单列未迁项。

### 六宿主指令与技能加载对照（`SRC-010`、`SRC-014`、`SRC-018`、`SRC-019`、`SRC-021`、`SRC-022`）

| 宿主 | 主指令文件与层级 | 作用域/条件规则与 `AGENTS.md` 支持 | 覆写/截断与高发陷阱 | 技能目录与手动触发 |
|---|---|---|---|---|
| **Claude Code** | 全局 `~/.claude/CLAUDE.md` + 祖先链 `CLAUDE.md`/`CLAUDE.local.md` 启动串联；子目录按读写懒加载；Auto memory（`MEMORY.md`）按仓跨 worktree 共享 | `.claude/rules/*.md`（仅认 `paths:` glob）；原生回退读 `AGENTS.md`（仅当启动工作目录及全部祖先目录均无 `CLAUDE.md`/`.claude/CLAUDE.md`/`CLAUDE.local.md` 时生效，`~/.claude/CLAUDE.md`、组织 managed `CLAUDE.md` 与 `.claude/rules/` 不计入遮蔽检查）；共存须显式 `@AGENTS.md` 或改配 `claude-md-and-agents-md`（自动去重 `@AGENTS.md`/软链） | **不读取** `AGENTS.local.md`、`AGENTS.override.md` 或 `.agents/` 目录下任何文件；`@import` 最多 4 跳且**启动全量展开不省 token**；`sed -i` 等 shell 不触发子目录懒加载与 `paths:`；Auto memory 默认仅加载前 **200 行或 25 KB**；`CLAUDE.md` 建议 ≤200 行 | `.claude/skills/`（全局 `~/.claude/skills/`）；手动 `/<name>` |
| **OpenAI Codex** | 全局 `~/.codex/AGENTS.md` + 根→CWD 自上而下拼接 | 目录级 `AGENTS.md`；原生主标准 | 同层 `AGENTS.override.md` 整文件替代 `AGENTS.md`；默认 32 KiB 链总预算 | `.agents/skills/`（全局 `~/.agents/skills/`）；手动 `$<name>` 或 `/skills` |
| **Grok Build（原 Cursor）** | 根与子目录 `AGENTS.md` + `.grok/rules/` / `.cursor/rules/*.mdc` | 原生支持 `AGENTS.md`；`.mdc` 四态加载（见下表） | 桌面 IDE 仅认 `.cursor/rules/*.mdc` 而忽略纯 `.md`，但 **Grok Build TUI 会读取 `.grok/rules/`、`.cursor/rules/` 与 `.claude/rules/` 下全部 `*.md` 并在每次会话全量加载**——勿放非 `.mdc` 说明稿；勿与 `alwaysApply: true` 重复写 `AGENTS.md` | `.cursor/skills/`、`.agents/skills/`（兼容 `.claude/skills/`）；手动 `/<name>`，规则 `@<rule>` |
| **Devin Local（原 Windsurf）** | 根与子目录 `AGENTS.md` + `.devin/rules/*.md`、`.devin/global_rules.md`（全局 `~/.devin/`） | 原生支持 `AGENTS.md`（根 `always_on`，子目录 `<dir>/**`）；`.md` 四态 `trigger`；默认兼容导入 `.windsurf/rules/*.md`、`.windsurf/global_rules.md` 与 `.windsurfrules` | **`.devin/rules/` 与旧 `.windsurf/rules/` 并存会双份加载**；旧 Windsurf 规则存在单文件 12,000 字符（全局 6,000 字符）截断上限，具体限额按实装版本冒烟确认 | `.windsurf/skills/`、`.agents/skills/`；手动 `@<name>` |
| **Antigravity / Orca** | CWD→`.git` 根向上遍历 `AGENTS.md`/`GEMINI.md`（按真实路径去重；Gemini CLI 于 `2026-06-18` 过渡至 Antigravity CLI，`SRC-021`） | 原生支持 `AGENTS.md`；`.agents/rules/*.md`、`rules.json`；支持 `@[label](path)` | 单文件 24 KB 截断；总规则 20k tokens 超限降级为路径指针；忌 `GEMINI.md` 与 `AGENTS.md` 重写两份 | `.agents/skills/` 与 `.agents/skills.json`；对话点名或宿主选择 |
| **OpenCode** | 全局 `~/.config/opencode/AGENTS.md` + **CWD → 逐级父目录 → 根 `AGENTS.md`（由近到远）** | 原生支持 `AGENTS.md`（缺省回退 `CLAUDE.md`）；`opencode.json` `instructions`；`OPENCODE_DISABLE_PROJECT_CONFIG=1` 跳过项目发现但保留全局 | 拼接顺序“由叶到根”与 Codex“由根到叶”相反且**不做冲突裁决**；在 `$HOME` 内向上至 `$HOME`、在 `$HOME` 外止于项目根；忌依赖远程 HTTP 规则承载核心契约 | `.opencode/skills/`、`.agents/skills/`、`.claude/skills/`；`@` 或 `/skills` |

> **扩展宿主 `AGENTS.md` 收敛简注**：**GitHub Copilot**（`.github/copilot-instructions.md` + 任意目录 `AGENTS.md`，`SRC-020`）、**Cline**（`.clinerules/` + `paths:` + `AGENTS.md`，`SRC-024`）、**Zed**（以 `AGENTS.md` Instructions + Skills 取代旧 Rules，`SRC-025`）与 **JetBrains Junie**（`.junie/AGENTS.md` / 根 `AGENTS.md` / `~/.junie/AGENTS.md`，`SRC-026`）均已原生收敛到 `AGENTS.md`，无需单独维护副本。

### Grok Build（原 Cursor）`.mdc` 与 Devin Local（原 Windsurf）四态映射

| 语义模式 | Grok Build / Cursor `.cursor/rules/*.mdc` | Devin Local / Windsurf `.devin/rules/*.md` | 成本 |
|---|---|---|---|
| 常驻 | `alwaysApply: true` | `trigger: always_on` | 每轮全量（仅放极简底线） |
| 按路径 | `alwaysApply: false` + `globs: [...]` | `trigger: glob` + `globs: ...` | 命中路径加载（确定性高） |
| 模型判断 | `alwaysApply: false` + 仅 `description` | `trigger: model_decision` + `description` | 常驻摘要，按需拉正文 |
| 仅手动 | `alwaysApply: false`（无 `globs`/`description`） | `trigger: manual` | 零常驻，仅 `@rule` 触发 |

### 最小兼容契约与软链/沙箱红线

1. **无脆弱软链**：不提交整目录软链（如 `.claude/skills -> ../.agents/skills`）或跨仓外链——部分扫描器忽略软链目录，Windows/`core.symlinks=false` 会退化为纯文本，多路径双扫易重复索引，沙箱常以 `EPERM` 拦截工作区外软链。跨宿主同步优先用 1 行 `@AGENTS.md`、声明式清单（`skills.json`/`opencode.json`）或确定性同步脚本。
2. **调用语法解耦**：可移植正文中统一称呼规范技能名（如“调用技能 `agent-instructions`”），不写死单一宿主的 `/`、`$` 或 `@` 前缀。
3. **个人覆写隔离**：`CLAUDE.local.md` 与 `AGENTS.override.md` 不入库，纳入 `.gitignore`；跨 git worktree 的个人偏好优先使用全局配置或显式导入。

### 宿主安装态 6 项冒烟自检

1. **单一正本核对**：确认 `AGENTS.md` 为唯一正文源，适配器未手抄大段正文。
2. **三维预算核对**：分别统计行数、UTF-8 字节与非空白字符数，确认未触及目标宿主上限。
3. **加载边界实测**：新会话中分别用一条应命中与一条近邻非命中任务验证加载（glob 规则另测范围外路径）。
4. **手动入口实测**：用目标宿主原生语法手动调用一次。
5. **隔离独立实测**：把技能单目录复制到隔离空目录，从不同工作目录验证链接与脚本可达。
6. **配置与扫描校验**：如使用 Claude Code/Codex，确认技能未被软链吞掉且外部导入未静默失败。
