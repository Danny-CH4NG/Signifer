"""Serialize SUMO traffic-light programs and per-step state timelines for web export."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any


def _phase_to_dict(traci_module, phase) -> dict[str, Any]:
    return {
        "duration": float(phase.duration),
        "state": str(phase.state),
        "name": str(getattr(phase, "name", "") or ""),
        "minDur": float(getattr(phase, "minDur", -1) or -1),
        "maxDur": float(getattr(phase, "maxDur", -1) or -1),
    }


def logic_to_dict(traci_module, logic) -> dict[str, Any]:
    try:
        type_val = int(logic.type)
    except (TypeError, ValueError):
        type_val = logic.type
    return {
        "programID": str(logic.programID),
        "type": type_val,
        "currentPhaseIndex": int(logic.currentPhaseIndex),
        "phases": [_phase_to_dict(traci_module, p) for p in logic.phases],
    }


def capture_all_programs(traci_module, tls_ids: tuple[str, ...]) -> dict[str, Any]:
    """Snapshot ``programID -> logic dict`` for each tls id."""
    out: dict[str, Any] = {}
    for tls_id in tls_ids:
        logics = traci_module.trafficlight.getAllProgramLogics(tls_id)
        if not logics:
            continue
        out[tls_id] = logic_to_dict(traci_module, logics[0])
    return out


def tls_wgs84_positions(
    traci_module,
    tls_ids: tuple[str, ...],
    convert_xy_to_lon_lat,
) -> list[dict[str, Any]]:
    """``trafficlight.getPosition`` -> WGS84 for map markers."""
    rows: list[dict[str, Any]] = []
    for tls_id in tls_ids:
        try:
            x, y = traci_module.trafficlight.getPosition(tls_id)
        except Exception:  # noqa: BLE001
            continue
        lon, lat = convert_xy_to_lon_lat(float(x), float(y))
        rows.append({"signalId": tls_id, "position": [lon, lat]})
    return rows


@dataclass
class SignalTimelineRecorder:
    """Record phase/state changes only (compact timeline)."""

    tls_ids: tuple[str, ...]
    timeline: list[dict[str, Any]] = field(default_factory=list)
    _last: dict[str, tuple[int, str]] = field(default_factory=dict)

    def step(self, traci_module, time_s: float) -> None:
        snap: dict[str, Any] = {}
        for tls_id in self.tls_ids:
            try:
                phase_index = int(traci_module.trafficlight.getPhase(tls_id))
                state = str(traci_module.trafficlight.getRedYellowGreenState(tls_id))
            except Exception:  # noqa: BLE001
                continue
            key = (phase_index, state)
            prev = self._last.get(tls_id)
            if prev != key:
                self._last[tls_id] = key
                snap[tls_id] = {"phaseIndex": phase_index, "state": state}
        if snap:
            self.timeline.append({"time": round(time_s, 3), "signals": snap})

    def seed_initial(self, traci_module, time_s: float = 0.0) -> None:
        """Force first sample so timeline is non-empty when nothing changes early."""
        snap: dict[str, Any] = {}
        for tls_id in self.tls_ids:
            try:
                phase_index = int(traci_module.trafficlight.getPhase(tls_id))
                state = str(traci_module.trafficlight.getRedYellowGreenState(tls_id))
            except Exception:  # noqa: BLE001
                continue
            self._last[tls_id] = (phase_index, state)
            snap[tls_id] = {"phaseIndex": phase_index, "state": state}
        if snap:
            self.timeline.append({"time": round(time_s, 3), "signals": snap})


def write_signals_json(
    output_path: Path,
    *,
    strategy_id: str,
    net_file: Path,
    commands_json: Path,
    programs_before: dict[str, Any],
    programs_after: dict[str, Any],
    timeline: list[dict[str, Any]],
    signal_locations: list[dict[str, Any]],
    applied_adjustments: list[Any] | None,
) -> None:
    """Write per-strategy ``signals-<id>.json`` next to FCD output."""
    adj_out: list[dict[str, Any]] = []
    if applied_adjustments:
        for item in applied_adjustments:
            if hasattr(item, "__dataclass_fields__"):
                adj_out.append(asdict(item))
            elif isinstance(item, dict):
                adj_out.append(item)
            else:
                adj_out.append(
                    {
                        "signal_id": getattr(item, "signal_id", ""),
                        "action": getattr(item, "action", ""),
                        "actual_phase_name": getattr(item, "actual_phase_name", None),
                        "delta_seconds": getattr(item, "delta_seconds", None),
                    }
                )

    doc: dict[str, Any] = {
        "meta": {
            "crs": "EPSG:4326",
            "timeUnit": "seconds",
            "strategyId": strategy_id,
            "netFile": str(net_file.resolve()),
            "commandsJson": str(commands_json.resolve()),
        },
        "programs": {"before": programs_before, "after": programs_after},
        "appliedAdjustments": adj_out,
        "signalLocations": signal_locations,
        "timeline": timeline,
    }
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open("w", encoding="utf-8") as f:
        json.dump(doc, f, ensure_ascii=False, indent=2)
        f.write("\n")
