# <Context / Project Name>

<1–2 句说明该作用域覆盖的领域边界与存在原因。>

## Language

**<规范术语 A>**:
<1–2 句定义它是什么（本质与边界），不写实现细节。>
_Avoid_: <易混别名 1>, <易混别名 2>

**<规范术语 B>**:
<1–2 句定义它是什么。>
_Avoid_: <易混别名>

<!-- 科研/论文仓可改用 NOTATION.md 紧凑符号表（符号 | 中英术语 | 边界定义 | 定义域/量纲 | Avoid | 1-token 代码/宏键）。
多作用域仓库在根目录按需创建 GLOSSARY-MAP.md：
# Glossary Map

## Scopes
- [Ordering](./packages/ordering/GLOSSARY.md): 接收并跟踪客户订单
- [Billing](./packages/billing/GLOSSARY.md): 生成账单并处理收款

## Cross-Scope Interfaces & Intentional Homonyms
- **Ordering → Billing**: Ordering 发出 `OrderPlaced` 事件，Billing 消费以开票
- **Intentional Homonym**: 若同一词在不同作用域合法代表不同含义，在此明示隔离、禁止全局替换
-->
