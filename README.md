# Test Brain — Agent 自维护的测试知识库

Test Brain 是一个由 LLM Agent（通过 MCP 接入）自主维护的组织级测试知识库。它本身**不存储任何工作数据本体**，只登记"数据在哪里、如何获取、彼此如何流转"，是一份"数据地图 + 流程地图"式的元数据库。任意 Agent 读取同一份知识库后，即可介绍现状、讲解测试方法、执行测试任务、取数分析并出报告。

## 什么是"Agent 自主维护"

知识库的日常录入、更新、校验、保鲜由 Agent（LLM）主动完成，而不是靠人工编辑文件。具体拆解为三层含义：

1. **Agent 是写入的一等公民**——用户只需用自然语言描述，Agent 负责转成结构化条目、写入 `kb/intake/` 原文留档、走 `kb_commit` 落盘；日常 schema 同步、快照更新、关系边推断都由 Agent 经 MCP 工具完成。
2. **"自主"不等于"放任"**——Agent 会犯错、会编造，所以自主维护的前提是被 G1–G6 门禁治理：只存引用不存本体、推断边默认标 `inferred` 待确认不得自行升级为事实、写操作与任务执行必须显式确认。Agent 自主干活，但每一步都被规则拦截和留痕，错了可审计、可回查。
3. **自主发现知识过时**——Agent 定期跑健康检查（`kb_healthcheck`），将真实系统 schema 与本地快照基线比对：新增字段自动吸收并留痕，破坏性变更自动标 `stale` 并报告等待人工确认。知识库的"保鲜"也是 Agent 自驱动循环的一部分。

一句话总结：**人负责说需求和做确认，Agent 负责录入、更新、校验、保鲜的全部执行。**

## 能做什么

任意 Agent 接入 MCP 后，同一个知识库支撑六类场景：

| 场景 | 怎么做到 |
|------|---------|
| 🧭 **介绍现状** | 流程条目 + 现场取数，用真实数据回答"我们现在的测试是什么样" |
| 📖 **讲解如何测试** | 活动条目给出输入、动作、输出、判据，附 SOP 外链，人和 Agent 都能照着做 |
| 🚀 **指导开展工作** | 按流程阶段给出该做什么、用哪个系统、完成标准是什么 |
| ⚙️ **执行测试任务** | 任务模板经适配器真实执行，写操作逐条确认，全程留审计 |
| 📊 **取数分析出报告** | 血缘边告诉 Agent 哪些数据源要合并，报告登记外链并记录引用来源 |
| 🧠 **辅助设计决策** | 沿 `validates` / `feeds` 边算影响面：改一个接口，牵动哪些用例和报表 |

## 演示：一段真实会话能做到什么

以下全部来自真实会话（模型由 TRAE 会话提供，系统只提供 MCP 能力）。每段是「你说的一句话 → 系统背后做的事 → 你得到什么」。

### 1. 一句话查全貌

**你说**：「kb_summary 看看知识库全貌」
**得到**：5 个数据源、12 个数据集、2 个流程、8 个产物、37 条关系边的一览——不用记住任何表名或链接。

### 2. 自然语言查真实业务数据

**你说**：「列出这个月提测的'集成测试'测试活动」
**系统**：知识库检索定位到测试活动跟踪表 → 走飞书适配器现取 575 条真实记录（自动翻页）→ 按提测类型+月份过滤。
**得到**：45 条提测单清单，附状态/结果/提测人统计——数据本体不落盘，每次都是现取（P1）。

**你说**：「今天有新的提测吗？」
**得到**：「没有。最近一笔是昨天 12-08 的 6 条。」——5 秒回答一个以前要打开 Base 翻表的问题。

### 3. 问流程，答案永远来自留档规范

**你说**：「如何完成一次提测？」
**系统**：`kb_howto` 命中 `flow.dms.test-submission`（管理员口述留档过的团队规范）。
**得到**：提单→提单确认→测试执行→缺陷回归四步完整 SOP，含必填字段、表单入口、状态流转。**不是模型的猜测，是 KB 里逐字留档的规范**——换任何模型、任何新同事来问，答案一致。

### 4. 口述即录入（治理机制演示）

**你说**：「团队实际的提测规范如下：①提单……」+ 口述三四段流程规则
**系统**：原文逐字留档 → 生成条目提案（标注哪些是原文明说、哪些是推断）→ **停下来请你确认** → 确认后才落盘。
**演示点**：过程中你随口纠正「测试提测表单就是测试活动跟踪表的表单视图」「owner 是我」，系统把这些澄清吸收进条目而不是猜。这就是三层写入门禁（留档→提案→人工确认落盘）。

