"""具体大模型 backend 实现（真实加载代码，依赖缺失时优雅失败）。

每个 backend 实现：
  is_ready() -> bool          依赖 + 权重是否就绪
  embed(patch) -> list[float] 多波段 patch（C,H,W ndarray）→ 嵌入向量

重依赖（torch/terratorch/transformers/rasterio）全部局部 import 并 try/except 守护，
保证在未安装这些库的环境（如纯 CPU MVP）下整个后端仍可被 import，
只是 is_ready() 返回 False，触发上层降级。
"""

from __future__ import annotations

from app.ml.foundation.config import FoundationConfig


def _pool_keep_features(t):
    """把 backbone 输出池化成样本级 embedding，**保留特征维**（这是 foundation 的价值所在）。

    - ViT 令牌输出 (B, tokens, dim)  → 沿 token 维均值 → (B, dim)
    - CNN 特征图   (B, C, H, W)      → 沿 H,W 维均值   → (B, C)
    早期实现误用 `mean(dim=range(1, ndim))` 把 token/空间维**和特征维**一起塌成标量，
    embedding 退化为 1 维（真跑 Prithvi 才暴露）。此处只塌空间/令牌维。
    """
    if t.ndim == 3:            # (B, tokens, dim)
        return t.float().mean(dim=1)
    if t.ndim == 4:            # (B, C, H, W)
        return t.float().mean(dim=(2, 3))
    if t.ndim == 2:            # (B, dim) 已是样本级
        return t.float()
    return t.float().reshape(t.shape[0], -1)


class PrithviBackend:
    """Prithvi-EO-2.0 (NASA-IBM)。官方微调框架 terratorch。

    权重获取：
      huggingface.co/ibm-nasa-geospatial/Prithvi-EO-2.0-300M
      或 terratorch BACKBONE_REGISTRY 在线 pretrained。
    """

    def __init__(self, config: FoundationConfig) -> None:
        self.config = config
        self._model = None

    def is_ready(self) -> bool:
        try:
            import terratorch  # noqa: F401
            import torch  # noqa: F401
        except Exception:
            return False
        # 离线/私有化部署必须给定本地权重；在线环境允许 pretrained 拉取
        return True

    def _ensure_loaded(self):
        if self._model is not None:
            return
        import torch
        from terratorch.registry import BACKBONE_REGISTRY

        model = BACKBONE_REGISTRY.build(
            self.config.name,
            pretrained=self.config.weights_path is None,
            ckpt_path=self.config.weights_path,
        )
        model.eval().to(self.config.device)
        self._model = (model, torch)

    def embed(self, patch) -> list[float]:
        self._ensure_loaded()
        model, torch = self._model
        with torch.no_grad():
            x = torch.as_tensor(patch, dtype=torch.float32, device=self.config.device)
            if x.ndim == 3:
                x = x.unsqueeze(0)  # (1, C, H, W)
            feats = model(x)
            # terratorch backbone 通常返回 token/patch 特征列表；取末层，池化保留特征维
            t = feats[-1] if isinstance(feats, (list, tuple)) else feats
            vec = _pool_keep_features(t).squeeze(0)
            return vec.detach().cpu().tolist()


class OlmoEarthBackend:
    """OlmoEarth (AI2)。权重/代码/数据全公开，HF transformers 加载。"""

    def __init__(self, config: FoundationConfig) -> None:
        self.config = config
        self._model = None

    def is_ready(self) -> bool:
        try:
            import torch  # noqa: F401
            import transformers  # noqa: F401
        except Exception:
            return False
        return True

    def _ensure_loaded(self):
        if self._model is not None:
            return
        import torch
        from transformers import AutoModel

        src = self.config.weights_path or "allenai/olmoearth"
        model = AutoModel.from_pretrained(src, trust_remote_code=True)
        model.eval().to(self.config.device)
        self._model = (model, torch)

    def embed(self, patch) -> list[float]:
        self._ensure_loaded()
        model, torch = self._model
        with torch.no_grad():
            x = torch.as_tensor(patch, dtype=torch.float32, device=self.config.device)
            if x.ndim == 3:
                x = x.unsqueeze(0)
            out = model(x)
            t = getattr(out, "last_hidden_state", out)
            if isinstance(t, (list, tuple)):
                t = t[-1]
            vec = _pool_keep_features(t).squeeze(0)
            return vec.detach().cpu().tolist()


class OnnxDomesticBackend:
    """国产底座通用 ONNX 加载器（坤元 / BlueSky 私有化部署）。

    国产模型多以 ONNX / 私有 runtime 交付；此 backend 提供统一封装，
    生产期把 weights_path 指向国产 .onnx 即可，业务代码与报告层零改动。
    """

    def __init__(self, config: FoundationConfig) -> None:
        self.config = config
        self._session = None

    def is_ready(self) -> bool:
        try:
            import onnxruntime  # noqa: F401
        except Exception:
            return False
        return bool(self.config.weights_path)

    def _ensure_loaded(self):
        if self._session is not None:
            return
        import onnxruntime as ort

        providers = ["CUDAExecutionProvider", "CPUExecutionProvider"] \
            if self.config.device.startswith("cuda") else ["CPUExecutionProvider"]
        self._session = ort.InferenceSession(self.config.weights_path, providers=providers)

    def embed(self, patch) -> list[float]:
        self._ensure_loaded()
        import numpy as np

        x = np.asarray(patch, dtype="float32")
        if x.ndim == 3:
            x = x[None, ...]
        name = self._session.get_inputs()[0].name
        out = self._session.run(None, {name: x})[0]
        return np.asarray(out).reshape(-1).mean(axis=0).reshape(-1).tolist() \
            if out.ndim > 2 else np.asarray(out).reshape(-1).tolist()
