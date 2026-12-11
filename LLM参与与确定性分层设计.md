# LLM 参与与确定性分层设计

> 背景：Test Brain 的配置与逻辑以结构化数据存于 `kb/`，由 LLM（Agent）经 MCP 访问。MCP 工具层是确定性代码，无法调用 LLM——那么逻辑中"需要智能"的部分放在哪里？本文记录该问题的分析与设计结论。

## 1. 问题定义

落地一个新系统时，配置的本质只有三类：**Adapter 对接、KB 元数据条目、环境变量凭据**。这些全部是结构化数据，MCP 工具层按确定性逻辑读取和执行。

但流程逻辑中存在**语义判断点**，例如：

- 判断某条记录"算不算提测单"；
- 从自由文本中抽取责任人、产品名；
- 对 Agent 推断的关系边做合理性评估；
- 周报措辞与格式裁剪。

这些步骤机械规则判不了，而 MCP 工具（stdio 子进程）背后没有 LLM 可用。

## 2. 为什么 MCP 之后不应有 LLM

MCP 工具层（`server/`、`adapters/`）承担门禁体系的地基，在其内部嵌 LLM 会破坏三个根基：

| 根基 | 被破坏的方式 |
|---|---|
| **G1–G6 门禁是确定性代码** | 门禁结论变成概率性输出，"逐条确认""硬拦截"全部失效 |
| **三源审计靠可复现** | `tool-calls.jsonl` 的 args/result 必须是确定性代码产物，嵌 LLM 的结果无法复现、无法审计 |
| **无循环依赖** | MCP server 是 Agent 的被调方，若其执行中反调 LLM，等于 Agent 调 Agent，token/超时/权限边界全部模糊 |

## 3. 当前框架中 LLM 实际参与的位置

智能环节不是被消灭了，而是被刻意分配在**两个位置**：MCP 之前的 Agent 回合（主战场），以及确定性层遇到语义问题时把控制权交回（先例：schema 漂移二分）。

| 环节 | 谁做智能 | 协作方式 |
|---|---|---|
| 口述录入、条目生成、字段澄清 | Agent（MCP 之前） | `kb_ingest` 只留档原文，理解与结构化由 Agent 完成，`kb_propose` 提交的已是加工过的提案 |
| 推断关系边 | Agent | 工具只存 `inferred` 标记，"这两条目有无关系"由 Agent 判断 |
| Schema 漂移分级 | 机械规则 + 交回 | `rules.yaml` 分 `auto_ok`（代码判，自动吸收留痕）与 `needs_human`（标 stale 报告，判断交回 Agent/人）——确定性层遇语义问题的既有先例 |
| 周报汇总、格式裁剪 | Agent | `scripts/weekly_report.py` 只做确定性取数聚合，措辞由 Agent 按 KB 留档规范生成 |

## 4. 分层图：确定性 vs LLM 参与

### 4.1 总体分层

```mermaid
flowchart TB
    subgraph AGENT["🧠 LLM 层（智能，MCP 之前的 Agent 回合）"]
        U["用户自然语言"]
        A1["理解/结构化<br/>口述 → 条目提案"]
        A2["语义判断<br/>推断边 / 记录归类 / 文本抽取"]
        A3["措辞生成<br/>周报 / 报告 / SOP 讲解"]
        A4["确认决策<br/>审阅 confirm_steps 并批准"]
        U --> A1 --> A2 --> A3 --> A4
    end

    subgraph MCP["⚙️ 确定性工具层（MCP Server，stdio，无 LLM）"]
        T1["查询工具<br/>kb_search / kb_get / kb_trace"]
        T2["维护工具<br/>kb_ingest / kb_propose / kb_commit"]
        T3["取数 data_fetch<br/>分页聚合 + G6 检查"]
        T4["任务引擎<br/>task_preview → token → task_run<br/>G4/G5 硬拦截"]
        T5["健康检查<br/>schema 快照比对"]
    end

    subgraph GATE["🚧 门禁层（纯确定性规则）"]
        G["rules.yaml：G1–G6<br/>权限矩阵 / 不可变字段 / 违规降级"]
    end

    subgraph IO["🔌 对接层（纯确定性插件）"]
        AD["adapters/<br/>feishu / http / browser"]
    end

    subgraph EXT["🌐 业务系统（数据本体，永不落 KB）"]
        B["飞书 Base / GitLab / Jenkins / SVN"]
    end

    AGENT -- "MCP 工具调用（结构化参数）" --> MCP
    MCP -.-> GATE
    MCP --> IO --> EXT
    AGENT -. "预览暂停点<br/>交回判断" .-> AGENT
```

