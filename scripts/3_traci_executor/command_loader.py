from __future__ import annotations

from dataclasses import dataclass
import json
from pathlib import Path
import xml.etree.ElementTree as ET


@dataclass(frozen=True)
class StrategyLaneClosure:
    approach_id: str
    edge_id: str
    lane_index: int
    lane_id: str
    lane_position: str
    movement: str
    travel_direction: str
    closure_scope: str
    reason: str


@dataclass(frozen=True)
class StrategyRerouteAction:
    action: str
    from_edge_id: str
    affected_lane_id: str
    affected_movement: str
    target_edge_id: str | None
    target_lane_index: int | None
    selection_share: float
    force_change: bool
    fallback_mode: str
    message: str


@dataclass(frozen=True)
class StrategySignalAdjustment:
    signal_id: str
    phase_name: str | None
    secondary_phase_name: str | None
    action: str
    delta_seconds: int | None
    secondary_delta_seconds: int | None
    rationale: str


@dataclass(frozen=True)
class StrategyRecord:
    id: str
    priority: int
    summary: str
    lane_closures: tuple[StrategyLaneClosure, ...]
    reroute_actions: tuple[StrategyRerouteAction, ...]
    signal_adjustments: tuple[StrategySignalAdjustment, ...]
    expected_effect: str
    rationale: str


@dataclass(frozen=True)
class LoadedStrategyContext:
    commands_path: Path
    scenario_dir: Path
    sumocfg_file: Path
    net_file: Path
    output_dir: Path
    strategy: StrategyRecord
    default_begin: float | None
    default_end: float | None


def load_strategy_context(
    commands_json: str | Path,
    strategy_id: str | None = None,
    output_dir: str | Path | None = None,
) -> LoadedStrategyContext:
    commands_path = Path(commands_json).expanduser().resolve()
    with commands_path.open("r", encoding="utf-8") as file:
        document = json.load(file)

    meta = document.get("meta", {})
    simulation_check = document.get("simulation_check", {})
    scenario_dir = _resolve_existing_path(str(meta["scenario_dir"]), commands_path.parent, expect_dir=True)
    sumocfg_file = _resolve_existing_path(str(meta["sumocfg_file"]), scenario_dir)
    net_file = _resolve_existing_path(str(meta["net_file"]), scenario_dir)
    selected_strategy_id = strategy_id or simulation_check.get("selected_strategy_id")
    if not selected_strategy_id:
        raise ValueError("No strategy id was provided and commands.json does not specify a selected strategy.")
    strategy = _select_strategy(document, selected_strategy_id)
    begin_value, end_value = read_time_window(sumocfg_file)
    final_output_dir = Path(output_dir).expanduser().resolve() if output_dir else commands_path.parent
    return LoadedStrategyContext(
        commands_path=commands_path,
        scenario_dir=scenario_dir,
        sumocfg_file=sumocfg_file,
        net_file=net_file,
        output_dir=final_output_dir,
        strategy=strategy,
        default_begin=begin_value,
        default_end=end_value,
    )


def read_time_window(sumocfg_file: Path) -> tuple[float | None, float | None]:
    root = ET.parse(sumocfg_file).getroot()
    time_node = root.find("time")
    if time_node is None:
        return None, None
    begin_value = _read_float(time_node.find("begin"))
    end_value = _read_float(time_node.find("end"))
    return begin_value, end_value


def build_default_fcd_output_path(output_dir: Path, strategy_id: str) -> Path:
    safe_id = strategy_id.replace("/", "_").replace("\\", "_")
    return output_dir / f"fcd-{safe_id}.xml"


def _select_strategy(document: dict[str, object], strategy_id: str) -> StrategyRecord:
    strategies = document.get("strategies", [])
    if not isinstance(strategies, list):
        raise ValueError("commands.json does not contain a valid strategies array")
    for raw_strategy in strategies:
        if not isinstance(raw_strategy, dict):
            continue
        if raw_strategy.get("id") == strategy_id:
            return StrategyRecord(
                id=str(raw_strategy["id"]),
                priority=int(raw_strategy.get("priority", 1)),
                summary=str(raw_strategy.get("summary", "")),
                lane_closures=tuple(_parse_lane_closure(item) for item in raw_strategy.get("lane_closures", [])),
                reroute_actions=tuple(
                    _parse_reroute_action(item) for item in raw_strategy.get("reroute_actions", [])
                ),
                signal_adjustments=tuple(
                    _parse_signal_adjustment(item) for item in raw_strategy.get("signal_adjustments", [])
                ),
                expected_effect=str(raw_strategy.get("expected_effect", "")),
                rationale=str(raw_strategy.get("rationale", "")),
            )
    available = ", ".join(
        str(strategy.get("id"))
        for strategy in strategies
        if isinstance(strategy, dict) and strategy.get("id") is not None
    )
    raise ValueError(f"Unknown strategy id '{strategy_id}'. Available: {available}")