### 5. 连真实系统都能改（带门禁的写操作）

**你说**：「旧命名不规范的活动记录表，去活动跟踪表 URL 字段找证据，能匹配上的把 TA 号补到表名上」
**系统**：扫描 582 条活动的 URL 字段找硬证据（只找到 1 个 table_id 级引用）→ 实现改名 action → 逐条列出待改清单**等你确认** → 确认后真实改了 3 张飞书表的表名、回写 2 条 URL 字段 → 全程留痕。
**演示点**：证据分级（硬证据/文本相似/无证据）、权限不够时明确报错而不是硬闯、写操作必须逐条确认（G5）。

### 6. 关系网络与画图

**你说**：「把 dataset 全部列出来，标出他们的关系，画图」→「关系线不要穿过实体」→「把其他 source 也画进去」
**得到**：从 9 表内部关系图，迭代到包含 TQZD 组织、GitLab、Jenkins、SVN 的全局架构图——图不是装饰画，每条线都对应 KB 里一条有出处的关系边。

### 7. 把流程变成可执行的

**你说**：「增加一个流程：写测试组周报。1.在进度表筛选本周进度按任务名分组……」
**系统**：流程落盘为 `flow.dms.weekly-report` → 立即真实执行：取 2846 条进度 → 筛本周 20 条 → 关联 10 张提测单 → 按你逐步纠正的格式（范围澄清、格式修订、模版定稿，每次纠正都同步回 KB）生成周报。
**得到**：

> 本周：
> 1. 完成操作系统测试 PH_TA_000718（电鸿RTOS）；完成模块测试 PH_TA_000790（zlog日志公共库）……共 10 单全部完成
> 2. 进行中上传合并pee固件测试、RTOS1.1.1测试、中间件测试代码
> 3. 进行中公共中间件测试用例自动化+流水线

### 8. 随口问状态，答的有据可查

**你说**：「进度表和任务表，现在什么状态？」
**得到**：两表均 active 非 stale、schema 基线日期、双向关系边证据链，还有一条「任务表有未登记的父记录自引用」的观察——每个论断都能追到 KB 条目或真实取数。

### 一段话总结（可作开场白）

> 这个系统不存任何业务数据，只存"元数据 + 出处 + 关系"。它让任何一个接入 MCP 的 AI 助手，都能安全地回答这个组织的数据在哪、流程怎么走、今天状态如何——口头描述一次规范，全组织永久可查；执行写操作时逐条请你确认；每一步都有留痕可审计。
## 带来的价值

- **新人/新 Agent 分钟级上手**：不用再"问一圈人"——读一次 `kb/manifest.yaml` + 调 `kb_summary` 即可零上下文了解测试怎么做、数据在哪、流程怎么走；
- **隐性知识显性化**：数据之间的关系（哪张表喂哪个报表、哪个报告由哪些用例产出）原来只存在于个别人脑中，现在沉淀为可查询的关系图，人走了知识不走；
- **一份数据，机器与人都可读**：Agent 读结构化字段干活，人读自动生成的文档视图，二者同源永不分叉，杜绝"文档过时"问题；
- **Agent 干活可信**：取数必经 freshness/stale 检查，任务执行必须先预览再确认，写操作逐条审计——LLM 的"幻觉"与误操作被门禁挡住，产出报告可回查引用了哪些条目与快照（P6 溯源闭环）；
- **知识库自我保鲜**：schema 漂移由每日健康检查自动发现并分级处理，避免"KB 说 A、系统里是 B"的腐化。

## 核心设计原则

规则唯一定义在 [kb/rules.yaml](kb/rules.yaml)，服务端 gate、事后审计、Agent 上岗题库共用同一份规则，任何实现不得另立标准：

| # | 原则 |
|---|------|
| P1 | **只存引用，不存本体**——数据行、文档正文一律留在原业务系统，KB 只存定位符、取数方式、schema 摘要、关系边 |
| P2 | **一切皆结构化记录**——散文只能作为条目 `doc` 字段附属；录入走自然语言通道，逐字留档原文 |
| P3 | **标准接口 + 插件化对接**——业务系统细节全部收敛为 Adapter 插件 |
| P4 | **读取与执行分离**——查询只读；任务执行走显式 Task 模板 + 门禁 + 审计 |
| P5 | **可双读**——机器读结构化字段，人读生成的文档视图（views/），文档不得手写 |
| P6 | **溯源闭环**——所有写行为与执行记录 append-only 写入 `kb/runs/`，Agent 无权修改历史 |

