# 可选领域术语表与科研符号契约（零默认税）

> 适用时机：用户明确要求新建、审计或修订领域术语表（`GLOSSARY.md`、`GLOSSARY-MAP.md`）或科研符号表（`NOTATION.md`、`notation.tex`）；或在设计、代码、论文讨论中暴露出真实的术语歧义、近义词混用或符号撞车。
> 非触发边界：日常编码、写文档或记录普通决策时**仅读取**现有术语表以统一措辞，不触发本流程；常规决策记录绝不强行新建或要求填写术语表。

## 一、路径无关 4 步探测协议

启用术语分支后，按固定顺序寻找单一事实源，严禁硬编码 `src/<ctx>/GLOSSARY.md`：

1. **读显式指针**：先查根目录或文档目录说明（如 `AGENTS.md`、`docs/README.md`）是否声明了术语/符号表位置，或存在作用域索引文件（`GLOSSARY-MAP.md`、`docs/glossary-map.md`、`docs/notation-map.md`）。
2. **就地沿用既有权威源（零影子副本）**：
   - 工程仓常见：`GLOSSARY.md`、`docs/GLOSSARY.md`、`docs/glossary.md`、`docs/terminology.md`，或子包/子模块下的 `*/GLOSSARY.md`（兼容 `src/`、`packages/`、`services/`、`crates/`、`modules/`）。
   - 科研/论文仓常见：`NOTATION.md`、`docs/notation.md`、`docs/terminology.md`、`paper/notation.md`，以及 LaTeX 权威符号文件（`paper/notation.tex`、`macros.tex`、`symbols.tex`）。
   - **LaTeX 单一事实源原则**：若论文仓已用 `notation.tex` 或 `macros.tex` 维护符号表，直接以其为真相源核对与修订，不在旁另建重复 Markdown 副本（仅当存在跨论文/跨代码概念边界且 `.tex` 无法承载时，在 `docs/notation.md` 记录概念边界并链接 `.tex`）。
3. **征询后惰性创建**（仅当无既有文件且用户确认新建时）：
   - 单上下文软件仓：`GLOSSARY.md`（或全文档归于 `docs/` 时放 `docs/GLOSSARY.md`）；
   - 多上下文软件仓/Monorepo：根部 `GLOSSARY-MAP.md` 索引各上下文实际位置；
   - 单论文/单课题科研仓：`docs/notation.md`（无 `docs/` 时放根部 `NOTATION.md`）；
   - 多论文/多子课题科研仓：`docs/notation-map.md` 或 `GLOSSARY-MAP.md`。
4. **作用域判定**：多作用域下按当前修改文件与讨论主题定位归属；归属不清先问用户，不猜测。

## 二、术语入表三门槛与反过矫五红线

### 入表三门槛（同时满足才收录，理论依据见 `SRC-002`、`SRC-039`–`SRC-042`）

1. **项目/领域专属**：属于本项目特有的业务边界、架构概念或研究符号，非通用编程词（如 `timeout`、`retry`、`error`、`helper`、`cache`）或未特化的标准教科书术语；直接沿用外部行业标准或论文定义且未收窄口径时，直接链接原规范而不重复造轮子，仅在特化或收窄边界时入表并写明差异（`SRC-047`）。
2. **真实歧义或漂移**：已观察到近义词混用（如 `Account` / `Customer` / `User`）、同词多义（如部分取消 vs 整单取消）、代码与文档/论文定义冲突，或符号撞车（如 $T$ 同时指温度与步数）。
3. **跨会话复用价值**：若不写明边界，后续维护者或协作者易按错误口径改代码、定接口或写结论。

### 反过矫五红线

1. **歧义阻断再轻提示**：仅当术语歧义直接阻碍某条决策理解或验收时，用一句话询问是否单独登记，不顺手建表。
2. **只读审计不写盘**：审计或诊断请求只输出冲突位置、证据与建议定义，0 写文件。
3. **新建必经确认，已有按权即时精修**：无既有术语表时不静默新建；已有术语表且获写入授权时，概念定案后即时更新对应词条。
4. **严禁实现细节与推导渗入**：只存“是什么、边界在哪、禁用别名（及科研符号/量纲/单个无空白代码键或宏名）”；绝不写表结构、接口字段、算法步骤、实验超参表或数学推导。
5. **跨作用域合法同形词禁止全局统一**：同一词或符号在不同上下文/章节合法代表不同概念时，在索引表中显式标注并隔离，禁止盲目全局查找替换（`SRC-042`）。

## 三、四项主动建模动作（`SRC-002`、`SRC-041`）

