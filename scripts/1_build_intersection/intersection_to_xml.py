from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import xml.etree.ElementTree as ET

from intersection_schema import Connection, Flow, IntersectionConfig


@dataclass(frozen=True)
class GeneratedArtifacts:
    node_file: Path
    edge_file: Path
    connection_file: Path
    tl_logic_file: Path
    route_file: Path
    sumocfg_file: Path
    net_file: Path


def _write_xml(root: ET.Element, path: Path) -> None:
    tree = ET.ElementTree(root)
    ET.indent(tree, space="    ")
    tree.write(path, encoding="utf-8", xml_declaration=True)


def _incoming_edge_id(approach_id: str) -> str:
    return f"{approach_id}_in"


def _outgoing_edge_id(approach_id: str) -> str:
    return f"{approach_id}_out"


def route_incoming_edge_id(config: IntersectionConfig, approach_id: str) -> str:
    approach = config.approach_map[approach_id]
    if approach.osm_refs is not None and approach.osm_refs.incoming_edge_ids:
        return approach.osm_refs.primary_incoming_edge_id
    return _incoming_edge_id(approach_id)


def route_outgoing_edge_id(config: IntersectionConfig, approach_id: str) -> str:
    approach = config.approach_map[approach_id]
    if approach.osm_refs is not None and approach.osm_refs.outgoing_edge_ids:
        return approach.osm_refs.primary_outgoing_edge_id
    return _outgoing_edge_id(approach_id)


def _outer_node_id(approach_id: str) -> str:
    return f"{approach_id}_node"


def write_node_file(config: IntersectionConfig, output_dir: Path) -> Path:
    path = output_dir / f"{config.intersection.id}.nod.xml"
    root = ET.Element("nodes")
    ET.SubElement(
        root,
        "node",
        id=config.intersection.id,
        x=str(config.intersection.center.x),
        y=str(config.intersection.center.y),
        type="traffic_light",
    )
    for approach in config.approaches:
        ET.SubElement(
            root,
            "node",
            id=_outer_node_id(approach.id),
            x=str(approach.point.x),
            y=str(approach.point.y),
            type="priority",
        )
    _write_xml(root, path)
    return path


def write_edge_file(config: IntersectionConfig, output_dir: Path) -> Path:
    path = output_dir / f"{config.intersection.id}.edg.xml"
    root = ET.Element("edges")
    for approach in config.approaches:
        ET.SubElement(
            root,
            "edge",
            id=_incoming_edge_id(approach.id),
            **{
                "from": _outer_node_id(approach.id),
                "to": config.intersection.id,
                "numLanes": str(len(approach.entry_lanes)),
                "speed": str(round(approach.speed_kph / 3.6, 3)),
                "priority": "1",
                "spreadType": "roadCenter",
                "name": f"{approach.road_name} inbound",
            },
        )
        ET.SubElement(
            root,
            "edge",
            id=_outgoing_edge_id(approach.id),
            **{
                "from": config.intersection.id,
                "to": _outer_node_id(approach.id),
                "numLanes": str(len(approach.exit_lanes)),
                "speed": str(round(approach.speed_kph / 3.6, 3)),
                "priority": "1",
                "spreadType": "roadCenter",
                "name": f"{approach.road_name} outbound",
            },
        )
    _write_xml(root, path)
    return path


def write_connection_file(config: IntersectionConfig, output_dir: Path) -> Path:
    path = output_dir / f"{config.intersection.id}.con.xml"
    root = ET.Element("connections")
    for link_index, connection in enumerate(config.enabled_connections):
        ET.SubElement(
            root,
            "connection",
            **connection_attributes(config, connection, link_index),
        )
    _write_xml(root, path)
    return path


def connection_attributes(config: IntersectionConfig, connection: Connection, link_index: int) -> dict[str, str]:
    return {
        "from": _incoming_edge_id(connection.from_approach),
        "to": _outgoing_edge_id(connection.to_approach),
        "fromLane": str(connection.from_lane),
        "toLane": str(connection.to_lane),
        "tl": config.intersection.id,
        "linkIndex": str(link_index),
    }


def write_tl_logic_file(config: IntersectionConfig, output_dir: Path) -> Path:
    path = output_dir / f"{config.intersection.id}.tll.xml"
    root = ET.Element("tlLogics")
    tl_logic = ET.SubElement(
        root,
        "tlLogic",
        id=config.intersection.id,
        type=config.intersection.tl_type,
        programID=config.intersection.program_id,
        offset=str(config.intersection.offset),
    )
    for phase in config.signal_plan.phases:
        ET.SubElement(
            tl_logic,
            "phase",
            duration=str(phase.duration),
            state=phase_state_for_config(config, phase.name),
            name=phase.name,
        )
    _write_xml(root, path)
    return path


