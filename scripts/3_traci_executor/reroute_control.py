from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
import xml.etree.ElementTree as ET

from command_loader import StrategyRerouteAction


@dataclass
class RerouteController:
    actions: tuple[StrategyRerouteAction, ...]
    connection_map: dict[str, dict[str, tuple[int, ...]]]
    processed_vehicle_ids: set[str] = field(default_factory=set)
    counted_vehicle_ids: set[tuple[str, str]] = field(default_factory=set)
    applied_counts: dict[str, int] = field(default_factory=dict)

    def step(self, traci_module) -> None:
        for action in self.actions:
            if action.action == "warn_only" or not action.target_edge_id:
                continue
            vehicle_ids = traci_module.edge.getLastStepVehicleIDs(action.from_edge_id)
            for vehicle_id in vehicle_ids:
                if vehicle_id in self.processed_vehicle_ids and not action.force_change:
                    continue
                if not _matches_policy(vehicle_id, action.selection_share):
                    continue
                current_road = traci_module.vehicle.getRoadID(vehicle_id)
                if current_road != action.from_edge_id:
                    continue
                lane_id = traci_module.vehicle.getLaneID(vehicle_id)
                if lane_id != action.affected_lane_id:
                    continue
                lane_length = traci_module.lane.getLength(lane_id)
                lane_position = traci_module.vehicle.getLanePosition(vehicle_id)
                target_lane_indexes = self.connection_map.get(action.from_edge_id, {}).get(action.target_edge_id, ())
                if not target_lane_indexes:
                    continue
                target_lane_index = action.target_lane_index if action.target_lane_index is not None else target_lane_indexes[0]
                try:
                    traci_module.vehicle.setRoute(vehicle_id, [action.from_edge_id, action.target_edge_id])
                except Exception:  # noqa: BLE001
                    pass
                try:
                    traci_module.vehicle.changeLane(vehicle_id, target_lane_index, 60 if action.force_change else 25)
                except Exception:  # noqa: BLE001
                    if lane_position >= lane_length * 0.78:
                        _apply_fallback(traci_module, action, vehicle_id, lane_position, lane_length)
                    continue
                if lane_position >= lane_length * 0.9:
                    _apply_fallback(traci_module, action, vehicle_id, lane_position, lane_length)
                self.processed_vehicle_ids.add(vehicle_id)
                vehicle_key = (action.action, vehicle_id)
                if vehicle_key not in self.counted_vehicle_ids:
                    self.counted_vehicle_ids.add(vehicle_key)
                    self.applied_counts[action.action] = self.applied_counts.get(action.action, 0) + 1


def build_reroute_controller(
    net_file: Path,
    actions: tuple[StrategyRerouteAction, ...],
) -> RerouteController | None:
    effective_actions = tuple(action for action in actions if action.action != "warn_only" and action.target_edge_id)
    if not effective_actions:
        return None
    return RerouteController(
        actions=actions,
        connection_map=_read_connection_map(net_file),
    )


def _read_connection_map(net_file: Path) -> dict[str, dict[str, tuple[int, ...]]]:
    root = ET.parse(net_file).getroot()
    connection_map: dict[str, dict[str, set[int]]] = {}
    for connection in root.findall("connection"):
        from_edge = connection.get("from")
        to_edge = connection.get("to")
        from_lane = connection.get("fromLane")
        if from_edge is None or to_edge is None or from_lane is None:
            continue
        if from_edge.startswith(":") or to_edge.startswith(":"):
            continue
        connection_map.setdefault(from_edge, {}).setdefault(to_edge, set()).add(int(from_lane))
    return {
        edge_id: {
            target_edge: tuple(sorted(lane_indexes))
            for target_edge, lane_indexes in targets.items()
        }
        for edge_id, targets in connection_map.items()
    }


def _matches_policy(vehicle_id: str, selection_share: float) -> bool:
    bucket = sum(ord(char) for char in vehicle_id) % 100
    return bucket < int(selection_share * 100)


def _apply_fallback(traci_module, action: StrategyRerouteAction, vehicle_id: str, lane_position: float, lane_length: float) -> None:
    if action.fallback_mode == "keep_route":
        return
    if action.fallback_mode == "remove_vehicle":
        try:
            traci_module.vehicle.remove(vehicle_id)
        except Exception:  # noqa: BLE001
            return
        return
    try:
        traci_module.vehicle.setSpeed(vehicle_id, 0.0)
    except Exception:  # noqa: BLE001
        return
