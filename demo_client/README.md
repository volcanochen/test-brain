# Test Brain 网页体验台（demo_client）

三栏 Web 界面，演示"本地 LLM Agent + Test Brain MCP 工具面"的完整链路：左边推荐问题，中间 Agent 对话（Markdown 渲染 + 工具链标注），右边 **Agent 流水线追踪**——思考 → 调用工具 → 读结果 → 再思考的每一步逐个亮起，工具节点可展开查看真实参数与返回，门禁（G1–G6）拒绝的节点红标。

文件说明：

- `demo_client.html` — 前端页面（自包含，仅引用 CDN 的 marked.js 用于 Markdown 渲染），由 `demo/demo_server.py` 托管，**不要直接双击打开**（需要后端 API）。

## 如何跑起来

### 1. 准备模型后端

页面通过 OpenAI 兼容 API 调用 LLM，默认指向本地 LM Studio（`http://localhost:1234/v1`）：

1. 启动 LM Studio，加载任意模型，开启 Local Server（端口 1234）；
2. 也可用其他 OpenAI 兼容后端（vLLM / Ollama 等）——页面右上角 ⚙️ 配置里可改 API 地址与模型名。

### 2. 启动演示服务

在项目根目录 `c:\VOLCANO\myws\test_brain` 下执行（零第三方依赖，stdlib 即可）：

```bash
python demo/demo_server.py
```

启动后浏览器打开：

```
http://localhost:8765
```

服务端行为：

- `/` 返回本目录的 `demo_client.html`；
- `/api/*` 转发到 KB 查询 / 取数 / 任务 / chat 接口；
- 只读接口全开放，`data_fetch` / `task_run` 走与 MCP 相同的门禁（G4/G5/G6），审计同样落 `kb/runs/`；
- 默认只绑定 `127.0.0.1`，仅本机演示用。

### 3. 验证

页面顶部状态栏显示 `● 就绪（N 个模型）` 即为联通。可点左侧推荐问题试跑，例如「取版本表真实数据」会触发 `data_fetch` 走真实飞书 API（需按根 README 配置 `FEISHU_APP_ID` / `FEISHU_APP_SECRET` 环境变量）。

配套接口测试（逐条对应推荐问题组，需 demo_server 已启动）：

```bash
python demo/test_demo_api.py          # 快速组：只读接口 + ingest 留档
python demo/test_demo_api.py --full   # 追加 task_run 真实执行与 /api/chat（需 LM Studio）
```

## 常见问题

| 现象 | 原因与处理 |
|------|-----------|
| 顶部显示 `● API 地址不可达` | LM Studio / 模型后端没启动，或端口不对；⚙️ 配置里改 API 地址 |
| 回答报 `请求异常` | 模型未加载或 `/v1` 地址不完整（需 OpenAI 兼容的 `/v1`） |
| 取真实数据被拒绝 | G6 freshness 门禁：schema 快照超龄，等每日健康检查刷新或在取数时确认 stale |
| 页面空白 / 404 | 必须经 `python demo/demo_server.py` 访问 8765 端口，不要直接开 HTML 文件 |
