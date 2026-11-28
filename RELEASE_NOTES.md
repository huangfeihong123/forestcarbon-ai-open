# ForestCarbon.AI Open v1.0.0

ForestCarbon.AI Open 首个公开版本提供一个可离线审阅、可本地运行的林业碳汇遥感辅助验证参考实现。

## 本版包含

- FastAPI 后端：边界、合规、报告与鉴权参考实现。
- React 对外说明站与三角色核查工作台。
- 无后端依赖的 GitHub Pages 在线演示。
- 固定且明确标注的合成 CSV、GeoJSON 与仪表盘 JSON。
- DOE、开发公司和项目业主三种报告视角。
- Docker/Compose 部署参考与 GitHub Actions 自动验证。

## 快速体验

- 在线演示：https://huangfeihong123.github.io/forestcarbon-ai-open/
- 源码：https://github.com/huangfeihong123/forestcarbon-ai-open
- 合成数据：https://github.com/huangfeihong123/forestcarbon-ai-open/tree/main/data/demo

## 重要边界

本项目只提供辅助验证能力，不替代地面实测、法定审定或核查。公开数据不对应真实客户、地块、
生产精度或商业结论。所有模型指标都必须在使用者自己的独立测试集上重新验证。

## English summary

The first public release packages a reproducible reference workflow for remote-sensing-assisted forestry carbon
verification. It includes a FastAPI backend, role-specific React workspaces, an offline static demo and explicitly
synthetic sample data. It is an auxiliary tool, not a substitute for field measurement or statutory validation and
verification.
