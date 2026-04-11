from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import re
from typing import Iterable
import xml.etree.ElementTree as ET

from models import IncidentAnalysis, ResolvedLane, ScenarioFiles


MOVEMENT_BY_DIR = {
    "l": "left",
    "L": "left",
    "r": "right",
    "R": "right",
    "s": "through",
    "S": "through",
    "t": "uturn",
    "T": "uturn",
}

COMPASS_ALIASES = {
    "north": {"north", "northbound", "north side", "north approach", "n", "北", "北側", "北向", "北邊"},
    "south": {"south", "southbound", "south side", "south approach", "s", "南", "南側", "南向", "南邊"},
    "east": {"east", "eastbound", "east side", "east approach", "e", "東", "東側", "東向", "東邊"},
    "west": {"west", "westbound", "west side", "west approach", "w", "西", "西側", "西向", "西邊"},
}


class ScenarioDiscoveryError(ValueError):
    pass


@dataclass(frozen=True)
class LaneRecord:
    lane_id: str
    edge_id: str
    lane_index: int
    length_m: float
    speed_mps: float
    shape: tuple[tuple[float, float], ...]


@dataclass(frozen=True)
class ConnectionRecord:
    from_edge_id: str
    to_edge_id: str
    from_lane_index: int
    to_lane_index: int
    from_lane_id: str
    to_lane_id: str
    movement: str
    tl_id: str
    link_index: int


@dataclass(frozen=True)
class ApproachRecord:
    approach_id: str
    inbound_edge_id: str
    outbound_edge_ids: tuple[str, ...]
    compass: str
    entry_lanes: tuple[LaneRecord, ...]


@dataclass(frozen=True)
class NetworkIndex:
    scenario: ScenarioFiles
    junction_id: str
    tl_logic_id: str
    junction_point: tuple[float, float]
    lanes_by_id: dict[str, LaneRecord]
    lanes_by_edge: dict[str, tuple[LaneRecord, ...]]
    approaches_by_id: dict[str, ApproachRecord]
    connections_by_from_lane: dict[str, tuple[ConnectionRecord, ...]]
    controlled_connections: tuple[ConnectionRecord, ...]

    def get_approach(self, approach_hint: str) -> ApproachRecord:
        normalized = normalize_compass_hint(approach_hint)
        if normalized is None:
            available = ", ".join(sorted(self.approaches_by_id))
            raise ScenarioDiscoveryError(
                f"Could not map approach hint '{approach_hint}' to an available approach. Available: {available}"
            )
        try:
            return self.approaches_by_id[normalized]
        except KeyError as error:
            available = ", ".join(sorted(self.approaches_by_id))
            raise ScenarioDiscoveryError(
                f"Approach '{normalized}' is not available in this scenario. Available: {available}"
            ) from error


def discover_scenario_files(scenario_dir: str | Path, sumocfg_name: str | None = None) -> ScenarioFiles:
    scenario_path = Path(scenario_dir).expanduser().resolve()
    if not scenario_path.exists() or not scenario_path.is_dir():
        raise ScenarioDiscoveryError(f"Scenario directory does not exist: {scenario_path}")

    if sumocfg_name:
        sumocfg_file = scenario_path / sumocfg_name
        if not sumocfg_file.exists():
            raise ScenarioDiscoveryError(f"Specified sumocfg file was not found: {sumocfg_file}")
    else:
        candidates = sorted(scenario_path.glob("*.sumocfg"))
        if not candidates:
            raise ScenarioDiscoveryError(f"No .sumocfg file found under {scenario_path}")
        if len(candidates) > 1:
            names = ", ".join(path.name for path in candidates)
            raise ScenarioDiscoveryError(
                f"Multiple .sumocfg files found under {scenario_path}; specify one explicitly. Found: {names}"
            )
        sumocfg_file = candidates[0]

    root = ET.parse(sumocfg_file).getroot()
    input_node = root.find("input")
    if input_node is None:
        raise ScenarioDiscoveryError(f"SUMO config is missing <input>: {sumocfg_file}")

    net_value = _read_value(input_node.find("net-file"))
    if net_value is None:
        raise ScenarioDiscoveryError(f"SUMO config is missing input.net-file: {sumocfg_file}")
    net_file = (sumocfg_file.parent / net_value).resolve()
    if not net_file.exists():
        raise ScenarioDiscoveryError(f"Referenced net.xml does not exist: {net_file}")

    route_value = _read_value(input_node.find("route-files"))
    route_file = (sumocfg_file.parent / route_value).resolve() if route_value else None
    if route_file is not None and not route_file.exists():
        route_file = None

    additional_value = _read_value(input_node.find("additional-files"))
    additional_files: list[Path] = []
    if additional_value:
        for chunk in additional_value.split(","):
            additional_path = (sumocfg_file.parent / chunk.strip()).resolve()
            if additional_path.exists():
                additional_files.append(additional_path)

    return ScenarioFiles(
        scenario_dir=scenario_path,
        sumocfg_file=sumocfg_file,
        net_file=net_file,
        route_file=route_file,
        additional_files=tuple(additional_files),
    )


