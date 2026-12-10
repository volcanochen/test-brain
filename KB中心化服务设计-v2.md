# Test Brain 中心化服务设计（v2 架构基线）

版本：v0.1（2026-12-10）
状态：设计稿，待评审后立项实施
前置结论：本设计基于 2026-12-10 权限方案讨论定稿——**KB 系统自身不做权限管理，数据权限由各 source 自管（飞书表授权 / GitLab 仓库成员 / JFrog 账号）；v2 引入的是「KB 元数据与 MCP 通道」的集中管控**。

---

## 1. 背景与决策

### 1.1 问题

v1 采用 stdio 短生命周期 MCP 模式，KB 文件落在每个用户本地，带来三个问题：

1. **权威副本打散**：每人一份 KB 快照，无统一权威知识源，与「整合后提供服务」的出发点矛盾；
2. **权限无硬保证**：本地代码、配置、凭证均在用户控制下，一切本地限制只是防呆（写入工具「禁用」可被绕过；角色字段可自行修改）；
3. **审计分散**：kb/runs/ 留痕在各自机器上，无法集中回查「谁在什么时候查了什么」。

### 1.2 决策

- **KB 元数据只存服务端一份**（唯一权威副本），用户本地零 KB 文件；
- **所有 source 凭证只在服务端环境**，普通用户侧不持有任何凭证；数据权限仍由各 source 按凭证行使（沿用「source 自管」结论），服务端统一代理；
- **stdio 保留为接入层，不当权威层**：本地 MCP 退化为无状态代理（透传请求 + 携带用户身份），兼容现有 TRAE 等客户端接入体验，权限校验在服务端完成；
- **角色模型落服务端**：admin 可写、reader 只读，写类工具按身份放行。

### 1.3 明确不做（v2 边界）

- ❌ 不做独立 Web UI（沿用 v1 原则，Agent 即界面）；
- ❌ 不做数据本体存储与缓存（沿用 P1 契约）；
- ❌ 不做精细到字段级的数据权限（数据权限整体委托 source，见前置结论）；
- ❌ v2 不做用户自建 KB / 多租户隔离（单权威 KB，按角色分权即可）。

---

## 2. 总体架构

```mermaid
flowchart LR
    subgraph U["用户侧"]
        UA["普通用户 Agent<br/>(TRAE 等客户端)"]
        AA["管理员 Agent"]
        P1["本地 stdio 薄代理<br/>(无状态，透传+身份)"]
    end

    subgraph S["KB 服务端（唯一权威副本）"]
        GW["接入网关<br/>HTTP/SSE + 身份认证"]
        RBAC["角色校验<br/>admin / reader"]
        MCP["MCP 工具层<br/>(复用 kb_mcp.py 工具逻辑)"]
        CORE["kb_core / kb_data / kb_task"]
        AUD["审计 runs/<br/>append-only"]
        ADP["adapters/<br/>source 插件"]
        KB[("kb/ 元数据<br/>+ runs/ + schema 基线")]
    end

    subgraph SRC["业务系统（数据本体，外部）"]
        F["飞书 Base"]
        G["GitLab"]
        J["JFrog/Jenkins 等"]
    end

    UA --> P1 --> GW
    AA --> P1
    GW --> RBAC --> MCP --> CORE --> KB
    MCP --> AUD --> KB
    CORE --> ADP --> F & G & J
```

### 2.1 组件职责表

| 组件 | 位置 | 职责 | 权限要求 |
|---|---|---|---|
| 本地 stdio 薄代理 | 用户机器 | 接收客户端 MCP 调用，附身份后透传服务端；无 KB 文件、无凭证 | 仅持有用户个人身份 token |
| 接入网关 | 服务端 | HTTPS 终结、身份认证、会话管理 | — |
| 角色校验 | 服务端 | 按身份过滤可用工具；写类工具仅 admin 可调 | 校验不可绕过（服务端代码） |
| MCP 工具层 | 服务端 | 复用现有 kb_get/kb_search/data_fetch/task_preview/task_run/kb_ingest/kb_commit 工具逻辑 | 写类按角色放行 |
| 审计 runs/ | 服务端 | 全部调用（含查询）append-only 落盘，记录身份 | 不可变 |
| adapters/ | 服务端 | source 对接，凭证全部来自服务端环境变量 | 凭证不对用户下发 |

### 2.2 必须遵守（硬性契约）

