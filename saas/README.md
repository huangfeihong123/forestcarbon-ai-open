# ForestCarbon.AI 核查工作台（saas/）

碳汇项目遥感核查 SaaS 工作台，**按用户角色组织**（非按功能）。**Vite + React + TypeScript** bun 工程。
包管理/运行**一律用 bun**。离线/等保友好，无外链 CDN/字体。

**核心设计（2026-07：一切以用户使用为主）**：登录后先选身份（**项目业主 / 碳资产开发公司 / DOE审查机构**），
进入为该角色定制的工作台——只看他关心的、一键拿到他要的报告。原「变化检测/碳眼/合规校验」等技术模块
**下沉为幕后步骤**，用户不直接面对。角色通过登录后落地页选择（顶部可切换），**非多租户**（localStorage 存角色）。

## 依赖后端

工作台的数据全部来自本仓库 FastAPI 后端（`backend/`）。**数据/报告不显示 = 后端没在跑**。

**推荐：一条命令跑全栈（仓库根）** —— conda 后端同源托管官网 + 工作台，无需 bun dev、无 CORS：
```bash
./run_stack.sh      # 然后开 http://127.0.0.1:8000/app/
```

**纯前端热更开发**：先起后端，再 `bun dev`：
```bash
cd ../backend && PYTHONPATH=. conda run -n forestcarbon python -m uvicorn app.main:app --port 8000
cd ../saas && bun dev --port 5174
```

`src/api.ts` 的 `API_BASE`：**生产/同源部署**（`import.meta.env.DEV=false`，如 `/app/` 由后端托管）为空 = 相对路径；
**开发**（`bun dev`，任意端口）默认 `http://127.0.0.1:8000`。可用 `VITE_API_BASE` 覆盖。vite `base:'./'` 使其可在
`/app/` 子路径下同源托管。

## 常用命令

```bash
bun install
bun dev            # http://localhost:5173（需后端在 8000）
bun run build      # tsc -b && vite build → dist/
bun run preview
```

## 三角色工作台（`src/pages.tsx`，均 wire 真实端点）

| 角色 | 关心什么 | 工作台内容 | 幕后端点 |
|---|---|---|---|
| 🌲 **项目业主** `OwnerWorkspace` | 我的林子有没有风险 | 风险条🟢🟡🔴 + **内联本期报告**（iframe）+ **下载 PDF**（顶部） | `rs-evidence/demo` + `reports/multiview/data` + `reports/multiview?view=owner&fmt=pdf` |
| 🏢 **碳资产开发公司** `DevWorkspace` | 能不能过审、还差啥 | 风险条 + 合规红绿灯 + **方法学自检**（CCER-14-001-V01 逐条）+ 待补清单 + 可提交报告 | `rs-evidence/demo` + `reports/multiview/data` + `reports/multiview?view=dev` |
| 🛡 **DOE 审查机构** `DoeWorkspace` | 核查判断的证据 | 风险条 + 全量证据（三联影像+疑点）+ DOE 证据包 | `rs-evidence/demo` + `reports/multiview?view=doe&mode=doe_full` |

**客户分层报告**（`CustomerReports` 组件，视角按角色锁死）：三视角模板 `templates/reports/{base_report,doe_view,dev_view,owner_view}.html`
（继承 base 基类 + `report_mode`=filing/doe_full 双模式 + DOCX 兼容），端点 `GET /reports/multiview?view=&mode=&fmt=docx|pdf|html&dataset=|token=`
出**真 .docx（pandoc）/ PDF（WeasyPrint）/ HTML**；报告内嵌本期监测影像。角色工作台体检数据同源 `GET /reports/multiview/data`（=build_view_data JSON）。
**诚实红线**：法定认定项（土地权属/湿地/额外性）一律标「待确认/非遥感核查项」，仅工具真产出项判「已核实」。

技术能力端点（幕后）：`/health`、`/domains/catalog`、`/carbon-eye/demo-stream`（SSE）、`/compliance/data-source/validate`、`/audit/events` 仍在，供工作台按需调用。

## 鉴权（真 JWT）

登录接后端 `POST /auth/login`（真 pbkdf2 口令校验 → HMAC-SHA256 JWT）。令牌存 localStorage，
所有请求带 `Authorization: Bearer`，SSE（EventSource 无法设头）走 `?access_token=`；任意 401 → 全局登出。
刷新页面用 `/auth/me` 恢复会话。

- **演示账号**：公开版默认不创建；本地可通过 `FORESTCARBON_DEMO_USERNAME` 与 `FORESTCARBON_DEMO_PASSWORD` 显式配置。
- 后端 `FORESTCARBON_AUTH_ENABLED=true` 时整个 `/projects/*` API 强制鉴权（默认 false，便于本地/demo）。
- 生产：改 `FORESTCARBON_AUTH_SECRET`、删演示账号、用户存储换 DB。

## 现状与待办

- demo 端点用固定项目号 `demo`（隔离注册表，可复现）；真实项目上传核查走 `真实项目上传核查` 页（`rs-evidence/upload`）。
- 多租户：令牌带 `tenant_id`，后端已有租户字段；**全量按租户分区项目产物**为后续项。
- 「等保 2.0 三级」是机构测评/备案流程（非代码），本工具提供其技术前置。
- 诚实红线：生物量为辅助参考、绝对值以地面实测为准；全站固定「辅助验证不替代法定」声明。
