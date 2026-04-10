from __future__ import annotations

from dataclasses import dataclass, field
import json
from pathlib import Path
from typing import Any


ALLOWED_MOVEMENTS = {"left", "through", "right", "uturn"}
ALLOWED_SIGNAL_STATES = {"r", "y", "g", "G", "o", "O", "s", "u"}


class SchemaError(ValueError):
    pass


@dataclass(frozen=True)
class Point:
    x: float
    y: float
    lat: float | None = None
    lon: float | None = None


@dataclass(frozen=True)
class ProjectionCheck:
    center_lat: float
    center_lon: float
    expected_proj_contains: tuple[str, ...] = ("+proj=utm", "+zone=51", "+datum=WGS84")
    max_center_error_m: float = 25.0


@dataclass(frozen=True)
class OsmIntersection:
    traffic_signal_node_id: str
    junction_id: str


@dataclass(frozen=True)
class Lane:
    id: str
    movements: tuple[str, ...] = ()
    lane_role: str | None = None
    disallow_movements: tuple[str, ...] = ()


@dataclass(frozen=True)
class ApproachOsmRefs:
    incoming_edge_ids: tuple[str, ...]
    outgoing_edge_ids: tuple[str, ...]

    @property
    def primary_incoming_edge_id(self) -> str:
        if not self.incoming_edge_ids:
            raise SchemaError("Approach does not define incoming_edge_ids")
        return self.incoming_edge_ids[0]

    @property
    def primary_outgoing_edge_id(self) -> str:
        if not self.outgoing_edge_ids:
            raise SchemaError("Approach does not define outgoing_edge_ids")
        return self.outgoing_edge_ids[0]


@dataclass(frozen=True)
class Approach:
    id: str
    direction: str
    road_name: str
    point: Point
    speed_kph: float
    lane_width_m: float
    entry_lanes: tuple[Lane, ...]
    exit_lanes: tuple[Lane, ...]
    osm_refs: ApproachOsmRefs | None = None


@dataclass(frozen=True)
class Connection:
    from_approach: str
    from_lane: int
    to_approach: str
    to_lane: int
    movement: str
    signal_group: str
    enabled: bool = True
    from_edge_id: str | None = None
    to_edge_id: str | None = None


@dataclass(frozen=True)
class Phase:
    name: str
    duration: int
    signal_groups: dict[str, str] = field(default_factory=dict)
    state: str | None = None


@dataclass(frozen=True)
class VehicleType:
    id: str
    accel: float = 2.6
    decel: float = 4.5
    sigma: float = 0.5
    length: float = 5.0
    maxSpeed: float = 13.9


@dataclass(frozen=True)
class Flow:
    id: str
    from_approach: str
    from_lane: int
    to_approach: str
    to_lane: int
    vehicle_type: str
    vehicles_per_hour: float
    begin: int
    end: int


@dataclass(frozen=True)
class Intersection:
    id: str
    name: str
    center: Point
    osm: OsmIntersection
    projection_check: ProjectionCheck
    default_speed_kph: float
    default_lane_width_m: float
    tl_type: str
    program_id: str
    offset: int


@dataclass(frozen=True)
class SignalPlan:
    cycle_length: int | None
    phases: tuple[Phase, ...]


@dataclass(frozen=True)
class TrafficDemand:
    begin: int
    end: int
    vehicle_types: tuple[VehicleType, ...]
    flows: tuple[Flow, ...]


@dataclass(frozen=True)
class IntersectionConfig:
    intersection: Intersection
    approaches: tuple[Approach, ...]
    connections: tuple[Connection, ...]
    signal_plan: SignalPlan
    traffic_demand: TrafficDemand
    metadata: dict[str, Any]

    @property
    def approach_map(self) -> dict[str, Approach]:
        return {approach.id: approach for approach in self.approaches}

    @property
    def connection_keys(self) -> set[tuple[str, int, str, int]]:
        return {
            (connection.from_approach, connection.from_lane, connection.to_approach, connection.to_lane)
            for connection in self.connections
            if connection.enabled
        }

    @property
    def signal_groups(self) -> set[str]:
        return {connection.signal_group for connection in self.connections if connection.enabled}

    @property
    def enabled_connections(self) -> tuple[Connection, ...]:
        return tuple(connection for connection in self.connections if connection.enabled)


