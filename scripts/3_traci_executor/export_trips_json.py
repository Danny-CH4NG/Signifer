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
from typing import Any, DefaultDict

# scripts/ -> import common.*
_SCRIPTS_DIR = Path(__file__).resolve().parent.parent
_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

from common.sumo_projection import (
    SumoNetLocation,
    apply_lon_lat_shift_to_path,
    first_traffic_light_junction_id,
    junction_wgs84,
    local_xy_to_lon_lat,
    lon_lat_shift_for_anchor,
    parse_junction_xy,
    parse_net_location,
)
from common.tls_links import parse_tls_incoming_lane_links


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


def _load_intersection_projection_ref(path: Path) -> tuple[str, float, float] | None:
    """Read ``intersection.id`` + ``projection_check`` center from intersection JSON."""
    try:
        with path.open("r", encoding="utf-8") as f:
            data = json.load(f)
    except OSError:
        return None
    inter = data.get("intersection") or {}
    jid = inter.get("id")
    pc = inter.get("projection_check") or {}
    lat = pc.get("center_lat")
    lon = pc.get("center_lon")
    if not jid or lat is None or lon is None:
        return None
    return str(jid), float(lon), float(lat)


def resolve_geo_alignment(
    commands_doc: dict[str, Any],
    net_file: Path,
    args: argparse.Namespace,
) -> tuple[dict[str, object], tuple[float, float] | None]:
    """
    Compute WGS84 shift so a reference junction matches expected lon/lat (e.g. OSM anchor).

    Returns (report_dict, (delta_lon, delta_lat)) or (report_dict, None).
    """
    if getattr(args, "no_geo_alignment", False):
        return (
            {
                "applied": False,
                "reason": "disabled_by_flag",
            },
            None,
        )

    ref_junction_id: str | None = None
    ref_lon: float | None = None
    ref_lat: float | None = None

    if args.geo_ref_lat is not None and args.geo_ref_lon is not None:
        ref_lat = float(args.geo_ref_lat)
        ref_lon = float(args.geo_ref_lon)
        ref_junction_id = args.geo_ref_junction_id
    elif args.geo_ref_json is not None:
        loaded = _load_intersection_projection_ref(Path(args.geo_ref_json))
        if loaded:
            ref_junction_id, ref_lon, ref_lat = loaded
    else:
        meta = commands_doc.get("meta") or {}
        pr = meta.get("projection_reference")
        if isinstance(pr, dict):
            ref_junction_id = pr.get("junctionId") or pr.get("junction_id")
            if pr.get("lat") is not None:
                ref_lat = float(pr["lat"])
            if pr.get("lon") is not None:
                ref_lon = float(pr["lon"])

        if ref_lon is None or ref_lat is None:
            candidate = _REPO_ROOT / "input" / "intersection_data.sample.json"
            if candidate.is_file():
                loaded = _load_intersection_projection_ref(candidate)
                if loaded:
                    jid, rlon, rlat = loaded
                    if ref_junction_id is None:
                        ref_junction_id = jid
                    if ref_lon is None:
                        ref_lon = rlon
                    if ref_lat is None:
                        ref_lat = rlat

    if ref_lon is None or ref_lat is None:
        return (
            {
                "applied": False,
                "reason": "no_projection_reference",
                "hint": "Set meta.projection_reference, use --geo-ref-json, or --geo-ref-lat/--geo-ref-lon.",
            },
            None,
        )

    if not ref_junction_id:
        ref_junction_id = first_traffic_light_junction_id(net_file)

    if not ref_junction_id:
        return (
            {
                "applied": False,
                "reason": "could_not_resolve_junction_id",
            },
            None,
        )

    if parse_junction_xy(net_file, ref_junction_id) is None:
        return (
            {
                "applied": False,
                "reason": "junction_not_in_net",
                "junctionId": ref_junction_id,
            },
            None,
        )

    projected = junction_wgs84(net_file, ref_junction_id)
    if projected is None:
        return (
            {
                "applied": False,
                "reason": "junction_projection_failed",
                "junctionId": ref_junction_id,
            },
            None,
        )

    proj_lon, proj_lat = projected
    dlon, dlat, err_m = lon_lat_shift_for_anchor(proj_lon, proj_lat, ref_lon, ref_lat)
    report: dict[str, object] = {
        "applied": True,
        "junctionId": ref_junction_id,
        "projectedCenterLonLat": [proj_lon, proj_lat],
        "referenceLonLat": [ref_lon, ref_lat],
        "deltaLon": dlon,
        "deltaLat": dlat,
        "errorMetersBefore": round(err_m, 4),
    }
    return report, (dlon, dlat)