| 动作 | 软件工程仓表现 | 科研/论文仓表现 |
|---|---|---|
| **1. 对照表质询冲突** | 指出讨论用词与既有定义矛盾，要求拍板口径 | 指出消融说明把 `Silver Label` 称作 `ground truth` 与约定冲突 |
| **2. 收敛模糊与近义词** | 拆清 `Account` 究竟指 `Customer` 还是 `User`，定唯一规范词与 `_Avoid_` | 拆清 “baseline” 是未微调基座还是去 KL 消融版并分别命名 |
| **3. 边界场景压测** | 优先围绕关键状态跃迁事件（Domain Events）与讨论卡壳热点（Hotspots，`SRC-044`–`SRC-045`）构造临界反例（如部分发货后取消）逼出精确边界 | 围绕数据切分与标签流转热点构造临界样本（分布内输入 + 标注噪声）逼出归类边界 |
| **4. 代码/正文双向核验** | 对照源码校验：代码只支持整单取消但口头声称支持部分取消 | 对照训练脚本校验：论文写 $\lambda_{\text{kl}}$ 乘在 KL 项，代码却在除 batch 后再乘 |

## 四、同源双态极简格式

### 形态 A：软件领域术语表（`GLOSSARY.md`）

每条 1–2 句，采用“上位属概念 + 关键边界特征”定义**它是什么**，**禁止循环定义**与**纯负向定义**（只写“不是 X”不写“是什么”，`SRC-046`）；`_Avoid_` 明确列出已弃用旧名（附指向新词）与易混禁用词；若源于重大架构取舍，可附一行决策链接：

```markdown
# Ordering

接收、校验并跟踪客户订单，直至进入履约环节。

## Language

**Order**:
客户在约定价格下对一组商品条目作出的已确认购买承诺。
_Avoid_: Purchase, transaction, cart

**Customer**:
下单并持有计费关系的个人或组织。
_Avoid_: Client, buyer, account
```

### 形态 B：科研符号与术语约定表（`NOTATION.md` / `docs/notation.md`）

`Code / Macro Key` 列仅限 **单个无空白规范标识符**（代码变量键或 LaTeX 宏名二选一，如 `eval.temp` 或 `\temp`），专门防止论文符号与代码变量漂移，严禁塞入推导与超参取值表：

```markdown
# Project Terminology & Notation

覆盖论文手稿与训练/评测代码的共享符号与核心概念口径。

## Symbols & Quantities

| Symbol | Term (中 / EN) | Definition & Boundary | Domain / Unit | Avoid / Confusable | Code / Macro Key |
|---|---|---|---|---|---|
| $\tau$ | 温度参数 (Temperature) | Softmax 采样缩放系数，仅用于推理阶段 | $(0, 2]$, 无量纲 | $T$（保留给步数） | `eval.temp` |
| $T$ | 序列步数 (Horizon) | 单条轨迹允许的最大交互步数 | $\mathbb{Z}^+$, steps | $L$（保留给损失） | `env.max_steps` |

## Concept Boundaries

**Silver Label**:
由启发式规则或教师模型生成的弱监督标签；绝不混入人工金标测试指标。
_Avoid_: Ground truth, pseudo-gold
```

### 多作用域索引与同形异义保护（`GLOSSARY-MAP.md` / `docs/notation-map.md`）

跨作用域同形词或争议定名可附 1 个极简出处锚点（如对应 ADR 编号或外部标准号，`SRC-048`），既保多上下文合法共存，又便于回溯拍板依据：

```markdown
# Glossary / Notation Map

## Scopes
- [Core](./docs/notation.md): 跨课题共享的评测指标与数据集切分定义
- [RL Control](./experiments/rl/NOTATION.md): 强化学习轨迹、奖励与控制符号
- [Thermo Model](./theory/thermo/NOTATION.md): 热力学状态变量符号

## Cross-Scope Interfaces & Intentional Homonyms
- **RL Control ↔ Core**: 共享 `Episode`、`Eval Split` 定义
- **Intentional Homonym (`T`)**: `Thermo Model` 中 $T$ 为绝对温度（K）；`RL Control` 中 $T$ 为轨迹步数（steps，见 `ADR-0006`），各自局部有效，禁止跨作用域全局替换。
```

## 五、术语变更分级与决策轨联动

| 变更级别 | 触发场景 | 处理方式 |
|---|---|---|
| **仅定名 / 澄清边界 / 补 `_Avoid_`** | 未改变数据模型、接口或实验口径 | 仅更新术语/符号表 |
| **术语改名或弃用** | 更改既有规范词 | 旧词移入 `_Avoid_`（或标明弃用指向新词），提示受影响的活跃代码与文档引用；**绝不回写已封存历史决策正文** |
| **实体拆分/合并引发高切换成本变更** | 如拆分 `Account` 改变所有权、API 语义或评测口径 | 联动进入决策轨：过入库三门槛新建/更新决策记录并与术语表双向互链 |
