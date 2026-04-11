"""
Merge multiple SUMO FCD XML exports into one deck.gl TripsLayer-friendly JSON.

Each trip record contains strategyId, vehicleId, path (lon/lat), and timestamps (seconds).
"""
from __future__ import annotations

import argparse
import json
import math
import random
import re
import sys
import xml.etree.ElementTree as ET
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import DefaultDict

# scripts/ -> import common.*
_SCRIPTS_DIR = Path(__file__).resolve().parent.parent
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

from common.sumo_projection import SumoNetLocation, local_xy_to_lon_lat, parse_net_location


@dataclass(frozen=True)
class FcdSample:
    time_s: float
    x: float
    y: float
    lane_id: str


def _resolve_commands_paths(commands_json: Path) -> tuple[Path, Path]:
    """Return (scenario_dir, net_file) as resolved Paths."""
    with commands_json.open("r", encoding="utf-8") as f:
        doc = json.load(f)
    meta = doc.get("meta") or {}
    raw_scenario = meta.get("scenario_dir")
    raw_net = meta.get("net_file")
    if not raw_scenario or not raw_net:
        raise ValueError("commands.json meta must include scenario_dir and net_file")
    base = commands_json.parent
    scenario = Path(raw_scenario).expanduser()
    if not scenario.is_absolute():
        scenario = (base / scenario).resolve()
    else:
        scenario = scenario.resolve()
    net = Path(raw_net).expanduser()
    if not net.is_absolute():
        for candidate in (scenario / net, scenario / net.name, base / net):
            if candidate.is_file():
                net = candidate.resolve()
                break
        else:
            net = (scenario / net.name).resolve()
    else:
        net = net.resolve()
    if not scenario.is_dir():
        raise FileNotFoundError(f"scenario_dir not found: {scenario}")
    if not net.is_file():
        raise FileNotFoundError(f"net_file not found: {net}")
    return scenario, net


def _load_lane_polylines_xy(net_file: Path) -> dict[str, list[tuple[float, float]]]:
    """Lane id -> polyline vertices in SUMO (x, y) plane."""
    root = ET.parse(net_file).getroot()
    out: dict[str, list[tuple[float, float]]] = {}
    for edge in root.findall("edge"):
        for lane in edge.findall("lane"):
            lid = lane.get("id")
            shape = lane.get("shape")
            if not lid or not shape:
                continue
            pts: list[tuple[float, float]] = []
            for token in shape.split():
                if "," not in token:
                    continue
                sx, sy = token.split(",", 1)
                pts.append((float(sx), float(sy)))
            if pts:
                out[str(lid)] = pts
    return out


def _point_to_polyline_distance_m(
    px: float,
    py: float,
    polyline: list[tuple[float, float]],
) -> float:
    """Minimum distance from p to any segment of the polyline (planar meters)."""
    if len(polyline) < 2:
        if not polyline:
            return float("inf")
        return math.hypot(px - polyline[0][0], py - polyline[0][1])
    best = float("inf")
    for i in range(len(polyline) - 1):
        ax, ay = polyline[i]
        bx, by = polyline[i + 1]
        best = min(best, _point_to_segment(px, py, ax, ay, bx, by))
    return best


def _point_to_segment(px: float, py: float, ax: float, ay: float, bx: float, by: float) -> float:
    abx, aby = bx - ax, by - ay
    apx, apy = px - ax, py - ay
    ab2 = abx * abx + aby * aby
    if ab2 < 1e-18:
        return math.hypot(px - ax, py - ay)
    t = max(0.0, min(1.0, (apx * abx + apy * aby) / ab2))
    qx = ax + t * abx
    qy = ay + t * aby
    return math.hypot(px - qx, py - qy)


_TIMESTEP_RE = re.compile(r'<timestep\s+[^>]*\btime="([^"]+)"')
_ATTR_RE = re.compile(r'(\w+)="([^"]*)"')


def _parse_fcd_file(
    fcd_path: Path,
    strategy_id: str,
    accumulator: DefaultDict[tuple[str, str], list[FcdSample]],
) -> None:
    """
    Stream-parse one FCD file (line-based; avoids ElementTree limits on very large XML).

    Expects lines containing ``<timestep time="...">`` and self-closing ``<vehicle .../>``.
    """
    current_time = 0.0
    with fcd_path.open("r", encoding="utf-8", errors="replace") as f:
        for line in f:
            ts_m = _TIMESTEP_RE.search(line)
            if ts_m:
                try:
                    current_time = float(ts_m.group(1))
                except ValueError:
                    current_time = 0.0
                continue
            if "<vehicle" not in line or "/>" not in line:
                continue
            attrs: dict[str, str] = {}
            for m in _ATTR_RE.finditer(line):
                attrs[m.group(1)] = m.group(2)
            vid = attrs.get("id")
            if not vid:
                continue
            try:
                x = float(attrs.get("x", "0"))
                y = float(attrs.get("y", "0"))
            except ValueError:
                continue
            lane_id = str(attrs.get("lane", "") or "")
            accumulator[(strategy_id, vid)].append(
                FcdSample(time_s=current_time, x=x, y=y, lane_id=lane_id)
            )


def _build_trips(
    raw: DefaultDict[tuple[str, str], list[FcdSample]],
    loc: SumoNetLocation,
) -> list[dict[str, object]]:
    trips: list[dict[str, object]] = []
    for (strategy_id, vehicle_id), samples in raw.items():
        samples.sort(key=lambda s: s.time_s)
        path: list[list[float]] = []
        timestamps: list[float] = []
        for s in samples:
            lon, lat = local_xy_to_lon_lat(
                s.x,
                s.y,
                loc.net_offset_x,
                loc.net_offset_y,
                loc.proj_parameter,
            )
            path.append([lon, lat])
            timestamps.append(s.time_s)
        trips.append(
            {
                "strategyId": strategy_id,
                "vehicleId": vehicle_id,
                "path": path,
                "timestamps": timestamps,
            }
        )
    trips.sort(key=lambda row: (str(row["strategyId"]), str(row["vehicleId"])))
    return trips


