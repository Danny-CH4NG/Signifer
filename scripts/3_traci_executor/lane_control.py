from __future__ import annotations

from dataclasses import dataclass, field
from typing import Iterable
from command_loader import StrategyLaneClosure


@dataclass(frozen=True)
class AppliedLaneClosure:
    lane_id: str
    edge_id: str
    lane_index: int
    applied_methods: tuple[str, ...]


@dataclass
class LaneClosureController:
    lane_closures: tuple[StrategyLaneClosure, ...]
    stopped_vehicle_ids: set[str] = field(default_factory=set)

    def step(self, traci_module) -> None:
        for lane in self.lane_closures:
            barrier_pos = max(10.0, traci_module.lane.getLength(lane.lane_id) * 0.82)
            vehicle_ids = traci_module.edge.getLastStepVehicleIDs(lane.edge_id)
            for vehicle_id in vehicle_ids:
                if traci_module.vehicle.getLaneID(vehicle_id) != lane.lane_id:
                    continue
                lane_position = traci_module.vehicle.getLanePosition(vehicle_id)
                if lane_position >= barrier_pos - 5:
                    self._stop_before_junction(traci_module, vehicle_id, lane, barrier_pos)

    def _stop_before_junction(self, traci_module, vehicle_id: str, lane: StrategyLaneClosure, barrier_pos: float) -> None:
        traci_module.vehicle.setSpeed(vehicle_id, 0.0)
        self.stopped_vehicle_ids.add(vehicle_id)


def validate_lane_ids(traci_module, lane_closures: Iterable[StrategyLaneClosure]) -> None:
    available_lanes = set(traci_module.lane.getIDList())
    missing = [lane.lane_id for lane in lane_closures if lane.lane_id not in available_lanes]
    if missing:
        raise ValueError(f"Lane ids are not present in the running SUMO network: {', '.join(missing)}")


def apply_lane_closures(traci_module, lane_closures: Iterable[StrategyLaneClosure]) -> list[AppliedLaneClosure]:
    validate_lane_ids(traci_module, lane_closures)
    applied: list[AppliedLaneClosure] = []
    for lane in lane_closures:
        methods: list[str] = []

        # Keep the lane technically present for route loading, but strongly discourage use.
        traci_module.lane.setMaxSpeed(lane.lane_id, 0.1)
        methods.append("setMaxSpeed(0.1)")

        applied.append(
            AppliedLaneClosure(
                lane_id=lane.lane_id,
                edge_id=lane.edge_id,
                lane_index=lane.lane_index,
                applied_methods=tuple(methods),
            )
        )
    return applied


def build_lane_closure_controller(lane_closures: Iterable[StrategyLaneClosure]) -> LaneClosureController | None:
    closures = tuple(lane_closures)
    if not closures:
        return None
    return LaneClosureController(lane_closures=closures)