def build_network_index(scenario: ScenarioFiles, preferred_tl_id: str | None = None) -> NetworkIndex:
    root = ET.parse(scenario.net_file).getroot()
    junctions = {
        junction.get("id"): (float(junction.get("x", "0")), float(junction.get("y", "0")))
        for junction in root.findall("junction")
        if junction.get("id") is not None
    }
    tl_logic_id = _discover_primary_tl_id(root, preferred_tl_id, scenario.net_file)
    junction_id = tl_logic_id
    if junction_id not in junctions:
        raise ScenarioDiscoveryError(f"Primary tlLogic '{tl_logic_id}' is not present as a junction in {scenario.net_file}")
    junction_point = junctions[junction_id]

    lanes_by_id: dict[str, LaneRecord] = {}
    lanes_by_edge: dict[str, tuple[LaneRecord, ...]] = {}
    edge_meta: dict[str, dict[str, str | tuple[tuple[float, float], ...]]] = {}

    for edge in root.findall("edge"):
        edge_id = edge.get("id")
        if edge_id is None:
            continue
        shape = _parse_shape(edge.get("shape"))
        edge_meta[edge_id] = {
            "from": edge.get("from", ""),
            "to": edge.get("to", ""),
            "function": edge.get("function", ""),
            "shape": shape,
        }
        lane_records: list[LaneRecord] = []
        for lane in edge.findall("lane"):
            lane_id = lane.get("id")
            lane_index = lane.get("index")
            if lane_id is None or lane_index is None:
                continue
            lane_record = LaneRecord(
                lane_id=lane_id,
                edge_id=edge_id,
                lane_index=int(lane_index),
                length_m=float(lane.get("length", "0")),
                speed_mps=float(lane.get("speed", "0")),
                shape=_parse_shape(lane.get("shape")) or shape,
            )
            lanes_by_id[lane_id] = lane_record
            lane_records.append(lane_record)
        if lane_records:
            lanes_by_edge[edge_id] = tuple(sorted(lane_records, key=lambda record: record.lane_index))

    controlled_connections = _parse_controlled_connections(root, tl_logic_id, lanes_by_id)
    connections_by_from_lane: dict[str, list[ConnectionRecord]] = {}
    for connection in controlled_connections:
        connections_by_from_lane.setdefault(connection.from_lane_id, []).append(connection)

    outbound_by_inbound: dict[str, set[str]] = {}
    for connection in controlled_connections:
        outbound_by_inbound.setdefault(connection.from_edge_id, set()).add(connection.to_edge_id)

    approaches_by_id: dict[str, ApproachRecord] = {}
    for inbound_edge_id, outbound_edges in outbound_by_inbound.items():
        meta = edge_meta.get(inbound_edge_id)
        if meta is None:
            continue
        if meta.get("function"):
            continue
        approach_id = _edge_to_compass(inbound_edge_id, meta, junction_point, junctions)
        approaches_by_id[approach_id] = ApproachRecord(
            approach_id=approach_id,
            inbound_edge_id=inbound_edge_id,
            outbound_edge_ids=tuple(sorted(outbound_edges)),
            compass=approach_id,
            entry_lanes=lanes_by_edge.get(inbound_edge_id, ()),
        )

    if not approaches_by_id:
        raise ScenarioDiscoveryError(f"No controlled inbound approaches found in {scenario.net_file}")

    return NetworkIndex(
        scenario=scenario,
        junction_id=junction_id,
        tl_logic_id=tl_logic_id,
        junction_point=junction_point,
        lanes_by_id=lanes_by_id,
        lanes_by_edge=lanes_by_edge,
        approaches_by_id=approaches_by_id,
        connections_by_from_lane={key: tuple(value) for key, value in connections_by_from_lane.items()},
        controlled_connections=controlled_connections,
    )


