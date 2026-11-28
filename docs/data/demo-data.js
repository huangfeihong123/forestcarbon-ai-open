window.FORESTCARBON_DEMO = {
  synthetic: true,
  project: "合成林业碳汇演示项目",
  period: "2023-05 至 2024-09（演示）",
  kpis: [
    { value: "1,280 ha", label: "合成项目面积" },
    { value: "1,200", label: "演示网格" },
    { value: "8", label: "演示疑点" },
    { value: "2", label: "高风险演示项" }
  ],
  anomalies: [
    { id: "DEMO-A01", type: "植被指数下降", risk: "高", delta: "-0.31", action: "建议外业复核" },
    { id: "DEMO-A02", type: "疑似裸地新增", risk: "高", delta: "-0.27", action: "核查土地扰动" },
    { id: "DEMO-A03", type: "林缘变化", risk: "中", delta: "-0.18", action: "比对边界资料" },
    { id: "DEMO-A04", type: "物候差异", risk: "低", delta: "-0.08", action: "下一时相复核" }
  ],
  sources: [
    ["Sentinel-2 示例", "光学变化检测", "外部数据不随仓库分发"],
    ["Sentinel-1 示例", "雷达辅助复核", "外部数据不随仓库分发"],
    ["合成样地 CSV", "字段和流程演示", "CC0-1.0"]
  ]
};