def _require_keys(data: dict[str, Any], keys: tuple[str, ...], scope: str) -> None:
    missing = [key for key in keys if key not in data]
    if missing:
        raise SchemaError(f"Missing required keys in {scope}: {', '.join(missing)}")


def _load_json(path: Path) -> dict[str, Any]:
    with path.open("r", encoding="utf-8") as file:
        return json.load(file)


def _parse_point(data: dict[str, Any], scope: str) -> Point:
    _require_keys(data, ("x", "y"), scope)
    return Point(
        x=float(data["x"]),
        y=float(data["y"]),
        lat=float(data["lat"]) if data.get("lat") is not None else None,
        lon=float(data["lon"]) if data.get("lon") is not None else None,
    )


def _parse_lane(data: dict[str, Any], scope: str, allow_empty_movements: bool) -> Lane:
    _require_keys(data, ("id",), scope)
    movements = tuple(data.get("movements", data.get("allow_movements", ())))
    if not allow_empty_movements and not movements:
        raise SchemaError(f"{scope} must define at least one movement")
    for movement in movements:
        if movement not in ALLOWED_MOVEMENTS:
            raise SchemaError(f"Unsupported movement '{movement}' in {scope}")
    disallow_movements = tuple(data.get("disallow_movements", ()))
    for movement in disallow_movements:
        if movement not in ALLOWED_MOVEMENTS:
            raise SchemaError(f"Unsupported disallow movement '{movement}' in {scope}")
    overlap = set(movements) & set(disallow_movements)
    if overlap:
        raise SchemaError(f"{scope} has overlapping allow/disallow movements: {', '.join(sorted(overlap))}")
    return Lane(
        id=str(data["id"]),
        movements=movements,
        lane_role=str(data["lane_role"]) if data.get("lane_role") is not None else None,
        disallow_movements=disallow_movements,
    )


def _parse_approach_osm_refs(data: dict[str, Any], scope: str) -> ApproachOsmRefs:
    _require_keys(data, ("incoming_edge_ids", "outgoing_edge_ids"), scope)
    incoming_edge_ids = tuple(str(edge_id) for edge_id in data["incoming_edge_ids"])
    outgoing_edge_ids = tuple(str(edge_id) for edge_id in data["outgoing_edge_ids"])
    if not incoming_edge_ids and not outgoing_edge_ids:
        raise SchemaError(f"{scope} must include at least one incoming or outgoing edge id")
    return ApproachOsmRefs(incoming_edge_ids=incoming_edge_ids, outgoing_edge_ids=outgoing_edge_ids)


def _parse_approach(data: dict[str, Any], defaults: Intersection, scope: str) -> Approach:
    _require_keys(data, ("id", "point", "entry_lanes", "exit_lanes"), scope)
    entry_lanes = tuple(
        _parse_lane(lane_data, f"{scope}.entry_lanes[{index}]", allow_empty_movements=False)
        for index, lane_data in enumerate(data["entry_lanes"])
    )
    exit_lanes = tuple(
        _parse_lane(lane_data, f"{scope}.exit_lanes[{index}]", allow_empty_movements=True)
        for index, lane_data in enumerate(data["exit_lanes"])
    )
    if not entry_lanes and not exit_lanes:
        raise SchemaError(f"{scope} must contain at least one entry lane or one exit lane")
    return Approach(
        id=str(data["id"]),
        direction=str(data.get("direction", data["id"])),
        road_name=str(data.get("road_name", data["id"])),
        point=_parse_point(data["point"], f"{scope}.point"),
        speed_kph=float(data.get("speed_kph", defaults.default_speed_kph)),
        lane_width_m=float(data.get("lane_width_m", defaults.default_lane_width_m)),
        entry_lanes=entry_lanes,
        exit_lanes=exit_lanes,
        osm_refs=_parse_approach_osm_refs(data["osm_refs"], f"{scope}.osm_refs") if data.get("osm_refs") is not None else None,
    )