## 总体架构

```
┌─────────────┐   自然语言/MCP    ┌──────────────────────────────┐
│ 用户 / Agent │ ◄──────────────► │ server/kb_mcp.py（stdio MCP） │
└─────────────┘                   │  15 工具：查询6/维护7/任务3    │
                                  └──────┬───────────────┬───────┘
                                         │               │
                    ┌────────────────────▼───┐   ┌───────▼─────────┐
                    │ KB（kb/ 结构化条目+边）  │   │ adapters/ 插件   │
                    │ 7 类实体 + relations    │   │ feishu/http/web │
                    └──────┬─────────────────┘   └───────┬─────────┘
                           │                             │
              ┌────────────▼─────────────┐   ┌───────────▼──────────┐
              │ 门禁层 rules.yaml（G1-G6）│──►│ 业务系统（飞书 Base 等）│
              │ 审计层 kb/runs/（append） │   │ 数据本体永不落 KB（P1）│
              └──────────────────────────┘   └──────────────────────┘
```

三层职责：

| 层 | 位置 | 职责 |
|----|------|------|
| 知识库层 | `kb/` | 7 类实体条目 + 关系图，纯元数据 |
| 服务层 | `server/` | MCP Server、索引检索、血缘追踪、任务引擎、取数、门禁、健康检查 |
| 对接层 | `adapters/` | 每类业务系统一个插件（feishu_base / http / browser），封装认证与调用 |

## 目录结构

```
kb/                        知识库（全部为结构化 YAML/JSONL）
├── manifest.yaml          入口说明书：Agent 零上下文上手读本
├── rules.yaml             规则唯一定义：P1–P6 原则、G1–G6 门禁、权限矩阵
├── sources/               数据源登记（每源一个 YAML）
├── datasets/              数据集登记（含 schema_summary、captured_at、status）
├── flows/  activities/    流程地图与活动/SOP 索引
├── artifacts/             产物索引（只存外链与摘要）
├── tasks/                 可执行任务模板
├── adapters/              适配器注册表（声明）
├── tests/                 Agent 上岗认证题库
├── intake/                自然语言录入原文逐字留档（只增不改）
├── runs/                  执行审计：tool-calls.jsonl、tasks/、schema-snapshots/、healthcheck（append-only）
└── relations.graph.jsonl  全部关系边（from/rel/to/origin/needs_confirm）

server/                    服务层（Python）
├── kb_mcp.py              MCP Server 入口（stdio）
├── kb_core.py             索引、检索、血缘追踪、提案校验
├── kb_data.py             data.fetch：经 adapter 现取真实数据（G5/G6 门禁）
├── kb_task.py             任务引擎：task.preview 干跑 + task.run 执行（G4/G5 门禁）
├── kb_lint.py             KB 自检：id 唯一、引用可解析、孤儿、环、stale
├── kb_healthcheck.py      schema 漂移健康检查（与快照基线比对）
├── kb_schema_sync.py      schema 快照同步
├── test_kb_core.py / test_kb_data.py / test_kb_task.py   L1 单元测试
├── test_system.py         L2 系统测试（真实 stdio MCP 全链路 + 真实飞书）
├── test_mcp_client.py     L0 冒烟测试
└── test_mcp_client.py     L0 冒烟测试

demo/                       网页演示链路（demo_server.py + demo_agent.py + test_demo_api.py）
demo_client/                网页体验台（demo_client.html + README，由 demo/demo_server.py 托管）

adapters/                  对接插件实现
├── base.py                插件基类与注册
├── adp_feishu_base.py     飞书 Base 适配器
├── adp_http.py            HTTP 适配器
└── adp_browser.py         浏览器/网页适配器

views/                     生成的人读文档视图（禁止手写）
```

## 元数据模型

7 类实体（id 规范 `<type>.<域>.<名称>`，如 `src.platform.dms`、`ds.dms.defects`）：

| 实体 | type | 作用 |
|------|------|------|
| 数据源 | `source` | 一个业务系统/站点（kind、entry、adapter、auth_ref） |
| 数据集 | `dataset` | 源内一份可定位的数据（locator、schema_summary、freshness、captured_at） |
| 流程 | `flow` | 一条端到端测试工作流（stages 引用 activity） |
| 活动 | `activity` | 流程中的一个动作（输入/动作+SOP/输出/判据） |
| 产物 | `artifact` | 文档类成果索引（只存外链+摘要+版本） |
| 适配器 | `adapter` | 对接插件声明（actions 能力清单，标 readonly/write） |
| 任务模板 | `task` | 可被 Agent 执行的任务（steps 绑定 adapter action、验收断言） |