def _merge_strategy_signal_files(
    scenario_dir: Path,
    strategy_ids: list[str],
    delta_lon: float,
    delta_lat: float,
    *,
    net_file: Path,
    commands_json: Path,
    geo_alignment_meta: dict[str, object] | None,
) -> dict[str, object] | None:
    """Merge per-strategy ``signals-<id>.json`` from run_strategy into one document."""
    strategies_out: list[dict[str, object]] = []
    for sid in strategy_ids:
        p = scenario_dir / f"signals-{sid}.json"
        if not p.is_file():
            continue
        with p.open("r", encoding="utf-8") as f:
            chunk = json.load(f)
        locs = chunk.get("signalLocations") or []
        for row in locs:
            pos = row.get("position")
            if isinstance(pos, list) and len(pos) >= 2:
                pos[0] = float(pos[0]) + delta_lon
                pos[1] = float(pos[1]) + delta_lat
        strategies_out.append(
            {
                "strategyId": sid,
                "programs": chunk.get("programs"),
                "appliedAdjustments": chunk.get("appliedAdjustments"),
                "signalLocations": locs,
                "timeline": chunk.get("timeline"),
            }
        )
    if not strategies_out:
        return None
    meta: dict[str, object] = {
        "crs": "EPSG:4326",
        "timeUnit": "seconds",
        "netFile": str(net_file),
        "commandsJson": str(commands_json.resolve()),
    }
    if geo_alignment_meta:
        meta["geoAlignment"] = geo_alignment_meta
    meta["tlsLinkMap"] = parse_tls_incoming_lane_links(net_file)
    return {"meta": meta, "strategies": strategies_out}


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


