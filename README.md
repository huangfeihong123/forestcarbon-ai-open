# ForestCarbon.AI Open

面向林业碳汇项目的遥感辅助验证开源参考实现。项目提供边界变化检测、数据源合规检查、
多角色核查工作台和可审计报告模板。

> 本项目是辅助验证工具，不替代方法学规定的地面实测、法定审定或核查。
> 仓库内所有项目、指标、坐标和业务结果均为合成演示数据，不代表真实客户、生产精度或商业承诺。

## 在线展示

启用 GitHub Pages 后，`docs/` 会发布一个无需后端的静态演示：角色工作台、遥感疑点、
报告预览和合成数据表都可直接查看。

![遥感变化证据](docs/assets/evidence.jpg)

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

## 安全

不要提交 `.env`、服务账号 JSON、真实项目数据和 `artifacts/`。部署前请阅读
[SECURITY.md](SECURITY.md)，并为鉴权密钥和用户凭证使用外部秘密管理。

## License

代码以 [Apache-2.0](LICENSE) 发布。数据、图片和第三方组件可能适用各自许可证，
详见 [DATA_LICENSES.md](DATA_LICENSES.md)。ForestCarbon.AI 名称与标识不因本许可证获得商标授权。
