from __future__ import annotations

import requests

SENTINEL_STAC_URL = "https://earth-search.aws.element84.com/v1/collections"
NASA_CMR_URL = "https://cmr.earthdata.nasa.gov/search/collections.json?page_size=3&keyword=GEDI"


def fetch_public_data_sources() -> dict[str, object]:
    results: dict[str, object] = {}

    sentinel = requests.get(SENTINEL_STAC_URL, timeout=12)
    sentinel.raise_for_status()
    sentinel_payload = sentinel.json()
    results["sentinel_stac"] = {
        "count": len(sentinel_payload.get("collections", [])),
        "sample_ids": [item.get("id") for item in sentinel_payload.get("collections", [])[:5]],
    }

    nasa = requests.get(NASA_CMR_URL, timeout=12)
    nasa.raise_for_status()
    nasa_payload = nasa.json()
    entries = nasa_payload.get("feed", {}).get("entry", [])
    results["nasa_cmr"] = {
        "count": len(entries),
        "sample_titles": [item.get("title") for item in entries[:3]],
    }
    return results