def phase_state_for_config(config: IntersectionConfig, phase_name: str) -> str:
    phase = next(phase for phase in config.signal_plan.phases if phase.name == phase_name)
    if phase.state is not None:
        if len(phase.state) != len(config.enabled_connections):
            raise ValueError(
                f"Phase '{phase.name}' state length {len(phase.state)} does not match "
                f"connection count {len(config.enabled_connections)}"
            )
        return phase.state

    state_chars: list[str] = []
    for connection in config.enabled_connections:
        state_chars.append(phase.signal_groups.get(connection.signal_group, "r"))
    return "".join(state_chars)


def write_route_file(config: IntersectionConfig, output_dir: Path) -> Path:
    path = output_dir / f"{config.intersection.id}.rou.xml"
    root = ET.Element("routes")
    for vehicle_type in config.traffic_demand.vehicle_types:
        ET.SubElement(
            root,
            "vType",
            id=vehicle_type.id,
            accel=str(vehicle_type.accel),
            decel=str(vehicle_type.decel),
            sigma=str(vehicle_type.sigma),
            length=str(vehicle_type.length),
            maxSpeed=str(vehicle_type.maxSpeed),
        )

    route_ids: dict[tuple[str, str], str] = {}
    for flow in config.traffic_demand.flows:
        route_key = (route_incoming_edge_id(config, flow.from_approach), route_outgoing_edge_id(config, flow.to_approach))
        if route_key not in route_ids:
            route_id = f"route_{flow.from_approach}_to_{flow.to_approach}"
            route_ids[route_key] = route_id
            ET.SubElement(root, "route", id=route_id, edges=" ".join(route_key))
        ET.SubElement(root, "flow", **flow_attributes(flow, route_ids[route_key]))
    _write_xml(root, path)
    return path


def flow_attributes(flow: Flow, route_id: str) -> dict[str, str]:
    return {
        "id": flow.id,
        "type": flow.vehicle_type,
        "route": route_id,
        "vehsPerHour": str(flow.vehicles_per_hour),
        "begin": str(flow.begin),
        "end": str(flow.end),
        "departLane": str(flow.from_lane),
        "arrivalLane": str(flow.to_lane),
        "departPos": "base",
        "departSpeed": "max",
    }


def write_sumocfg_file(config: IntersectionConfig, output_dir: Path) -> Path:
    path = output_dir / f"{config.intersection.id}.sumocfg"
    root = ET.Element(
        "configuration",
        attrib={
            "xmlns:xsi": "http://www.w3.org/2001/XMLSchema-instance",
            "xsi:noNamespaceSchemaLocation": "http://sumo.dlr.de/xsd/sumoConfiguration.xsd",
        },
    )
    input_block = ET.SubElement(root, "input")
    ET.SubElement(input_block, "net-file", value=f"{config.intersection.id}.net.xml")
    ET.SubElement(input_block, "route-files", value=f"{config.intersection.id}.rou.xml")

    time_block = ET.SubElement(root, "time")
    ET.SubElement(time_block, "begin", value=str(config.traffic_demand.begin))
    ET.SubElement(time_block, "end", value=str(config.traffic_demand.end))

    report_block = ET.SubElement(root, "report")
    ET.SubElement(report_block, "verbose", value="true")
    ET.SubElement(report_block, "no-step-log", value="true")

    _write_xml(root, path)
    return path


def planned_artifacts(config: IntersectionConfig, output_dir: Path) -> GeneratedArtifacts:
    return GeneratedArtifacts(
        node_file=output_dir / f"{config.intersection.id}.nod.xml",
        edge_file=output_dir / f"{config.intersection.id}.edg.xml",
        connection_file=output_dir / f"{config.intersection.id}.con.xml",
        tl_logic_file=output_dir / f"{config.intersection.id}.tll.xml",
        route_file=output_dir / f"{config.intersection.id}.rou.xml",
        sumocfg_file=output_dir / f"{config.intersection.id}.sumocfg",
        net_file=output_dir / f"{config.intersection.id}.net.xml",
    )


def write_plain_artifacts(config: IntersectionConfig, output_dir: Path) -> GeneratedArtifacts:
    output_dir.mkdir(parents=True, exist_ok=True)
    artifacts = planned_artifacts(config, output_dir)
    write_node_file(config, output_dir)
    write_edge_file(config, output_dir)
    write_connection_file(config, output_dir)
    write_tl_logic_file(config, output_dir)
    write_route_file(config, output_dir)
    write_sumocfg_file(config, output_dir)
    return artifacts
