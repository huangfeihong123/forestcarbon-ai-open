from __future__ import annotations

import json
import socket
from dataclasses import asdict, dataclass
from os import getenv

import requests


@dataclass(slots=True)
class ProbeResult:
    name: str
    url: str
    status_code: int | None
    reachable: bool
    note: str
    ip_resolved: bool


SOURCES = [
    ("Sentinel STAC", "https://earth-search.aws.element84.com/v1"),
    ("Copernicus Data Space STAC", "https://catalogue.dataspace.copernicus.eu/stac"),
    ("Planetary Computer STAC", "https://planetarycomputer.microsoft.com/api/stac/v1"),
    ("NASA CMR", "https://cmr.earthdata.nasa.gov/search/collections.json?page_size=1"),
    ("NSIDC", "https://nsidc.org/data/icesat-2"),
    ("OpenTopography", "https://portal.opentopography.org/API/globaldem"),
    ("Google Earth Engine", "https://earthengine.googleapis.com/$discovery/rest?version=v1"),
]


def _dns_resolvable(url: str) -> bool:
    host = url.split("//", 1)[-1].split("/", 1)[0]
    try:
        socket.getaddrinfo(host, 443)
        return True
    except socket.gaierror:
        return False


def probe(name: str, url: str) -> ProbeResult:
    dns_ok = _dns_resolvable(url)
    try:
        response = requests.get(url, timeout=12)
        note = "reachable"
        if response.status_code in {401, 403}:
            note = "endpoint reachable but authentication required"
        return ProbeResult(
            name=name,
            url=url,
            status_code=response.status_code,
            reachable=response.ok or response.status_code in {401, 403},
            note=note,
            ip_resolved=dns_ok,
        )
    except requests.RequestException as exc:
        proxy_state = "proxy-set" if getenv("HTTPS_PROXY") or getenv("https_proxy") else "no-proxy"
        return ProbeResult(
            name=name,
            url=url,
            status_code=None,
            reachable=False,
            note=f"{proxy_state}; {exc}",
            ip_resolved=dns_ok,
        )


def main() -> None:
    results = [asdict(probe(name, url)) for name, url in SOURCES]
    print(json.dumps(results, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()