def _validate_lane_center(
    raw: DefaultDict[tuple[str, str], list[FcdSample]],
    lanes_xy: dict[str, list[tuple[float, float]]],
    *,
    sample_limit: int,
    max_offset_m: float,
    rng: random.Random,
) -> dict[str, object]:
    """Sample FCD points and measure distance to lane centerline in SUMO XY (meters)."""
    all_points: list[tuple[str, str, FcdSample]] = []
    for (strategy_id, vehicle_id), samples in raw.items():
        for s in samples:
            all_points.append((strategy_id, vehicle_id, s))
    if not all_points:
        return {"ok": True, "sampled": 0, "violations": [], "maxOffsetMeters": None}

    if len(all_points) > sample_limit:
        all_points = rng.sample(all_points, sample_limit)

    violations: list[dict[str, object]] = []
    max_d = 0.0
    for strategy_id, vehicle_id, s in all_points:
        poly = lanes_xy.get(s.lane_id)
        if not poly:
            continue
        d = _point_to_polyline_distance_m(s.x, s.y, poly)
        max_d = max(max_d, d)
        if d > max_offset_m:
            violations.append(
                {
                    "strategyId": strategy_id,
                    "vehicleId": vehicle_id,
                    "time": s.time_s,
                    "laneId": s.lane_id,
                    "offsetMeters": round(d, 3),
                }
            )

    return {
        "ok": len(violations) == 0,
        "sampled": len(all_points),
        "violations": violations[:50],
        "violationsTruncated": len(violations) > 50,
        "maxOffsetMeters": round(max_d, 4),
        "maxAllowedMeters": max_offset_m,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Convert SUMO FCD XML files to one deck.gl TripsLayer JSON.")
    parser.add_argument(
        "--commands-json",
        type=Path,
        required=True,
        help="commands.json (meta.net_file and scenario_dir locate the network and default FCD names).",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=Path("trips.json"),
        help="Output JSON path (default: ./trips.json).",
    )
    parser.add_argument(
        "--strategy-fcd",
        nargs=2,
        action="append",
        metavar=("STRATEGY_ID", "PATH"),
        help="Override FCD path for a strategy (repeatable). Default: <scenario_dir>/fcd-<strategy_id>.xml",
    )
    parser.add_argument(
        "--no-validation",
        action="store_true",
        help="Skip lane centerline offset check.",
    )
    parser.add_argument(
        "--validation-sample-size",
        type=int,
        default=5000,
        help="Max FCD points to sample for lane-center validation (default: 5000).",
    )
    parser.add_argument(
        "--max-lane-offset-m",
        type=float,
        default=2.5,
        help="Max allowed distance from vehicle (x,y) to lane centerline in meters (default: 2.5).",
    )
    parser.add_argument(
        "--seed",
        type=int,
        default=42,
        help="RNG seed for validation subsampling.",
    )
    args = parser.parse_args()

    scenario_dir, net_file = _resolve_commands_paths(args.commands_json.resolve())
    with args.commands_json.open("r", encoding="utf-8") as f:
        doc = json.load(f)
    strategies = doc.get("strategies") or []
    strategy_ids = [str(s["id"]) for s in strategies if isinstance(s, dict) and s.get("id")]

    overrides: dict[str, Path] = {}
    if args.strategy_fcd:
        for sid, p in args.strategy_fcd:
            overrides[sid] = Path(p).expanduser().resolve()

    fcd_pairs: list[tuple[str, Path]] = []
    for sid in strategy_ids:
        path = overrides.get(sid, scenario_dir / f"fcd-{sid}.xml")
        if not path.is_file():
            raise FileNotFoundError(f"Missing FCD for strategy '{sid}': {path}")
        fcd_pairs.append((sid, path))

    loc = parse_net_location(net_file)
    accumulator: DefaultDict[tuple[str, str], list[FcdSample]] = defaultdict(list)
    for strategy_id, fcd_path in fcd_pairs:
        _parse_fcd_file(fcd_path, strategy_id, accumulator)

    trips = _build_trips(accumulator, loc)

    validation_report: dict[str, object] | None = None
    if not args.no_validation:
        lanes_xy = _load_lane_polylines_xy(net_file)
        rng = random.Random(args.seed)
        validation_report = _validate_lane_center(
            accumulator,
            lanes_xy,
            sample_limit=args.validation_sample_size,
            max_offset_m=args.max_lane_offset_m,
            rng=rng,
        )

    out_doc: dict[str, object] = {
        "meta": {
            "crs": "EPSG:4326",
            "timeUnit": "seconds",
            "netFile": str(net_file),
            "commandsJson": str(args.commands_json.resolve()),
            "fcdSources": [{"strategyId": sid, "path": str(p)} for sid, p in fcd_pairs],
            "projParameter": loc.proj_parameter,
            "netOffset": [loc.net_offset_x, loc.net_offset_y],
        },
        "trips": trips,
    }
    if validation_report is not None:
        out_doc["validation"] = validation_report

    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("w", encoding="utf-8") as f:
        json.dump(out_doc, f, ensure_ascii=False, indent=2)
        f.write("\n")

    if validation_report is not None and not validation_report.get("ok", True):
        print(
            "Lane center validation reported violations; see 'validation' in the JSON output.",
            file=sys.stderr,
        )
        sys.exit(2)


if __name__ == "__main__":
    main()