def _resolve_existing_path(raw_path: str, fallback_dir: Path, expect_dir: bool = False) -> Path:
    candidate = Path(raw_path)
    fallback_name = raw_path.replace("\\", "/").rstrip("/").split("/")[-1]
    candidates = [candidate]
    if not candidate.is_absolute():
        candidates.append((fallback_dir / candidate).resolve())
    if expect_dir:
        candidates.append(fallback_dir.resolve())
    if fallback_name:
        candidates.append((fallback_dir / fallback_name).resolve())
    candidates.append((fallback_dir / candidate.name).resolve())
    for item in candidates:
        if item.exists() and (item.is_dir() if expect_dir else item.is_file()):
            return item.resolve()
    kind = "directory" if expect_dir else "file"
    raise FileNotFoundError(f"Could not resolve referenced {kind}: {raw_path}")


def _read_float(node: ET.Element | None) -> float | None:
    if node is None or node.get("value") is None:
        return None
    return float(node.get("value"))


def _parse_lane_closure(raw_lane: object) -> StrategyLaneClosure:
    if not isinstance(raw_lane, dict):
        raise ValueError("lane_closures entries must be JSON objects")
    return StrategyLaneClosure(
        approach_id=str(raw_lane.get("approach_id", "")),
        edge_id=str(raw_lane["edge_id"]),
        lane_index=int(raw_lane["lane_index"]),
        lane_id=str(raw_lane["lane_id"]),
        lane_position=str(raw_lane.get("lane_position", "")),
        movement=str(raw_lane.get("movement", "")),
        travel_direction=str(raw_lane.get("travel_direction", "")),
        closure_scope=str(raw_lane.get("closure_scope", "")),
        reason=str(raw_lane.get("reason", "")),
    )


def _parse_reroute_action(raw_action: object) -> StrategyRerouteAction:
    if not isinstance(raw_action, dict):
        raise ValueError("reroute_actions entries must be JSON objects")
    target_edge_id = raw_action.get("target_edge_id")
    return StrategyRerouteAction(
        action=str(raw_action.get("action", "")),
        from_edge_id=str(raw_action.get("from_edge_id", "")),
        affected_lane_id=str(raw_action.get("affected_lane_id", "")),
        affected_movement=str(raw_action.get("affected_movement", "")),
        target_edge_id=str(target_edge_id) if target_edge_id is not None else None,
        target_lane_index=int(raw_action["target_lane_index"]) if raw_action.get("target_lane_index") is not None else None,
        selection_share=float(raw_action.get("selection_share", 0.0)),
        force_change=bool(raw_action.get("force_change", False)),
        fallback_mode=str(raw_action.get("fallback_mode", "stop_before_closure")),
        message=str(raw_action.get("message", "")),
    )


def _parse_signal_adjustment(raw_adjustment: object) -> StrategySignalAdjustment:
    if not isinstance(raw_adjustment, dict):
        raise ValueError("signal_adjustments entries must be JSON objects")
    delta_seconds = raw_adjustment.get("delta_seconds")
    return StrategySignalAdjustment(
        signal_id=str(raw_adjustment.get("signal_id", "")),
        phase_name=str(raw_adjustment["phase_name"]) if raw_adjustment.get("phase_name") is not None else None,
        secondary_phase_name=str(raw_adjustment["secondary_phase_name"])
        if raw_adjustment.get("secondary_phase_name") is not None
        else None,
        action=str(raw_adjustment.get("action", "")),
        delta_seconds=int(delta_seconds) if delta_seconds is not None else None,
        secondary_delta_seconds=int(raw_adjustment["secondary_delta_seconds"])
        if raw_adjustment.get("secondary_delta_seconds") is not None
        else None,
        rationale=str(raw_adjustment.get("rationale", "")),
    )