def _parse_connection(data: dict[str, Any], scope: str) -> Connection:
    _require_keys(data, ("from", "from_lane", "to", "to_lane", "movement", "signal_group"), scope)
    movement = str(data["movement"])
    if movement not in ALLOWED_MOVEMENTS:
        raise SchemaError(f"Unsupported movement '{movement}' in {scope}")
    return Connection(
        from_approach=str(data["from"]),
        from_lane=int(data["from_lane"]),
        to_approach=str(data["to"]),
        to_lane=int(data["to_lane"]),
        movement=movement,
        signal_group=str(data["signal_group"]),
        enabled=bool(data.get("enabled", True)),
        from_edge_id=str(data["from_edge_id"]) if data.get("from_edge_id") is not None else None,
        to_edge_id=str(data["to_edge_id"]) if data.get("to_edge_id") is not None else None,
    )


def _parse_projection_check(data: dict[str, Any] | None, center: Point) -> ProjectionCheck:
    projection_data = dict(data or {})
    center_lat = projection_data.get("center_lat", center.lat)
    center_lon = projection_data.get("center_lon", center.lon)
    if center_lat is None or center_lon is None:
        raise SchemaError("intersection.projection_check requires center_lat and center_lon")
    expected_proj_contains = tuple(
        str(value) for value in projection_data.get("expected_proj_contains", ("+proj=utm", "+zone=51", "+datum=WGS84"))
    )
    return ProjectionCheck(
        center_lat=float(center_lat),
        center_lon=float(center_lon),
        expected_proj_contains=expected_proj_contains,
        max_center_error_m=float(projection_data.get("max_center_error_m", 25.0)),
    )


def _parse_osm_intersection(data: dict[str, Any] | None, scope: str) -> OsmIntersection:
    osm_data = dict(data or {})
    junction_id = osm_data.get("junction_id")
    traffic_signal_node_id = osm_data.get("traffic_signal_node_id", junction_id)
    if junction_id is None or traffic_signal_node_id is None:
        raise SchemaError(f"{scope} must define junction_id and traffic_signal_node_id")
    return OsmIntersection(
        traffic_signal_node_id=str(traffic_signal_node_id),
        junction_id=str(junction_id),
    )


def _parse_phase(data: dict[str, Any], scope: str) -> Phase:
    _require_keys(data, ("name", "duration"), scope)
    state = data.get("state")
    signal_groups = {str(key): str(value) for key, value in data.get("signal_groups", {}).items()}
    for value in signal_groups.values():
        if value not in ALLOWED_SIGNAL_STATES:
            raise SchemaError(f"Unsupported signal state '{value}' in {scope}")
    if state is not None:
        for char in str(state):
            if char not in ALLOWED_SIGNAL_STATES:
                raise SchemaError(f"Unsupported signal state '{char}' in {scope}.state")
    return Phase(
        name=str(data["name"]),
        duration=int(data["duration"]),
        signal_groups=signal_groups,
        state=str(state) if state is not None else None,
    )


def _parse_vehicle_type(data: dict[str, Any], scope: str) -> VehicleType:
    _require_keys(data, ("id",), scope)
    return VehicleType(
        id=str(data["id"]),
        accel=float(data.get("accel", 2.6)),
        decel=float(data.get("decel", 4.5)),
        sigma=float(data.get("sigma", 0.5)),
        length=float(data.get("length", 5.0)),
        maxSpeed=float(data.get("maxSpeed", 13.9)),
    )


def _parse_flow(data: dict[str, Any], defaults: dict[str, int], scope: str) -> Flow:
    _require_keys(
        data,
        ("id", "from", "from_lane", "to", "to_lane", "vehicle_type", "vehicles_per_hour"),
        scope,
    )
    return Flow(
        id=str(data["id"]),
        from_approach=str(data["from"]),
        from_lane=int(data["from_lane"]),
        to_approach=str(data["to"]),
        to_lane=int(data["to_lane"]),
        vehicle_type=str(data["vehicle_type"]),
        vehicles_per_hour=float(data["vehicles_per_hour"]),
        begin=int(data.get("begin", defaults["begin"])),
        end=int(data.get("end", defaults["end"])),
    )


