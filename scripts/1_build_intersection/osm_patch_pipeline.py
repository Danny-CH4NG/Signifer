from __future__ import annotations

from dataclasses import dataclass, replace
from math import asin, cos, radians, sin, sqrt, tan
from pathlib import Path
from shutil import copyfile
import subprocess
import sys
import xml.etree.ElementTree as ET

from intersection_schema import Connection, IntersectionConfig, ProjectionCheck
from intersection_to_xml import GeneratedArtifacts, phase_state_for_config, planned_artifacts, write_plain_artifacts


@dataclass(frozen=True)
class OSMBuildArtifacts:
    plain_prefix: Path
    node_file: Path
    type_file: Path
    edge_file: Path
    connection_file: Path
    tl_logic_file: Path
    base_net_file: Path
    final_net_file: Path


@dataclass(frozen=True)
class VerificationSummary:
    origin_lon_lat: tuple[float, float] | None
    junction_lon_lat: tuple[float, float] | None
    center_error_m: float | None
    notes: tuple[str, ...]


@dataclass(frozen=True)
class BaseNetworkAnchor:
    location_attributes: dict[str, str]
    junction_x: float
    junction_y: float


def _write_xml(root: ET.Element, path: Path) -> None:
    tree = ET.ElementTree(root)
    ET.indent(tree, space="    ")
    tree.write(path, encoding="utf-8", xml_declaration=True)


def _connection_from_edge_id(config: IntersectionConfig, connection: Connection) -> str:
    if connection.from_edge_id is not None:
        return connection.from_edge_id
    return config.approach_map[connection.from_approach].osm_refs.primary_incoming_edge_id


def _connection_to_edge_id(config: IntersectionConfig, connection: Connection) -> str:
    if connection.to_edge_id is not None:
        return connection.to_edge_id
    return config.approach_map[connection.to_approach].osm_refs.primary_outgoing_edge_id