### 4.2 一次执行的参与划分（以"执行任务模板"为例）

```mermaid
sequenceDiagram
    participant U as 用户
    participant A as 🧠 Agent（LLM）
    participant M as ⚙️ MCP 工具层（确定性）
    participant AD as 🔌 Adapter（确定性）
    participant S as 🌐 业务系统

    U->>A: 口述任务需求（自然语言）
    Note over A: 【LLM 参与】理解意图、选择 task 模板、<br/>填 inputs 参数、拟定 confirm_steps
    A->>M: task_preview（结构化参数）
    M->>M: G4 顺序校验、G1 边界校验（纯代码）
    M-->>A: 干跑结果 + 待确认写操作清单
    Note over A: 【LLM 参与】向用户呈现、解释风险<br/>U->>A: 确认/修改
    A->>M: task_run（携带 preview token + 确认结果）
    M->>AD: 逐步调用 readonly/write action（G5 逐条校验）
    AD->>S: 真实调用（凭据由环境变量注入）
    S-->>AD: 数据/结果
    AD-->>M: {ok, data, meta}
    M->>M: 审计 append-only 写 runs/（纯代码）
    M-->>A: 执行结果
    Note over A: 【LLM 参与】汇总结论、生成人读报告措辞
    A->>U: 报告（附引用条目与快照，P6 溯源）
```

### 4.3 语义判断点的归属决策

```mermaid
flowchart LR
    Q["流程中某步骤<br/>需要判断"] --> D{"能否用机械规则判定？"}
    D -- "能（字段比对/枚举/阈值）" --> CODE["留在确定性层<br/>adapter action / 健康检查 auto_ok"]
    D -- "不能，需要语义理解" --> F{"判断频率与形态？"}
    F -- "低频 / 开放式" --> MODE_A["模式 A：回合间编排<br/>步骤标 kind: llm_step<br/>task_preview 暂停交回 Agent"]
    F -- "高频 / 格式固定的窄判断" --> MODE_B["模式 B：MCP 内嵌受控 LLM<br/>prompt 模板登记进 KB 可审计<br/>结果标 origin: llm_inferred<br/>不得穿透 G5 确认<br/>须在 rules.yaml 白名单豁免"]
```

## 5. 三种处理模式详述

### 模式 A：回合间编排（推荐，零框架改动）

LLM 步骤表达为 KB 里的结构化标记：

- task/activity 条目中，步骤声明 `kind: llm_step` + 所需上下文引用；
- `task_preview` 跑到该步时暂停，把待判断内容作为预览输出交给上层 Agent；
- Agent 用自身 LLM 完成判断后，把结果作为参数继续 `task_run`。

智能在 Agent 侧，门禁与审计不破——每次判断本身也留痕（判断结果随 task_run 参数进入 `runs/` 审计）。

### 模式 B：MCP 内嵌受控 LLM 调用

server 后端直接调 LLM API（`demo_agent.py` 已有先例）。可行但必须满足全部约束：

1. prompt 模板登记在 KB（可审计、可版本管理）；
2. 结果标注 `origin: llm_inferred` 写入 runs；
3. LLM 输出**不得直接穿透 G5 写操作确认**；
4. 在 `rules.yaml` 中显式白名单豁免（否则违反"MCP 后无 LLM"原则）。

适合高频、格式固定的窄判断（如字段抽取），不适合开放判断。

### 模式 C：禁止 MCP 后调 LLM（作为硬原则）

建议写进 `kb/rules.yaml`：**MCP 工具层不得隐式调用 LLM；需要语义判断的步骤必须显式声明并交回 Agent 回合。** 模式 B 若启用，须按白名单豁免流程单独批准。

## 6. 结论

| 要点 | 结论 |
|---|---|
| 智能的主战场 | Agent 回合（MCP 之前）：理解、推断、措辞、确认 |
| 确定性层的职责 | 门禁、审计、取数、执行、健康检查——全部可复现、可拦截 |
| 语义判断点 | 必须显式分类：机械可判的留在代码层；开放的标 `llm_step` 走回合间编排（模式 A）；高频窄判断才考虑内嵌 LLM（模式 B）且需规则豁免 |
| 设计红线 | MCP 工具层不得隐式调用 LLM（建议固化为 rules.yaml 原则） |
