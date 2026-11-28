"""GEDI 足迹点空间连接（生物量锚点 / 冠层高度）。

GEDI 不是栅格，是稀疏 25m 光斑点。对每个样地点，取半径内足迹的均值
（无则取最近点），产出 biomass_anchor(agbd)、canopy_height(rh98)。
生产：从 NASA Earthdata / gediDB 拉取 L2A(rh98)、L4B(agbd)；
本实现从 GeoJSON/CSV 足迹文件读取，空间连接逻辑一致。
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass
from pathlib import Path


@dataclass(slots=True)
class GediFootprints:
    points: list[dict]  # [{lat, lon, agbd, rh98}]

    @classmethod
    def from_geojson(cls, path: str) -> GediFootprints:
        obj = json.loads(Path(path).read_text(encoding="utf-8"))
        pts = []
        for f in obj.get("features", []):
            lon, lat = f["geometry"]["coordinates"][:2]
            p = f.get("properties", {})
            pts.append({"lat": lat, "lon": lon,
                        "agbd": float(p.get("agbd", 0.0)), "rh98": float(p.get("rh98", 0.0))})
        return cls(points=pts)

    def query(self, lat: float, lon: float, radius_m: float = 300.0) -> dict[str, float]:
        """半径内足迹均值；无则取最近点。返回标准锚点字段（adapter 约定的 raw key）。"""
        if not self.points:
            return {}
        within, nearest, nd = [], None, float("inf")
        for p in self.points:
            d = _haversine(lat, lon, p["lat"], p["lon"])
            if d <= radius_m:
                within.append(p)
            if d < nd:
                nd, nearest = d, p
        use = within or ([nearest] if nearest else [])
        if not use:
            return {}
        agbd = sum(p["agbd"] for p in use) / len(use)
        rh98 = sum(p["rh98"] for p in use) / len(use)
        return {"gedi_agbd": round(agbd, 2), "gedi_rh98": round(rh98, 2),
                "gedi_n": len(within), "gedi_nearest_m": round(nd, 1)}


def _haversine(lat1, lon1, lat2, lon2) -> float:
    r = 6371000.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))