def resolve_analysis_to_lanes(index: NetworkIndex, analysis: IncidentAnalysis) -> list[ResolvedLane]:
    approach = index.get_approach(analysis.approach_hint)
    if not approach.entry_lanes:
        raise ScenarioDiscoveryError(f"Approach '{approach.approach_id}' has no entry lanes to close")

    travel_direction = normalize_compass_hint(analysis.travel_direction)
    desired_movement = normalize_movement(analysis.target_movement)

    if desired_movement == "unknown" and travel_direction is not None:
        desired_movement = infer_movement_from_travel(approach.approach_id, travel_direction)

    candidate_lanes = approach.entry_lanes
    if desired_movement != "unknown":
        filtered_candidates = tuple(
            lane
            for lane in approach.entry_lanes
            if desired_movement in {connection.movement for connection in index.connections_by_from_lane.get(lane.lane_id, ())}
        )
        if filtered_candidates:
            candidate_lanes = filtered_candidates

    selected_lanes = _select_target_lanes(candidate_lanes, analysis.lane_selector, analysis.lane_count)

    resolved: list[ResolvedLane] = []
    for lane in selected_lanes:
        lane_movements = sorted(
            {
                connection.movement
                for connection in index.connections_by_from_lane.get(lane.lane_id, ())
            }
        )
        movement = desired_movement
        if movement == "unknown":
            movement = lane_movements[0] if lane_movements else "unknown"
        elif lane_movements and movement not in lane_movements:
            raise ScenarioDiscoveryError(
                f"Lane '{lane.lane_id}' does not serve movement '{movement}'. Available: {', '.join(lane_movements)}"
            )

        resolved.append(
            ResolvedLane(
                approach_id=approach.approach_id,
                edge_id=lane.edge_id,
                lane_index=lane.lane_index,
                lane_id=lane.lane_id,
                lane_position=describe_lane_position(approach.entry_lanes, lane),
                movement=movement,
                travel_direction=travel_direction or "unknown",
                closure_scope=analysis.closure_scope,
                reason=analysis.closure_condition,
            )
        )
    return resolved


def validate_resolved_lanes(index: NetworkIndex, resolved_lanes: Iterable[ResolvedLane]) -> tuple[bool, bool, list[str], list[str]]:
    missing_lane_ids: list[str] = []
    mismatched_lane_indexes: list[str] = []
    for lane in resolved_lanes:
        lane_record = index.lanes_by_id.get(lane.lane_id)
        if lane_record is None:
            missing_lane_ids.append(lane.lane_id)
            continue
        if lane_record.edge_id != lane.edge_id or lane_record.lane_index != lane.lane_index:
            mismatched_lane_indexes.append(
                f"{lane.lane_id}: expected {lane.edge_id}/{lane.lane_index}, actual {lane_record.edge_id}/{lane_record.lane_index}"
            )
    return (
        not missing_lane_ids,
        not mismatched_lane_indexes,
        missing_lane_ids,
        mismatched_lane_indexes,
    )


def normalize_compass_hint(text: str | None) -> str | None:
    if not text:
        return None
    normalized = text.strip().lower()
    for compass, aliases in COMPASS_ALIASES.items():
        if normalized in aliases:
            return compass
    for compass, aliases in COMPASS_ALIASES.items():
        if any(alias in normalized for alias in aliases):
            return compass
    return None


def normalize_movement(text: str | None) -> str:
    if not text:
        return "unknown"
    normalized = text.strip().lower()
    if normalized in {"left", "左轉", "左"}:
        return "left"
    if normalized in {"through", "straight", "直行", "直"}:
        return "through"
    if normalized in {"right", "右轉", "右"}:
        return "right"
    if normalized in {"uturn", "u-turn", "迴轉", "回轉"}:
        return "uturn"
    return "unknown"


def infer_movement_from_travel(approach_id: str, travel_direction: str) -> str:
    ordered = ["north", "east", "south", "west"]
    if approach_id not in ordered or travel_direction not in ordered:
        return "unknown"
    origin_index = ordered.index(approach_id)
    destination_index = ordered.index(travel_direction)
    delta = (destination_index - origin_index) % 4
    if delta == 2:
        return "through"
    if delta == 1:
        return "left"
    if delta == 3:
        return "right"
    return "uturn"


def describe_lane_position(entry_lanes: tuple[LaneRecord, ...], lane: LaneRecord) -> str:
    ordered = tuple(sorted(entry_lanes, key=lambda record: record.lane_index, reverse=True))
    if len(ordered) == 1:
        return "single"
    position = ordered.index(lane)
    if position == 0:
        return "leftmost"
    if position == len(ordered) - 1:
        return "rightmost"
    if len(ordered) % 2 == 1 and position == len(ordered) // 2:
        return "middle"
    return f"lane_{position + 1}_of_{len(ordered)}"