def _haversine_meters(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    radius_m = 6371000.0
    d_lat = radians(lat2 - lat1)
    d_lon = radians(lon2 - lon1)
    a = sin(d_lat / 2) ** 2 + cos(radians(lat1)) * cos(radians(lat2)) * sin(d_lon / 2) ** 2
    return 2 * radius_m * asin(sqrt(a))


def planned_osm_artifacts(config: IntersectionConfig, output_dir: Path) -> OSMBuildArtifacts:
    base_prefix = output_dir / "plain_osm_patch" / "source"
    return OSMBuildArtifacts(
        plain_prefix=base_prefix,
        node_file=base_prefix.with_suffix(".nod.xml"),
        type_file=base_prefix.with_suffix(".typ.xml"),
        edge_file=output_dir / f"{config.intersection.id}.edg.xml",
        connection_file=output_dir / f"{config.intersection.id}.con.xml",
        tl_logic_file=output_dir / f"{config.intersection.id}.tll.xml",
        base_net_file=output_dir / f"{config.intersection.id}.base_from_osm.net.xml",
        final_net_file=output_dir / f"{config.intersection.id}.net.xml",
    )


def export_osm_base_network(
    config: IntersectionConfig,
    osm_file: Path,
    output_dir: Path,
    netconvert_binary: str,
) -> OSMBuildArtifacts:
    artifacts = planned_osm_artifacts(config, output_dir)
    artifacts.node_file.parent.mkdir(parents=True, exist_ok=True)
    command = [
        netconvert_binary,
        "--osm-files",
        str(osm_file),
        "--output-file",
        str(artifacts.base_net_file),
        "--plain-output-prefix",
        str(artifacts.plain_prefix),
        "--proj.utm",
        "true",
        "--no-turnarounds",
        "true",
    ]
    subprocess.run(command, check=True)
    return artifacts


def read_base_network_anchor(base_net_file: Path, source_junction_id: str) -> BaseNetworkAnchor:
    tree = ET.parse(base_net_file)
    root = tree.getroot()
    location = root.find("location")
    if location is None:
        raise ValueError(f"{base_net_file} does not contain a <location> element")
    junction = next(
        (junction for junction in root.findall("junction") if junction.get("id") == source_junction_id),
        None,
    )
    if junction is None:
        raise ValueError(f"Base OSM net does not contain junction '{source_junction_id}'")
    return BaseNetworkAnchor(
        location_attributes=dict(location.attrib),
        junction_x=float(junction.get("x", "0")),
        junction_y=float(junction.get("y", "0")),
    )


def anchor_config_to_junction(config: IntersectionConfig, anchor: BaseNetworkAnchor) -> IntersectionConfig:
    center_dx = anchor.junction_x - config.intersection.center.x
    center_dy = anchor.junction_y - config.intersection.center.y
    anchored_intersection = replace(
        config.intersection,
        center=replace(config.intersection.center, x=anchor.junction_x, y=anchor.junction_y),
    )
    anchored_approaches = tuple(
        replace(
            approach,
            point=replace(
                approach.point,
                x=approach.point.x + center_dx,
                y=approach.point.y + center_dy,
            ),
        )
        for approach in config.approaches
    )
    return replace(config, intersection=anchored_intersection, approaches=anchored_approaches)


def rebuild_plain_network(artifacts: GeneratedArtifacts, netconvert_binary: str) -> None:
    command = [
        netconvert_binary,
        "--node-files",
        str(artifacts.node_file),
        "--edge-files",
        str(artifacts.edge_file),
        "--connection-files",
        str(artifacts.connection_file),
        "--tllogic-files",
        str(artifacts.tl_logic_file),
        "--output-file",
        str(artifacts.net_file),
        "--no-turnarounds",
        "true",
    ]
    subprocess.run(command, check=True)


def apply_location_from_base(base_net_file: Path, final_net_file: Path, source_junction_id: str, target_junction_id: str) -> None:
    base_tree = ET.parse(base_net_file)
    base_root = base_tree.getroot()
    base_location = base_root.find("location")
    if base_location is None:
        raise ValueError(f"{base_net_file} does not contain a <location> element")
    base_junction = next(
        (junction for junction in base_root.findall("junction") if junction.get("id") == source_junction_id),
        None,
    )
    if base_junction is None:
        raise ValueError(f"{base_net_file} does not contain junction '{source_junction_id}'")
    base_net_offset_x, base_net_offset_y = (
        float(value) for value in base_location.get("netOffset", "0,0").split(",")
    )
    base_junction_x = float(base_junction.get("x", "0"))
    base_junction_y = float(base_junction.get("y", "0"))

    final_tree = ET.parse(final_net_file)
    final_root = final_tree.getroot()
    final_location = final_root.find("location")
    if final_location is None:
        raise ValueError(f"{final_net_file} does not contain a <location> element")
    target_junction = next(
        (junction for junction in final_root.findall("junction") if junction.get("id") == target_junction_id),
        None,
    )
    if target_junction is None:
        raise ValueError(f"{final_net_file} does not contain junction '{target_junction_id}'")
    target_junction_x = float(target_junction.get("x", "0"))
    target_junction_y = float(target_junction.get("y", "0"))

    adjusted_net_offset_x = base_net_offset_x + target_junction_x - base_junction_x
    adjusted_net_offset_y = base_net_offset_y + target_junction_y - base_junction_y
    conv_boundary = final_location.get("convBoundary")
    final_location.attrib.clear()
    final_location.attrib.update(base_location.attrib)
    final_location.set("netOffset", f"{adjusted_net_offset_x:.2f},{adjusted_net_offset_y:.2f}")
    if conv_boundary is not None:
        final_location.set("convBoundary", conv_boundary)
    _write_xml(final_root, final_net_file)


def verify_collapsed_network(config: IntersectionConfig, net_file: Path) -> VerificationSummary:
    tree = ET.parse(net_file)
    root = tree.getroot()
    edge_map = {edge.get("id"): edge for edge in root.findall("edge")}
    for approach in config.approaches:
        incoming_edge = edge_map.get(f"{approach.id}_in")
        outgoing_edge = edge_map.get(f"{approach.id}_out")
        if incoming_edge is None or outgoing_edge is None:
            raise ValueError(f"Collapsed net is missing synthetic edges for approach '{approach.id}'")
        if len(incoming_edge.findall("lane")) != len(approach.entry_lanes):
            raise ValueError(f"Approach '{approach.id}' incoming lane count mismatch")
        if len(outgoing_edge.findall("lane")) != len(approach.exit_lanes):
            raise ValueError(f"Approach '{approach.id}' outgoing lane count mismatch")

    net_connections = [
        connection
        for connection in root.findall("connection")
        if connection.get("tl") == config.intersection.id
    ]
    if len(net_connections) != len(config.enabled_connections):
        raise ValueError(
            f"Collapsed net connection count mismatch: expected {len(config.enabled_connections)}, got {len(net_connections)}"
        )

    tl_logic = next((tl for tl in root.findall("tlLogic") if tl.get("id") == config.intersection.id), None)
    if tl_logic is None:
        raise ValueError(f"Collapsed net is missing tlLogic '{config.intersection.id}'")
    net_phases = tl_logic.findall("phase")
    if len(net_phases) != len(config.signal_plan.phases):
        raise ValueError("Collapsed net phase count mismatch")
    for phase_element, phase in zip(net_phases, config.signal_plan.phases, strict=True):
        if phase_element.get("duration") != str(phase.duration):
            raise ValueError(f"Phase '{phase.name}' duration mismatch")
        if phase_element.get("state") != phase_state_for_config(config, phase.name):
            raise ValueError(f"Phase '{phase.name}' state mismatch")

    origin_lon_lat, junction_lon_lat, center_error_m = _verify_projection_for_junction(
        config.intersection.id,
        config.intersection.projection_check,
        net_file,
        root,
    )
    notes = (
        "Collapsed to a single synthetic four-leg junction",
        f"Projection ok: {root.find('location').get('projParameter', '')}",
        f"Verified {len(config.enabled_connections)} signalized connections on tlLogic {config.intersection.id}",
    )
    return VerificationSummary(
        origin_lon_lat=origin_lon_lat,
        junction_lon_lat=junction_lon_lat,
        center_error_m=center_error_m,
        notes=notes,
    )


def patch_plain_files(config: IntersectionConfig, artifacts: OSMBuildArtifacts) -> None:
    _patch_edge_file(config, artifacts.plain_prefix.with_suffix(".edg.xml"), artifacts.edge_file)
    copyfile(artifacts.plain_prefix.with_suffix(".con.xml"), artifacts.connection_file)
    copyfile(artifacts.plain_prefix.with_suffix(".tll.xml"), artifacts.tl_logic_file)


def rebuild_patched_network(artifacts: OSMBuildArtifacts, netconvert_binary: str) -> None:
    command = [
        netconvert_binary,
        "--node-files",
        str(artifacts.node_file),
        "--edge-files",
        str(artifacts.edge_file),
        "--type-files",
        str(artifacts.type_file),
        "--connection-files",
        str(artifacts.connection_file),
        "--tllogic-files",
        str(artifacts.tl_logic_file),
        "--output-file",
        str(artifacts.final_net_file),
        "--no-turnarounds",
        "true",
    ]
    subprocess.run(command, check=True)


def _patch_edge_file(config: IntersectionConfig, source_edge_file: Path, destination_edge_file: Path) -> None:
    tree = ET.parse(source_edge_file)
    root = tree.getroot()
    edge_map = {edge.get("id"): edge for edge in root.findall("edge")}
    for approach in config.approaches:
        target_incoming_lanes = str(len(approach.entry_lanes))
        target_outgoing_lanes = str(len(approach.exit_lanes))
        speed_mps = str(round(approach.speed_kph / 3.6, 3))
        for edge_id in approach.osm_refs.incoming_edge_ids:
            edge = edge_map.get(edge_id)
            if edge is None:
                raise ValueError(f"Incoming edge '{edge_id}' not found in {source_edge_file}")
            edge.set("numLanes", target_incoming_lanes)
            edge.set("speed", speed_mps)
        for edge_id in approach.osm_refs.outgoing_edge_ids:
            edge = edge_map.get(edge_id)
            if edge is None:
                raise ValueError(f"Outgoing edge '{edge_id}' not found in {source_edge_file}")
            edge.set("numLanes", target_outgoing_lanes)
            edge.set("speed", speed_mps)
    _write_xml(root, destination_edge_file)


def patch_final_net_file(config: IntersectionConfig, artifacts: OSMBuildArtifacts) -> None:
    tree = ET.parse(artifacts.final_net_file)
    root = tree.getroot()
    target_tl = config.intersection.osm.junction_id

    controlled_connections = [
        connection
        for connection in root.findall("connection")
        if connection.get("tl") == target_tl
    ]
    actual_by_key = {
        (
            connection.get("from"),
            connection.get("fromLane"),
            connection.get("to"),
            connection.get("toLane"),
        ): connection
        for connection in controlled_connections
    }
    selected_connections: list[tuple[Connection, ET.Element]] = []
    for connection in config.enabled_connections:
        key = (
            _connection_from_edge_id(config, connection),
            str(connection.from_lane),
            _connection_to_edge_id(config, connection),
            str(connection.to_lane),
        )
        actual = actual_by_key.get(key)
        if actual is None:
            raise ValueError(
                f"Final net is missing expected connection "
                f"{key[0]}:{key[1]} -> {key[2]}:{key[3]}"
            )
        selected_connections.append((connection, actual))

    selected_elements = [element for _, element in selected_connections]
    removed_elements = [element for element in controlled_connections if element not in selected_elements]
    removed_internal_edge_ids = {
        element.get("via", "").rsplit("_", 1)[0]
        for element in removed_elements
        if element.get("via")
    }
    selected_internal_edge_ids = {
        element.get("via", "").rsplit("_", 1)[0]
        for element in selected_elements
        if element.get("via")
    }
    overlap = removed_internal_edge_ids & selected_internal_edge_ids
    if overlap:
        raise ValueError(
            "Partial internal-edge selection is not supported for this junction: "
            + ", ".join(sorted(overlap))
        )

    for element in removed_elements:
        root.remove(element)
    for connection in list(root.findall("connection")):
        if connection.get("from") in removed_internal_edge_ids:
            root.remove(connection)
    for edge in list(root.findall("edge")):
        if edge.get("id") in removed_internal_edge_ids:
            root.remove(edge)

    _rewrite_target_junction_requests(root, config, selected_connections)
    _rewrite_target_connections(config, selected_connections)
    _rewrite_target_tl_logic(root, config)
    _write_xml(root, artifacts.final_net_file)
    _write_selected_connection_snapshot(config, artifacts.connection_file)
    _write_selected_tll_snapshot(config, artifacts.tl_logic_file)


def _rewrite_target_connections(
    config: IntersectionConfig,
    selected_connections: list[tuple[Connection, ET.Element]],
) -> None:
    for new_index, (_, element) in enumerate(selected_connections):
        element.set("tl", config.intersection.osm.junction_id)
        element.set("linkIndex", str(new_index))


def _rewrite_target_junction_requests(
    root: ET.Element,
    config: IntersectionConfig,
    selected_connections: list[tuple[Connection, ET.Element]],
) -> None:
    junction = next(
        (junction for junction in root.findall("junction") if junction.get("id") == config.intersection.osm.junction_id),
        None,
    )
    if junction is None:
        raise ValueError(f"Missing junction '{config.intersection.osm.junction_id}' in final net")

    old_selected_indices = [int(element.get("linkIndex", "0")) for _, element in selected_connections]
    request_by_old_index = {
        int(request.get("index", "0")): request
        for request in junction.findall("request")
    }
    for request in list(junction.findall("request")):
        junction.remove(request)

    selected_via_lanes: list[str] = []
    for new_index, (_, element) in enumerate(selected_connections):
        old_index = old_selected_indices[new_index]
        request = request_by_old_index.get(old_index)
        if request is None:
            raise ValueError(f"Missing request index {old_index} for junction {config.intersection.osm.junction_id}")
        response = request.get("response", "")
        foes = request.get("foes", "")
        ET.SubElement(
            junction,
            "request",
            {
                "index": str(new_index),
                "response": "".join(response[old_j] for old_j in old_selected_indices),
                "foes": "".join(foes[old_j] for old_j in old_selected_indices),
                "cont": request.get("cont", "0"),
            },
        )
        via_lane = element.get("via")
        if via_lane:
            selected_via_lanes.append(via_lane)
    junction.set("intLanes", " ".join(selected_via_lanes))


def _rewrite_target_tl_logic(root: ET.Element, config: IntersectionConfig) -> None:
    target = next(
        (tl_logic for tl_logic in root.findall("tlLogic") if tl_logic.get("id") == config.intersection.osm.junction_id),
        None,
    )
    if target is None:
        raise ValueError(f"Missing tlLogic '{config.intersection.osm.junction_id}' in final net")
    for child in list(target):
        target.remove(child)
    target.set("type", config.intersection.tl_type)
    target.set("programID", config.intersection.program_id)
    target.set("offset", str(config.intersection.offset))
    for phase in config.signal_plan.phases:
        ET.SubElement(
            target,
            "phase",
            {
                "duration": str(phase.duration),
                "state": phase_state_for_config(config, phase.name),
                "name": phase.name,
            },
        )


def _write_selected_connection_snapshot(config: IntersectionConfig, destination_connection_file: Path) -> None:
    root = ET.Element(
        "connections",
        attrib={
            "xmlns:xsi": "http://www.w3.org/2001/XMLSchema-instance",
            "version": "1.9",
            "xsi:noNamespaceSchemaLocation": "http://sumo.dlr.de/xsd/connections_file.xsd",
        },
    )
    for connection in config.enabled_connections:
        ET.SubElement(
            root,
            "connection",
            {
                "from": _connection_from_edge_id(config, connection),
                "to": _connection_to_edge_id(config, connection),
                "fromLane": str(connection.from_lane),
                "toLane": str(connection.to_lane),
            },
        )
    _write_xml(root, destination_connection_file)


def _write_selected_tll_snapshot(config: IntersectionConfig, destination_tl_logic_file: Path) -> None:
    root = ET.Element(
        "tlLogics",
        attrib={
            "xmlns:xsi": "http://www.w3.org/2001/XMLSchema-instance",
            "version": "1.9",
            "xsi:noNamespaceSchemaLocation": "http://sumo.dlr.de/xsd/tllogic_file.xsd",
        },
    )
    tl_logic = ET.SubElement(
        root,
        "tlLogic",
        {
            "id": config.intersection.osm.junction_id,
            "type": config.intersection.tl_type,
            "programID": config.intersection.program_id,
            "offset": str(config.intersection.offset),
        },
    )
    for phase in config.signal_plan.phases:
        ET.SubElement(
            tl_logic,
            "phase",
            {
                "duration": str(phase.duration),
                "state": phase_state_for_config(config, phase.name),
                "name": phase.name,
            },
        )
    _write_xml(root, destination_tl_logic_file)


def verify_final_network(config: IntersectionConfig, net_file: Path) -> VerificationSummary:
    tree = ET.parse(net_file)
    root = tree.getroot()
    location = root.find("location")
    if location is None:
        raise ValueError(f"{net_file} does not contain a <location> element")
    proj_parameter = location.get("projParameter", "")
    for fragment in config.intersection.projection_check.expected_proj_contains:
        if fragment not in proj_parameter:
            raise ValueError(f"Expected projParameter to contain '{fragment}', got '{proj_parameter}'")

    edge_map = {edge.get("id"): edge for edge in root.findall("edge")}
    for approach in config.approaches:
        if approach.osm_refs.incoming_edge_ids:
            primary_in_edge = approach.osm_refs.primary_incoming_edge_id
            incoming_edge = edge_map.get(primary_in_edge)
            if incoming_edge is None:
                raise ValueError(f"Missing incoming edge '{primary_in_edge}' for approach '{approach.id}' in {net_file}")
            if len(incoming_edge.findall("lane")) != len(approach.entry_lanes):
                raise ValueError(
                    f"Incoming edge '{primary_in_edge}' lane count mismatch: "
                    f"expected {len(approach.entry_lanes)}"
                )
        if approach.osm_refs.outgoing_edge_ids:
            primary_out_edge = approach.osm_refs.primary_outgoing_edge_id
            outgoing_edge = edge_map.get(primary_out_edge)
            if outgoing_edge is None:
                raise ValueError(f"Missing outgoing edge '{primary_out_edge}' for approach '{approach.id}' in {net_file}")
            if len(outgoing_edge.findall("lane")) != len(approach.exit_lanes):
                raise ValueError(
                    f"Outgoing edge '{primary_out_edge}' lane count mismatch: "
                    f"expected {len(approach.exit_lanes)}"
                )

    net_connections = [
        connection
        for connection in root.findall("connection")
        if connection.get("tl") == config.intersection.osm.junction_id
    ]
    if len(net_connections) != len(config.enabled_connections):
        raise ValueError(
            f"tl='{config.intersection.osm.junction_id}' connection count mismatch: "
            f"expected {len(config.enabled_connections)}, got {len(net_connections)}"
        )

    expected_connection_keys = {
        (
            _connection_from_edge_id(config, connection),
            str(connection.from_lane),
            _connection_to_edge_id(config, connection),
            str(connection.to_lane),
            str(index),
        )
        for index, connection in enumerate(config.enabled_connections)
    }
    actual_connection_keys = {
        (
            connection.get("from"),
            connection.get("fromLane"),
            connection.get("to"),
            connection.get("toLane"),
            connection.get("linkIndex"),
        )
        for connection in net_connections
    }
    if expected_connection_keys != actual_connection_keys:
        raise ValueError("Final net.xml connections do not match enabled JSON connections")

    tl_logic = next(
        (tl for tl in root.findall("tlLogic") if tl.get("id") == config.intersection.osm.junction_id),
        None,
    )
    if tl_logic is None:
        raise ValueError(f"Missing tlLogic '{config.intersection.osm.junction_id}' in {net_file}")
    net_phases = tl_logic.findall("phase")
    if len(net_phases) != len(config.signal_plan.phases):
        raise ValueError(
            f"tlLogic phase count mismatch: expected {len(config.signal_plan.phases)}, got {len(net_phases)}"
        )
    for phase_element, phase in zip(net_phases, config.signal_plan.phases, strict=True):
        if phase_element.get("duration") != str(phase.duration):
            raise ValueError(f"Phase '{phase.name}' duration mismatch")
        expected_state = phase_state_for_config(config, phase.name)
        if phase_element.get("state") != expected_state:
            raise ValueError(f"Phase '{phase.name}' state mismatch")

    origin_lon_lat, junction_lon_lat, center_error_m = _verify_projection_for_junction(
        config.intersection.osm.junction_id,
        config.intersection.projection_check,
        net_file,
        root,
    )
    notes = (
        f"Projection ok: {proj_parameter}",
        f"Verified {len(config.enabled_connections)} signalized connections on tlLogic {config.intersection.osm.junction_id}",
    )
    return VerificationSummary(
        origin_lon_lat=origin_lon_lat,
        junction_lon_lat=junction_lon_lat,
        center_error_m=center_error_m,
        notes=notes,
    )


def _verify_projection_for_junction(
    junction_id: str,
    projection_check: ProjectionCheck,
    net_file: Path,
    root: ET.Element,
) -> tuple[tuple[float, float] | None, tuple[float, float] | None, float | None]:
    location = root.find("location")
    if location is None:
        raise ValueError(f"{net_file} does not contain a <location> element")
    net_offset_raw = location.get("netOffset")
    proj_parameter = location.get("projParameter", "")
    if net_offset_raw is None:
        raise ValueError(f"{net_file} does not define netOffset")
    net_offset_x, net_offset_y = (float(value) for value in net_offset_raw.split(","))

    junction = next(
        (junction for junction in root.findall("junction") if junction.get("id") == junction_id),
        None,
    )
    if junction is None:
        raise ValueError(f"Missing junction '{junction_id}' in {net_file}")
    junction_x = float(junction.get("x", "0"))
    junction_y = float(junction.get("y", "0"))
    origin_lon_lat = _local_xy_to_lon_lat(0.0, 0.0, net_offset_x, net_offset_y, proj_parameter)
    junction_lon_lat = _local_xy_to_lon_lat(junction_x, junction_y, net_offset_x, net_offset_y, proj_parameter)
    center_error_m = _haversine_meters(
        projection_check.center_lat,
        projection_check.center_lon,
        junction_lon_lat[1],
        junction_lon_lat[0],
    )
    if center_error_m > projection_check.max_center_error_m:
        raise ValueError(
            f"Projected junction center is {center_error_m:.2f}m away from "
            f"expected center ({projection_check.center_lat}, "
            f"{projection_check.center_lon})"
        )
    return origin_lon_lat, junction_lon_lat, center_error_m


def _local_xy_to_lon_lat(
    local_x: float,
    local_y: float,
    net_offset_x: float,
    net_offset_y: float,
    proj_parameter: str,
) -> tuple[float, float]:
    if "+proj=utm" not in proj_parameter:
        raise ValueError(f"Unsupported projParameter for inverse conversion: {proj_parameter}")
    zone_fragment = next(
        (fragment for fragment in proj_parameter.split() if fragment.startswith("+zone=")),
        None,
    )
    if zone_fragment is None:
        raise ValueError(f"Missing +zone in projParameter: {proj_parameter}")
    zone = int(zone_fragment.split("=", 1)[1])
    northern_hemisphere = "+south" not in proj_parameter
    easting = local_x - net_offset_x
    northing = local_y - net_offset_y
    return _utm_to_lon_lat(easting, northing, zone, northern_hemisphere)


def _utm_to_lon_lat(
    easting: float,
    northing: float,
    zone: int,
    northern_hemisphere: bool,
) -> tuple[float, float]:
    a = 6378137.0
    ecc_squared = 0.00669438
    k0 = 0.9996

    x = easting - 500000.0
    y = northing
    if not northern_hemisphere:
        y -= 10000000.0

    ecc_prime_squared = ecc_squared / (1.0 - ecc_squared)
    m = y / k0
    mu = m / (
        a
        * (
            1.0
            - ecc_squared / 4.0
            - 3.0 * ecc_squared**2 / 64.0
            - 5.0 * ecc_squared**3 / 256.0
        )
    )
    e1 = (1.0 - sqrt(1.0 - ecc_squared)) / (1.0 + sqrt(1.0 - ecc_squared))

    phi1_rad = (
        mu
        + (3.0 * e1 / 2.0 - 27.0 * e1**3 / 32.0) * sin(2.0 * mu)
        + (21.0 * e1**2 / 16.0 - 55.0 * e1**4 / 32.0) * sin(4.0 * mu)
        + (151.0 * e1**3 / 96.0) * sin(6.0 * mu)
        + (1097.0 * e1**4 / 512.0) * sin(8.0 * mu)
    )

    n1 = a / sqrt(1.0 - ecc_squared * sin(phi1_rad) ** 2)
    t1 = tan(phi1_rad) ** 2
    c1 = ecc_prime_squared * cos(phi1_rad) ** 2
    r1 = a * (1.0 - ecc_squared) / (1.0 - ecc_squared * sin(phi1_rad) ** 2) ** 1.5
    d = x / (n1 * k0)

    lat_rad = (
        phi1_rad
        - (
            n1
            * tan(phi1_rad)
            / r1
        )
        * (
            d**2 / 2.0
            - (5.0 + 3.0 * t1 + 10.0 * c1 - 4.0 * c1**2 - 9.0 * ecc_prime_squared) * d**4 / 24.0
            + (61.0 + 90.0 * t1 + 298.0 * c1 + 45.0 * t1**2 - 252.0 * ecc_prime_squared - 3.0 * c1**2)
            * d**6
            / 720.0
        )
    )
    lon_origin = (zone - 1) * 6 - 180 + 3
    lon_rad = (
        d
        - (1.0 + 2.0 * t1 + c1) * d**3 / 6.0
        + (5.0 - 2.0 * c1 + 28.0 * t1 - 3.0 * c1**2 + 8.0 * ecc_prime_squared + 24.0 * t1**2) * d**5 / 120.0
    ) / cos(phi1_rad)

    lat = lat_rad * 180.0 / 3.141592653589793
    lon = lon_origin + lon_rad * 180.0 / 3.141592653589793
    return lon, lat