def _write_lanes_json(
    lanes_xy: dict[str, list[tuple[float, float]]],
    net_file: Path,
    loc: SumoNetLocation,
    commands_json: Path,
    output: Path,
    *,
    delta_lon: float = 0.0,
    delta_lat: float = 0.0,
    geo_alignment_meta: dict[str, object] | None = None,
) -> None:
    """Write lane centerlines (lon/lat) for deck.gl; same projection as trips."""
    lanes_out: list[dict[str, object]] = []
    for lid in sorted(lanes_xy.keys()):
        path: list[list[float]] = []
        for x, y in lanes_xy[lid]:
            lon, lat = local_xy_to_lon_lat(
                x,
                y,
                loc.net_offset_x,
                loc.net_offset_y,
                loc.proj_parameter,
            )
            path.append([lon + delta_lon, lat + delta_lat])
        lanes_out.append({"laneId": lid, "path": path})
    meta: dict[str, object] = {
        "crs": "EPSG:4326",
        "netFile": str(net_file),
        "commandsJson": str(commands_json.resolve()),
    }
    if geo_alignment_meta:
        meta["geoAlignment"] = geo_alignment_meta
    out_doc: dict[str, object] = {
        "meta": meta,
        "lanes": lanes_out,
    }
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("w", encoding="utf-8") as f:
        json.dump(out_doc, f, ensure_ascii=False, indent=2)
        f.write("\n")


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
    parser.add_argument(
        "--lanes-output",
        type=Path,
        default=None,
        help="Optional path to write lane centerlines JSON (same projection as trips; no extra FCD pass).",
    )
    parser.add_argument(
        "--no-geo-alignment",
        action="store_true",
        help="Disable junction-based WGS84 shift (use raw SUMO projection).",
    )
    parser.add_argument(
        "--geo-ref-json",
        type=Path,
        default=None,
        help="Intersection JSON with projection_check (e.g. input/intersection_data.sample.json).",
    )
    parser.add_argument(
        "--geo-ref-junction-id",
        type=str,
        default=None,
        help="Override junction id for geo alignment anchor.",
    )
    parser.add_argument(
        "--geo-ref-lat",
        type=float,
        default=None,
        help="Reference WGS84 latitude for anchor (use with --geo-ref-lon).",
    )
    parser.add_argument(
        "--geo-ref-lon",
        type=float,
        default=None,
        help="Reference WGS84 longitude for anchor (use with --geo-ref-lat).",
    )
    parser.add_argument(
        "--signals-output",
        type=Path,
        default=None,
        help="Merge per-strategy signals-<id>.json into this path (from run_strategy). Default: <output-dir>/signals.json.",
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

    geo_report, geo_delta = resolve_geo_alignment(doc, net_file, args)
    delta_lon = 0.0
    delta_lat = 0.0
    if geo_delta is not None:
        delta_lon, delta_lat = geo_delta
        for row in trips:
            pth = row.get("path")
            if isinstance(pth, list):
                apply_lon_lat_shift_to_path(pth, delta_lon, delta_lat)

    lanes_xy: dict[str, list[tuple[float, float]]] | None = None
    if not args.no_validation or args.lanes_output is not None:
        lanes_xy = _load_lane_polylines_xy(net_file)

    validation_report: dict[str, object] | None = None
    if not args.no_validation:
        assert lanes_xy is not None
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
            "geoAlignment": geo_report,
        },
        "trips": trips,
    }
    if validation_report is not None and geo_report is not None:
        out_doc["validation"] = {"laneCenter": validation_report, "geoAlignment": geo_report}
    elif validation_report is not None:
        out_doc["validation"] = validation_report
    elif geo_report is not None:
        out_doc["validation"] = {"geoAlignment": geo_report}

    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("w", encoding="utf-8") as f:
        json.dump(out_doc, f, ensure_ascii=False, indent=2)
        f.write("\n")

    if args.lanes_output is not None:
        assert lanes_xy is not None
        _write_lanes_json(
            lanes_xy,
            net_file,
            loc,
            args.commands_json.resolve(),
            args.lanes_output,
            delta_lon=delta_lon,
            delta_lat=delta_lat,
            geo_alignment_meta=geo_report if geo_report.get("applied") is True else None,
        )
        print(f"Wrote lanes to {args.lanes_output}", file=sys.stderr)

    signals_out = args.signals_output
    if signals_out is None:
        signals_out = args.output.parent / "signals.json"
    merged_signals = _merge_strategy_signal_files(
        scenario_dir,
        strategy_ids,
        delta_lon,
        delta_lat,
        net_file=net_file,
        commands_json=args.commands_json.resolve(),
        geo_alignment_meta=geo_report if geo_report.get("applied") is True else None,
    )
    if merged_signals is not None:
        signals_out.parent.mkdir(parents=True, exist_ok=True)
        with signals_out.open("w", encoding="utf-8") as f:
            json.dump(merged_signals, f, ensure_ascii=False, indent=2)
            f.write("\n")
        print(f"Wrote merged signals to {signals_out}", file=sys.stderr)

    if validation_report is not None and not validation_report.get("ok", True):
        print(
            "Lane center validation reported violations; see 'validation' in the JSON output.",
            file=sys.stderr,
        )
        sys.exit(2)


if __name__ == "__main__":
    main()