1. **权威副本唯一**：服务端 kb/ 是唯一权威；用户本地不得落任何 KB 元数据文件（代理进程只做转发）。
2. **凭证不下发**：source 凭证（FEISHU_APP_ID/SECRET 等）只存在于服务端环境变量，任何 API 响应不得包含凭证或凭证值。
3. **身份必传**：每个请求必须携带用户身份，无身份请求一律拒绝；身份由服务端认证层签发，客户端自报无效。
4. **审计全覆盖**：读与写全部落 runs/，记录 actor 身份、动作、参数摘要、时间；append-only 机制沿用。
5. **写操作保留双阶段校验**：task_preview → task_run 与 confirm_steps 机制不变，preview 记录新增 actor 字段；审批动作记录「谁批准」。
6. **工具按角色注册**：服务端在会话建立时按角色返回工具列表，reader 会话不注册写类工具。

---

## 3. 认证与角色模型

### 3.1 认证方式（选型）

| 方案 | 说明 | 结论 |
|---|---|---|
| 飞书 SSO / OAuth | 复用企业飞书身份，用户侧免密 | ⏳ v2.1 目标，待确认内部 OAuth 可用性 |
| 个人静态 token（服务端签发） | 管理员在服务端为每个用户签发 token，代理配置引用 | ✅ v2.0 先行方案，实现简单 |
| 匿名共享 token | 所有人共用一个 token | ❌ 无法区分 actor，审计失效，明确不做 |

v2.0 先用个人静态 token（服务端 `users.yaml` 登记：user_id → 角色），token 以 env:// 引用进代理配置；v2.1 演进为飞书 OAuth。

### 3.2 角色矩阵

| 能力 | admin | reader |
|---|---|---|
| kb_get / kb_search / 文档视图生成 | ✅ | ✅ |
| data_fetch（取数，经服务端凭证） | ✅ | ✅ |
| task_preview | ✅ | ✅ |
| task_run（执行任务） | ✅ | ⏳ 默认拒绝，按任务 readonly 标记放行（后续细化） |
| kb_ingest / kb_commit（KB 写入） | ✅ | ❌ |
| schema 快照 / 健康检查触发 | ✅ | ❌ |
| 写类 adapter action（如表改名） | ✅（且需凭证在环境） | ❌ |

### 3.3 与 source 权限的关系

- 数据本体可见性 = 服务端持有凭证在各 source 的可见性（全员一致，不做按人差异化；如需差异化，在 source 侧为服务端凭证追加授权或拆分多凭证，属后续演进）；
- KB 元数据可见性 = 全员可读（若元数据敏感度升级，再引入元数据分级，明确列为不做）。

---

## 4. 改造清单

| # | 改造项 | 涉及文件/模块 | 说明 |
|---|---|---|---|
| C1 | HTTP/SSE 服务壳 | 新增 server/kb_service.py | FastAPI/Starlette 承载现有 MCP 工具，Bearer token 认证 |
| C2 | 身份与角色 | 新增 server/users.yaml + 认证中间件 | token → actor 映射；actor 注入每次调用上下文 |
| C3 | 角色过滤工具注册 | server/kb_mcp.py | 会话建立时按角色返回工具清单；写类调用二次校验角色 |
| C4 | stdio 薄代理 | 改造 server/kb_mcp.py（保留 stdio 入口）或新增 kb_proxy.py | 本地无 KB 路径、无 adapter 凭证，纯转发 |
| C5 | 审计增加 actor | kb/runs/ 写入逻辑 | tool-calls.jsonl / tasks 记录增加 actor、来源 IP 字段 |
| C6 | preview token 绑定 actor | server/kb_task.py | task_run 校验 token 与当前 actor 一致，防跨用户重放 |
| C7 | 部署物 | 新增 deploy/（启动脚本、环境变量清单、用户开通流程文档） | 服务端单机部署起步 |

复用不动：kb_core.py、kb_data.py、kb_lint.py、kb_healthcheck.py、adapters/*（仅凭证来源环境不变）。

## 5. 实施规划（分阶段）

- **v2.0（M-A）**：C1–C7 全部落地，个人静态 token 认证，admin/reader 两角色，服务端单机部署；普通用户通过代理接入完成只读查询真实验证。
- **v2.1（M-B）**：飞书 OAuth 接入替换静态 token；task_run 按任务 readonly 标记对 reader 细化放行；审计报表（谁查了什么）生成。
- **后续演进（暂缓）**：按人差异化的 source 凭证代理、KB 元数据分级、多权威副本同步。

## 6. 风险与对策

| 风险 | 对策 |
|---|---|
| 服务端成为所有取数的单点瓶颈 | data_fetch 分页聚合已在服务端；后续按 adapter 加缓存层（带 captured_at，不违背 P1） |
| 个人 token 泄露 | 服务端可吊销 + 审计可查异常 actor；v2.1 换 OAuth 短时效 token |
| 并发写 KB 冲突 | v2 单写者约定（admin 少数人）+ kb_commit 唯一入口；冲突显式失败，不做自动合并 |
| 内网可达性 | 服务端需部署在全员可访问的内网区；网关支持 HTTPS |
