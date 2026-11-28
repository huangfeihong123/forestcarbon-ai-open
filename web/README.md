# ForestCarbon.AI 官网（web/）

面向 CCER 审定核查机构（DOE）的对外营销官网。内容取自
《ForestCarbon_AI_DOE审查助手产品设计.pdf》（=产品技术白皮书 V1.0）。

技术栈：**Vite + React + TypeScript**。包管理/运行**一律用 bun，不用 npm**（项目硬约定）。
离线/等保友好：不外链任何 CDN/字体，纯系统字体栈。

## 常用命令

```bash
bun install        # 安装依赖
bun dev            # 本地开发（默认 http://localhost:5173）
bun run build      # 生产构建（tsc -b && vite build → dist/）
bun run preview    # 预览构建产物
```

## 结构

```
src/
  data.ts     # 全部文案/内容（白皮书驱动，单一数据源）
  App.tsx     # 分区组件装配（Nav/Hero/痛点/三级验证链/模块/精度诚实/合规/安全/服务/CTA/Footer）
  App.css     # 分区专属样式
  index.css   # 设计系统（配色/排版/栅格/组件基元）
```

## 诚实红线（改文案时务必守住）

- 机载雷达 `R²≈0.9` 是**方法学法定门槛**，非工具已达精度——白皮书语境如此，官网亦如此。
- 工具主打**变化检测 / 靶向核查**（相对变化、不依赖绝对生物量精度）；纯卫星回归绝对生物量在小样本上不成立，
  「精度诚实」分区如实呈现这一边界。见根仓库 `CLAUDE.md` 的 real-accuracy-redline。
- 所有页面固定声明：本平台为第三方遥感**辅助**验证工具，不替代法定地面实测。

## 部署 / 与后端的关系

- **推荐**：仓库根 `./run_stack.sh` —— bun 构建一次，由 conda 后端同源托管：官网 `http://127.0.0.1:8000/site/`、
  工作台 `http://127.0.0.1:8000/app/`。运行期纯 conda，无需 bun dev。
- 「登录工作台 / 进入工作台」按钮指向 `/app/`（新 SaaS 工作台，`saas/`）。
- vite `base:'./'`（相对资源）使官网可在 `/site/` 子路径下同源托管；也可独立静态部署（`dist/`）。
