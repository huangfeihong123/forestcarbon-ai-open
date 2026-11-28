# Contributing

欢迎提交问题、文档和代码改进。

1. Fork 后从 `main` 创建短分支。
2. 不得提交真实客户数据、密钥、生产日志或未经许可的文档。
3. 新数据必须放在 `data/demo/`，注明 `synthetic: true`、生成方法和字段定义。
4. 新指标必须区分实测值、演示值和目标值，并给出复现命令。
5. 提交前运行：

```bash
PYTHONPATH=backend python -m pytest -q backend/tests
cd web && bun run build
cd ../saas && bun run build
```

贡献默认按 Apache-2.0 许可提交。