def load_intersection_config(path: str | Path) -> IntersectionConfig:
    json_path = Path(path)
    raw = _load_json(json_path)
    _require_keys(raw, ("intersection", "approaches", "connections", "signal_plan", "traffic_demand"), str(json_path))

    intersection_data = raw["intersection"]
    _require_keys(intersection_data, ("id", "name", "center"), "intersection")
    intersection = Intersection(
        id=str(intersection_data["id"]),
        name=str(intersection_data["name"]),
        center=_parse_point(intersection_data["center"], "intersection.center"),
        osm=_parse_osm_intersection(intersection_data.get("osm"), "intersection.osm"),
        projection_check=_parse_projection_check(intersection_data.get("projection_check"), _parse_point(intersection_data["center"], "intersection.center")),
        default_speed_kph=float(intersection_data.get("default_speed_kph", 50.0)),
        default_lane_width_m=float(intersection_data.get("default_lane_width_m", 3.2)),
        tl_type=str(intersection_data.get("tl_type", "static")),
        program_id=str(intersection_data.get("program_id", "default")),
        offset=int(intersection_data.get("offset", 0)),
    )

    approaches = tuple(
        _parse_approach(approach_data, intersection, f"approaches[{index}]")
        for index, approach_data in enumerate(raw["approaches"])
    )
    connections = tuple(
        _parse_connection(connection_data, f"connections[{index}]")
        for index, connection_data in enumerate(raw["connections"])
    )

    signal_plan_data = raw["signal_plan"]
    _require_keys(signal_plan_data, ("phases",), "signal_plan")
    signal_plan = SignalPlan(
        cycle_length=int(signal_plan_data["cycle_length"]) if signal_plan_data.get("cycle_length") is not None else None,
        phases=tuple(
            _parse_phase(phase_data, f"signal_plan.phases[{index}]")
            for index, phase_data in enumerate(signal_plan_data["phases"])
        ),
    )

    traffic_demand_data = raw["traffic_demand"]
    defaults = {
        "begin": int(traffic_demand_data.get("begin", 0)),
        "end": int(traffic_demand_data.get("end", 3600)),
    }
    vehicle_types = tuple(
        _parse_vehicle_type(vehicle_data, f"traffic_demand.vehicle_types[{index}]")
        for index, vehicle_data in enumerate(traffic_demand_data.get("vehicle_types", []))
    ) or (VehicleType(id="car"),)
    flows = tuple(
        _parse_flow(flow_data, defaults, f"traffic_demand.flows[{index}]")
        for index, flow_data in enumerate(traffic_demand_data.get("flows", []))
    )

    config = IntersectionConfig(
        intersection=intersection,
        approaches=approaches,
        connections=connections,
        signal_plan=signal_plan,
        traffic_demand=TrafficDemand(
            begin=defaults["begin"],
            end=defaults["end"],
            vehicle_types=vehicle_types,
            flows=flows,
        ),
        metadata=dict(raw.get("metadata", {})),
    )
    validate_intersection_config(config)
    return config