关系边统一存 `relations.graph.jsonl`，边类型：`located_in`、`produces`、`consumes`、`derived_from`（血缘）、`references`（条目级关联，可标 `bidirectional: true`）、`validates`、`supersedes`、`documented_by`、`feeds`。推断生成的边默认标记 `inferred` + 待确认，需人工确认后才转为 `stated`。

## MCP 工具面（15 个）

| 类别 | 工具 |
|------|------|
| 查询 | `kb_search`（检索）、`kb_get`（取单条）、`kb_trace`（血缘/影响面追踪）、`kb_summary`（全貌）、`kb_howto`（SOP 链）、`kb_lint`（自检） |
| 录入维护 | `kb_ingest`（原文逐字留档）、`kb_commit`（唯一落盘入口）、`kb_propose`（提案）、`kb_gaps`（待补清单）等 |
| 任务执行 | `task_list` / `task_get` / `task_preview` / `task_run`、`data_fetch`（自动分页聚合，上限 20 页） |

## 治理机制（Agent 写入是一等公民，但被门禁治理）

- **G1 边界检查**：字段白名单、长度上限、禁止数据行落入 KB；
- **G2 权限矩阵**：仅 `kb/intake/`、`kb/runs/` 可直写；实体目录必须走提案/确认流程；
- **G3 不可变字段**：`source_quote`（原文留档）、`origin: stated`、`ingested_at` 不得修改；
- **G4 顺序强制**：`task.run` 必须携带同参数 `task.preview` 签发的 token（15 分钟有效）；
- **G5 写操作风险**：write 类 action 逐条列入 confirm_steps 显式确认，未列入直接拦截；
- **G6 状态检查**：dataset 标记 stale 或超过 freshness 阈值时拒绝取数/执行。

其他机制：**每日健康检查**比对真实系统 schema 与 `kb/runs/schema-snapshots/` 基线（新增字段等自动吸收并留痕；字段删除、类型变化等只标 stale 提交人工确认）；**上岗认证**（kb/tests/agent-cert.yaml）；**全量审计** append-only 写 `kb/runs/tool-calls.jsonl`。

## 快速开始

依赖：Python 3.12+，`pip install mcp pyyaml`。

```bash
# 启动 MCP Server（stdio，供任意 MCP 客户端/Agent 接入）
python server/kb_mcp.py
```

在 MCP 客户端（如 TRAE）中配置时，**必须显式透传 `FEISHU_APP_ID` / `FEISHU_APP_SECRET` 环境变量**，并指定 Python 解释器的绝对路径（子进程环境不一致是启动失败的常见根因）。敏感凭证只存环境变量，KB 内仅保留 `auth_ref` 引用标识。

### 运行测试

```bash
python server/test_kb_core.py    # L1 单元：查询/提案校验（G2/G3）
python server/test_kb_data.py    # L1 单元：取数门禁（G5/G6）
python server/test_kb_task.py    # L1 单元：任务门禁（G4/G5）
python server/test_system.py     # L2 系统：真实 MCP 全链路 + 真实飞书（约 7 分钟）
python server/test_mcp_client.py # L0 冒烟：接入演示链路
python demo/test_demo_api.py    # L1 接口：demo_server REST 接口（对应 demo_client 推荐问题组；--full 追加 task_run/chat）
```

分层原则：门禁负路径先在 L1 用 mock KB 覆盖，再由 L2 用真实 KB 验证拒绝语义；L2 不向 KB 实体写任何内容；修复过的 bug 必须固化为断言。

## 明确不做（边界）

- ❌ 不做测试数据存储仓库（不建自己的数据库存业务数据）；
- ❌ 不做测试管理平台替代品（用例/缺陷管理以现有系统为准，KB 只登记入口）；
- ❌ 不做实时数据缓存（摘要可缓存，必须带 `captured_at` 与失效策略，本体永远现取）；
- ❌ v1 不做 Web UI（文件系统 + MCP，Agent 即界面，用户通过自然语言交互、确认审批、查看生成的文档视图）。

## 相关文档

- [测试知识库系统设计.md](测试知识库系统设计.md) — 完整设计稿（元数据模型、门禁、录入流程）
- [测试计划.md](测试计划.md) — 测试计划与用例矩阵（v1.0，M1–M4 全部闭环）
- [系统测试记录.md](系统测试记录.md) — 测试执行记录
- [kb/manifest.yaml](kb/manifest.yaml) — Agent 零上下文上手说明书
- [kb/rules.yaml](kb/rules.yaml) — 规则唯一定义
