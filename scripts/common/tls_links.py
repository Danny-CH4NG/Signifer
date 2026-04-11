"""Parse SUMO net.xml: traffic-light id -> incoming lane per linkIndex (matches TraCI RYG state string)."""

from __future__ import annotations

import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any


def parse_tls_incoming_lane_links(net_file: Path | str) -> dict[str, list[dict[str, Any]]]:
    """
    For each ``<connection tl="...">``, map ``linkIndex`` to incoming lane id ``{from}_{fromLane}``.

    ``trafficlight.getRedYellowGreenState(id)[linkIndex]`` uses the same ordering.
    """
    path = Path(net_file)
    root = ET.parse(path).getroot()
    by_tls: dict[str, dict[int, str]] = {}
    for conn in root.findall("connection"):
        tls = conn.get("tl")
        if not tls:
            continue
        li_raw = conn.get("linkIndex")
        from_e = conn.get("from")
        fl = conn.get("fromLane")
        if li_raw is None or from_e is None or fl is None:
            continue
        try:
            idx = int(li_raw)
        except ValueError:
            continue
        lane_id = f"{from_e}_{fl}"
        by_tls.setdefault(str(tls), {})[idx] = lane_id

    out: dict[str, list[dict[str, Any]]] = {}
    for tls_id in sorted(by_tls.keys()):
        idx_map = by_tls[tls_id]
        if not idx_map:
            continue
        max_i = max(idx_map.keys())
        links: list[dict[str, Any]] = []
        for i in range(max_i + 1):
            if i in idx_map:
                links.append({"linkIndex": i, "laneId": idx_map[i]})
        out[tls_id] = links
    return out
