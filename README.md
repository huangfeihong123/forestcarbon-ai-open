# ForestCarbon.AI Open

[![CI](https://github.com/huangfeihong123/forestcarbon-ai-open/actions/workflows/ci.yml/badge.svg)](https://github.com/huangfeihong123/forestcarbon-ai-open/actions/workflows/ci.yml)
[![GitHub Pages](https://github.com/huangfeihong123/forestcarbon-ai-open/actions/workflows/pages.yml/badge.svg)](https://huangfeihong123.github.io/forestcarbon-ai-open/)
[![License: Apache-2.0](https://img.shields.io/badge/License-Apache--2.0-blue.svg)](LICENSE)
[![Data: Synthetic](https://img.shields.io/badge/demo%20data-synthetic-176b48.svg)](data/demo/README.md)

**林业碳汇遥感辅助验证开源参考实现。** 将边界变化检测、数据源合规检查、
多角色核查工作台和可审计报告模板串成一条可复现链路。

**An open reference implementation for remote-sensing-assisted verification of forestry carbon projects.**
It connects change evidence, boundary checks, data provenance and role-specific reports in one reproducible workflow.

**[在线体验 Live Demo](https://huangfeihong123.github.io/forestcarbon-ai-open/)** ·
**[下载合成数据](data/demo/README.md)** ·
**[查看 API 与源码](backend/app)**

> 本项目是辅助验证工具，不替代方法学规定的地面实测、法定审定或核查。
> 仓库内所有项目、指标、坐标和业务结果均为合成演示数据，不代表真实客户、生产精度或商业承诺。

![ForestCarbon.AI 三角色工作台合成演示](docs/assets/roles.png)

## 为什么值得关注

- **证据链而非黑盒结论**：展示数据源、处理参数、疑点、报告和留痕之间的关系。
- **同证据、三视角**：项目业主、开发公司和 DOE 使用同一事实层，获得不同深度的交付物。
- **诚实边界内置**：法定认定项保持待确认；合成值、目标值与实测值不得混写。
- **可运行的工程切片**：FastAPI 后端、React 工作台、静态演示、容器参考配置和自动化测试一并提供。

## 在线展示

无需安装即可打开 [GitHub Pages 在线演示](https://huangfeihong123.github.io/forestcarbon-ai-open/)：
角色工作台、遥感疑点、报告预览和合成数据表都可直接查看。

| 页面 | 展示内容 |
|---|---|
| 角色入口 | 项目业主、碳资产开发方、DOE 三种视角 |
| 变化证据 | 两期影像、边界、演示疑点和风险等级 |
| 报告工厂 | 管理摘要、申报自检、DOE 证据包 |
| 数据样例 | 合成 CSV、GeoJSON 和仪表盘 JSON |

## 仓库结构

```text
backend/       FastAPI、变化检测/合规/报告服务及测试
web/           对外说明站（React + Vite）
saas/          多角色核查工作台（React + Vite）
data/demo/     明确标注的合成数据
data/templates/输入模板
docs/          GitHub Pages 静态展示
deploy/        容器部署参考配置
```

## 快速运行

```bash
git clone https://github.com/huangfeihong123/forestcarbon-ai-open.git
cd forestcarbon-ai-open

cd backend
python3 -m venv .venv
source .venv/bin/activate
pip install -e '.[dev]'
PYTHONPATH=. uvicorn app.main:app --reload
```

访问：

- API 文档：`http://127.0.0.1:8000/docs`
- 健康检查：`http://127.0.0.1:8000/health`
- 静态展示：直接打开 `docs/index.html`

前端开发：

```bash
cd web && bun install && bun run build
cd ../saas && bun install && bun run build
```

## 数据边界

- 仓库不包含真实客户边界、样地、报告、账号、遥感采购数据或云服务密钥。
- `data/demo/` 全部为确定性合成数据，只用于演示字段、流程和页面。
- 公共卫星数据需要使用者按各数据提供方条款自行获取；参见 [DATA_LICENSES.md](DATA_LICENSES.md)。
- 模型指标必须在使用者自己的独立测试集上重新验证。

可直接查看和下载：

- [`forest_plots.csv`](data/demo/forest_plots.csv)：12 个固定、合成样地。
- [`project_boundary.geojson`](data/demo/project_boundary.geojson)：合成项目边界。
- [`dashboard.json`](data/demo/dashboard.json)：静态展示用 KPI、疑点与时间线。

## Open-source portfolio

本账号还维护两套可独立运行、同样强调可复现与数据边界的公开项目：

- [Industrial PHM OpenLab](https://github.com/huangfeihong123/industrial-phm-openlab)：工业预测性维护教学与只读演示。
- [Qwen3Guard CN Control S100](https://github.com/huangfeihong123/qwen3guard-cn-control-s100)：中文安全护栏迁移与评估参考实现。

如果这个项目对你的研究、教学或工程验证有帮助，欢迎 **Star**；如果你准备基于它做真实扩展，欢迎
**Fork 并提交可复现的改进**。问题、数据字段建议和诚实边界修正都可以通过
[Issues](https://github.com/huangfeihong123/forestcarbon-ai-open/issues) 提交。

## 安全

不要提交 `.env`、服务账号 JSON、真实项目数据和 `artifacts/`。部署前请阅读
[SECURITY.md](SECURITY.md)，并为鉴权密钥和用户凭证使用外部秘密管理。

## License

代码以 [Apache-2.0](LICENSE) 发布。数据、图片和第三方组件可能适用各自许可证，
详见 [DATA_LICENSES.md](DATA_LICENSES.md)。ForestCarbon.AI 名称与标识不因本许可证获得商标授权。
