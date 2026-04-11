from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import xml.etree.ElementTree as ET

from command_loader import StrategySignalAdjustment


MIN_PHASE_DURATION = 3.0


@dataclass(frozen=True)
class AppliedSignalAdjustment:
    signal_id: str
    action: str
    actual_phase_name: str | None
    delta_seconds: int | None


def apply_signal_adjustments(
    traci_module,
    net_file: Path,
    adjustments: tuple[StrategySignalAdjustment, ...],
) -> list[AppliedSignalAdjustment]:
    if not adjustments:
        return []

    phase_names_by_signal = _read_phase_names(net_file)
    applied: list[AppliedSignalAdjustment] = []
    grouped: dict[str, list[StrategySignalAdjustment]] = {}
    for adjustment in adjustments:
        grouped.setdefault(adjustment.signal_id, []).append(adjustment)

    for signal_id, signal_adjustments in grouped.items():
        logic = traci_module.trafficlight.getAllProgramLogics(signal_id)[0]
        phases = [_clone_phase(traci_module, phase) for phase in logic.phases]
        actual_names = phase_names_by_signal.get(signal_id, tuple(phase.name for phase in phases))
        for adjustment in signal_adjustments:
            actual_phase_name = _resolve_actual_phase_name(adjustment.phase_name, actual_names)
            _apply_adjustment(phases, actual_names, adjustment, actual_phase_name)
            applied.append(
                AppliedSignalAdjustment(
                    signal_id=signal_id,
                    action=adjustment.action,
                    actual_phase_name=actual_phase_name,
                    delta_seconds=adjustment.delta_seconds,
                )
            )
        new_logic = traci_module.trafficlight.Logic(
            logic.programID,
            logic.type,
            logic.currentPhaseIndex,
            tuple(phases),
            getattr(logic, "subParameter", None),
        )
        traci_module.trafficlight.setProgramLogic(signal_id, new_logic)
    return applied


def _apply_adjustment(phases, actual_names, adjustment: StrategySignalAdjustment, actual_phase_name: str | None) -> None:
    delta = float(adjustment.delta_seconds or 0)
    target_index = _find_phase_index(actual_names, actual_phase_name)
    all_red_index = _find_phase_index(actual_names, "all_red")
    secondary_name = _resolve_actual_phase_name(adjustment.secondary_phase_name, actual_names)
    secondary_index = _find_phase_index(actual_names, secondary_name)
    secondary_delta = float(adjustment.secondary_delta_seconds or 0)

    if adjustment.action == "extend_green" and target_index is not None:
        phases[target_index].duration += delta
        return

    if adjustment.action == "rebalance_split" and target_index is not None:
        phases[target_index].duration = max(MIN_PHASE_DURATION, phases[target_index].duration - delta)
        if secondary_index is not None:
            phases[secondary_index].duration += secondary_delta or delta
        else:
            counterpart_name = _counterpart_through_phase(actual_phase_name)
            counterpart_index = _find_phase_index(actual_names, counterpart_name)
            if counterpart_index is not None:
                phases[counterpart_index].duration += delta
        return

    if adjustment.action == "hold_red":
        if all_red_index is not None:
            phases[all_red_index].duration += delta
        if target_index is not None:
            phases[target_index].duration = max(MIN_PHASE_DURATION, phases[target_index].duration - delta)
        return

    if adjustment.action == "shorten_green" and target_index is not None:
        phases[target_index].duration = max(MIN_PHASE_DURATION, phases[target_index].duration - delta)


def _resolve_actual_phase_name(semantic_name: str | None, actual_names: tuple[str, ...]) -> str | None:
    if semantic_name is None:
        return None
    if semantic_name in actual_names:
        return semantic_name
    if semantic_name.endswith("_through_priority"):
        approach = semantic_name.split("_", 1)[0]
        return "ns_through" if approach in {"north", "south"} else "ew_through"
    if semantic_name.endswith("_left_priority"):
        approach = semantic_name.split("_", 1)[0]
        return "ns_left" if approach in {"north", "south"} else "ew_left"
    if semantic_name.endswith("_right_buffer"):
        return "all_red" if "all_red" in actual_names else None
    return None


def _counterpart_through_phase(actual_phase_name: str | None) -> str | None:
    if actual_phase_name == "ns_through":
        return "ew_through"
    if actual_phase_name == "ew_through":
        return "ns_through"
    return None


def _find_phase_index(actual_names: tuple[str, ...], name: str | None) -> int | None:
    if name is None:
        return None
    try:
        return actual_names.index(name)
    except ValueError:
        return None


def _clone_phase(traci_module, phase):
    return traci_module.trafficlight.Phase(
        phase.duration,
        phase.state,
        getattr(phase, "minDur", -1),
        getattr(phase, "maxDur", -1),
        getattr(phase, "next", ()),
        getattr(phase, "name", ""),
    )


def _read_phase_names(net_file: Path) -> dict[str, tuple[str, ...]]:
    root = ET.parse(net_file).getroot()
    result: dict[str, tuple[str, ...]] = {}
    for tl_logic in root.findall("tlLogic"):
        signal_id = tl_logic.get("id")
        if signal_id is None:
            continue
        result[signal_id] = tuple(phase.get("name", "") for phase in tl_logic.findall("phase"))
    return result