def validate_intersection_config(config: IntersectionConfig) -> None:
    if not config.approaches:
        raise SchemaError("At least one approach is required")
    if not config.connections:
        raise SchemaError("At least one connection is required")
    if not config.signal_plan.phases:
        raise SchemaError("At least one signal phase is required")

    approach_map = config.approach_map
    if len(approach_map) != len(config.approaches):
        raise SchemaError("Approach ids must be unique")

    requires_osm_refs = config.metadata.get("network_model") != "collapsed_single_intersection"

    for approach in config.approaches:
        if approach.point.x == config.intersection.center.x and approach.point.y == config.intersection.center.y:
            raise SchemaError(f"Approach '{approach.id}' point cannot be the same as the intersection center")
        if requires_osm_refs and approach.osm_refs is None:
            raise SchemaError(f"Approach '{approach.id}' must define osm_refs")
        if approach.osm_refs is None:
            continue
        if approach.entry_lanes and not approach.osm_refs.incoming_edge_ids:
            raise SchemaError(f"Approach '{approach.id}' defines entry_lanes but no incoming_edge_ids")
        if approach.exit_lanes and not approach.osm_refs.outgoing_edge_ids:
            raise SchemaError(f"Approach '{approach.id}' defines exit_lanes but no outgoing_edge_ids")
        if approach.osm_refs.incoming_edge_ids and not approach.entry_lanes:
            raise SchemaError(f"Approach '{approach.id}' defines incoming_edge_ids but no entry_lanes")
        if approach.osm_refs.outgoing_edge_ids and not approach.exit_lanes:
            raise SchemaError(f"Approach '{approach.id}' defines outgoing_edge_ids but no exit_lanes")
        if len(approach.entry_lanes) > len(approach.osm_refs.incoming_edge_ids) and len(approach.osm_refs.incoming_edge_ids) == 1:
            # Single incoming edge ids are fine; lane count will be validated later against the patched edge.
            pass
        if len(approach.osm_refs.incoming_edge_ids) != len(set(approach.osm_refs.incoming_edge_ids)):
            raise SchemaError(f"Approach '{approach.id}' contains duplicate incoming_edge_ids")
        if len(approach.osm_refs.outgoing_edge_ids) != len(set(approach.osm_refs.outgoing_edge_ids)):
            raise SchemaError(f"Approach '{approach.id}' contains duplicate outgoing_edge_ids")

    for connection in config.connections:
        if not connection.enabled:
            continue
        if connection.from_approach not in approach_map:
            raise SchemaError(f"Connection references unknown source approach '{connection.from_approach}'")
        if connection.to_approach not in approach_map:
            raise SchemaError(f"Connection references unknown target approach '{connection.to_approach}'")
        from_approach = approach_map[connection.from_approach]
        to_approach = approach_map[connection.to_approach]
        if not 0 <= connection.from_lane < len(from_approach.entry_lanes):
            raise SchemaError(f"Connection from_lane out of range for approach '{connection.from_approach}'")
        if not 0 <= connection.to_lane < len(to_approach.exit_lanes):
            raise SchemaError(f"Connection to_lane out of range for approach '{connection.to_approach}'")
        source_lane = from_approach.entry_lanes[connection.from_lane]
        if connection.movement not in source_lane.movements:
            raise SchemaError(
                f"Connection movement '{connection.movement}' is not allowed by lane "
                f"'{source_lane.id}' on approach '{connection.from_approach}'"
            )
        if (
            connection.from_edge_id is not None
            and from_approach.osm_refs is not None
            and connection.from_edge_id not in from_approach.osm_refs.incoming_edge_ids
        ):
            raise SchemaError(
                f"Connection from_edge_id '{connection.from_edge_id}' is not declared on approach '{connection.from_approach}'"
            )
        if (
            connection.to_edge_id is not None
            and to_approach.osm_refs is not None
            and connection.to_edge_id not in to_approach.osm_refs.outgoing_edge_ids
        ):
            raise SchemaError(
                f"Connection to_edge_id '{connection.to_edge_id}' is not declared on approach '{connection.to_approach}'"
            )

    phase_total = 0
    for phase in config.signal_plan.phases:
        if phase.duration <= 0:
            raise SchemaError(f"Phase '{phase.name}' must have duration > 0")
        phase_total += phase.duration
        if phase.state is None:
            unknown_groups = set(phase.signal_groups) - config.signal_groups
            if unknown_groups:
                raise SchemaError(
                    f"Phase '{phase.name}' references unknown signal groups: {', '.join(sorted(unknown_groups))}"
                )
    if config.signal_plan.cycle_length is not None and phase_total != config.signal_plan.cycle_length:
        raise SchemaError(
            f"signal_plan.cycle_length={config.signal_plan.cycle_length} does not match phase total={phase_total}"
        )
    if not config.enabled_connections:
        raise SchemaError("At least one enabled connection is required")

    vehicle_type_ids = {vehicle_type.id for vehicle_type in config.traffic_demand.vehicle_types}
    if len(vehicle_type_ids) != len(config.traffic_demand.vehicle_types):
        raise SchemaError("Vehicle type ids must be unique")

    for flow in config.traffic_demand.flows:
        if flow.vehicle_type not in vehicle_type_ids:
            raise SchemaError(f"Flow '{flow.id}' references unknown vehicle type '{flow.vehicle_type}'")
        if (flow.from_approach, flow.from_lane, flow.to_approach, flow.to_lane) not in config.connection_keys:
            raise SchemaError(
                f"Flow '{flow.id}' does not match any defined connection "
                f"({flow.from_approach}:{flow.from_lane} -> {flow.to_approach}:{flow.to_lane})"
            )
        if flow.begin >= flow.end:
            raise SchemaError(f"Flow '{flow.id}' must satisfy begin < end")
        if flow.vehicles_per_hour <= 0:
            raise SchemaError(f"Flow '{flow.id}' must define vehicles_per_hour > 0")