def _select_target_lanes(
    entry_lanes: tuple[LaneRecord, ...],
    lane_selector: str,
    lane_count: int,
) -> tuple[LaneRecord, ...]:
    ordered = tuple(sorted(entry_lanes, key=lambda record: record.lane_index, reverse=True))
    selector = lane_selector or "unknown"
    if selector == "all":
        return ordered[:lane_count]
    if selector == "leftmost":
        return ordered[:lane_count]
    if selector == "rightmost":
        return ordered[-lane_count:]
    if selector == "middle":
        middle_index = len(ordered) // 2
        return (ordered[middle_index],)
    if len(ordered) == 1:
        return ordered
    middle_index = len(ordered) // 2
    start = max(0, middle_index - (lane_count - 1) // 2)
    end = min(len(ordered), start + lane_count)
    return ordered[start:end]


def _discover_primary_tl_id(root: ET.Element, preferred_tl_id: str | None, net_file: Path) -> str:
    counts: dict[str, int] = {}
    for connection in root.findall("connection"):
        tl_id = connection.get("tl")
        if tl_id:
            counts[tl_id] = counts.get(tl_id, 0) + 1
    if not counts:
        raise ScenarioDiscoveryError("No traffic-light-controlled connections were found in the net.xml")
    if preferred_tl_id:
        if preferred_tl_id not in counts:
            available = ", ".join(sorted(counts))
            raise ScenarioDiscoveryError(
                f"Requested junction/tl id '{preferred_tl_id}' is not present. Available: {available}"
            )
        return preferred_tl_id
    for token in _numeric_tokens_from_name(net_file.name):
        if token in counts:
            return token
    return max(counts.items(), key=lambda item: item[1])[0]


def _parse_controlled_connections(
    root: ET.Element,
    tl_logic_id: str,
    lanes_by_id: dict[str, LaneRecord],
) -> tuple[ConnectionRecord, ...]:
    records: list[ConnectionRecord] = []
    for connection in root.findall("connection"):
        if connection.get("tl") != tl_logic_id:
            continue
        from_edge_id = connection.get("from")
        to_edge_id = connection.get("to")
        from_lane_index = connection.get("fromLane")
        to_lane_index = connection.get("toLane")
        if None in (from_edge_id, to_edge_id, from_lane_index, to_lane_index):
            continue
        from_lane_id = f"{from_edge_id}_{from_lane_index}"
        to_lane_id = f"{to_edge_id}_{to_lane_index}"
        if from_lane_id not in lanes_by_id or to_lane_id not in lanes_by_id:
            continue
        records.append(
            ConnectionRecord(
                from_edge_id=from_edge_id,
                to_edge_id=to_edge_id,
                from_lane_index=int(from_lane_index),
                to_lane_index=int(to_lane_index),
                from_lane_id=from_lane_id,
                to_lane_id=to_lane_id,
                movement=MOVEMENT_BY_DIR.get(connection.get("dir", ""), "unknown"),
                tl_id=tl_logic_id,
                link_index=int(connection.get("linkIndex", "0")),
            )
        )
    return tuple(records)


def _edge_to_compass(
    edge_id: str,
    edge_meta: dict[str, str | tuple[tuple[float, float], ...]],
    junction_point: tuple[float, float],
    junctions: dict[str, tuple[float, float]],
) -> str:
    from_node = str(edge_meta.get("from", ""))
    reference = junctions.get(from_node)
    if reference is None:
        shape = tuple(edge_meta.get("shape", ()))
        if shape:
            reference = shape[0]
    if reference is None:
        raise ScenarioDiscoveryError(f"Cannot determine compass orientation for edge {edge_id}")
    dx = reference[0] - junction_point[0]
    dy = reference[1] - junction_point[1]
    if abs(dy) >= abs(dx):
        return "north" if dy > 0 else "south"
    return "east" if dx > 0 else "west"


def _parse_shape(raw: str | None) -> tuple[tuple[float, float], ...]:
    if not raw:
        return ()
    points: list[tuple[float, float]] = []
    for chunk in raw.split():
        x_text, y_text = chunk.split(",")
        points.append((float(x_text), float(y_text)))
    return tuple(points)


def _read_value(element: ET.Element | None) -> str | None:
    if element is None:
        return None
    return element.get("value")


def _numeric_tokens_from_name(name: str) -> tuple[str, ...]:
    return tuple(re.findall(r"\d+", name))
