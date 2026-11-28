"""ForestCarbon.AI 机器学习底座。

模块：
  feature_base.py : FeatureExtractor 统一接口（大模型 / 手工特征双 backend + 自动降级）
  biomass.py      : CatBoost 生物量基线 + RF 对照 + K 折 + bootstrap 置信区间 + 区域留一
  eco_router.py   : 分生态区路由器（替换 carbon_eye 硬编码 if-else）
  registry.py     : 模型注册表（权重 + 元数据 + 留一指标落盘，数据飞轮工程化）
"""
