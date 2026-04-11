from __future__ import annotations

from datetime import datetime, timezone
import os
from pathlib import Path
import shutil
import subprocess
from typing import Any

from langgraph.graph import END, StateGraph

from models import (
    CommandMeta,
    CommandsDocument,
    GraphState,
    RerouteAction,
    SignalAdjustment,
    SimulationCheck,
    StrategyPlan,
    ValidationResult,
)
from net_index import NetworkIndex, infer_movement_from_travel, resolve_analysis_to_lanes, validate_resolved_lanes
from prompting import build_incident_prompt, analyst_chain


def build_agent_graph():
    graph = StateGraph(GraphState)
    graph.add_node("incident_analyst", incident_analyst_node)
    graph.add_node("route_optimizer", route_optimizer_node)
    graph.add_node("simulated_execution", simulated_execution_node)
    graph.set_entry_point("incident_analyst")
    graph.add_edge("incident_analyst", "route_optimizer")
    graph.add_edge("route_optimizer", "simulated_execution")
    graph.add_conditional_edges(
        "simulated_execution",
        _next_after_simulation,
        {
            "retry": "route_optimizer",
            "finish": END,
        },
    )
    return graph.compile()


def incident_analyst_node(state: GraphState) -> GraphState:
    index: NetworkIndex = state["network_index"]
    prompt = build_incident_prompt(state["user_input"], index)
    chain = analyst_chain(state["model_name"])
    analysis = chain.invoke(prompt)
    affected_lanes = resolve_analysis_to_lanes(index, analysis)
    return {
        "analyst_prompt": prompt,
        "analysis": analysis,
        "affected_lanes": affected_lanes,
        "retry_count": 0,
        "errors": [],
    }


def route_optimizer_node(state: GraphState) -> GraphState:
    index: NetworkIndex = state["network_index"]
    analysis = state["analysis"]
    affected_lanes = state["affected_lanes"]
    strategy_count = state["strategy_count"]
    retry_count = state.get("retry_count", 0)
    previous_errors = state.get("errors", [])

    strategies = _generate_candidate_strategies(index, analysis, affected_lanes, strategy_count, previous_errors)
    selected_strategy_index = min(retry_count, len(strategies) - 1)
    return {
        "strategies": strategies,
        "selected_strategy_index": selected_strategy_index,
    }


def simulated_execution_node(state: GraphState) -> GraphState:
    index: NetworkIndex = state["network_index"]
    analysis = state["analysis"]
    affected_lanes = state["affected_lanes"]
    strategies = state["strategies"]
    selected_strategy_index = state["selected_strategy_index"]
    retry_count = state.get("retry_count", 0)
    strategy = strategies[selected_strategy_index]

    lane_ids_exist, edge_lane_pairs_valid, missing_lane_ids, mismatched_lane_indexes = validate_resolved_lanes(
        index,
        affected_lanes,
    )
    validation = ValidationResult(
        lane_ids_exist_in_net=lane_ids_exist,
        edge_lane_pairs_valid=edge_lane_pairs_valid,
        missing_lane_ids=missing_lane_ids,
        mismatched_lane_indexes=mismatched_lane_indexes,
    )

    simulation_check = _run_simulation_check(
        scenario_dir=index.scenario.scenario_dir,
        sumocfg_file=index.scenario.sumocfg_file,
        backend=state["simulator_backend"],
        sumo_binary=state["sumo_binary"],
        repo_root=Path(__file__).resolve().parents[2],
    )
    simulation_check.selected_strategy_id = strategy.id
    simulation_check.attempts = retry_count + 1

    errors = list(state.get("errors", []))
    if not validation.lane_ids_exist_in_net or not validation.edge_lane_pairs_valid:
        errors.append("Lane validation failed against net.xml")
        simulation_check.status = "failed"
        simulation_check.errors.extend(
            [
                *[f"Missing lane id: {lane_id}" for lane_id in validation.missing_lane_ids],
                *validation.mismatched_lane_indexes,
            ]
        )

    commands_document = CommandsDocument(
        meta=CommandMeta(
            source_text=state["user_input"],
            strategy_count=state["strategy_count"],
            model=state["model_name"],
            scenario_dir=str(index.scenario.scenario_dir),
            sumocfg_file=str(index.scenario.sumocfg_file),
            net_file=str(index.scenario.net_file),
            generated_at=datetime.now(timezone.utc).isoformat(),
        ),
        incident=analysis,
        affected_lanes=affected_lanes,
        strategies=strategies,
        simulation_check=simulation_check,
        validation=validation,
    )

    next_retry = retry_count
    if simulation_check.status == "failed":
        errors.append(f"Simulation failed for strategy {strategy.id}")
        next_retry += 1

    return {
        "validation": validation,
        "simulation_check": simulation_check,
        "commands_document": commands_document,
        "retry_count": next_retry,
        "errors": errors,
    }


def _next_after_simulation(state: GraphState) -> str:
    simulation = state["simulation_check"]
    if simulation.status == "failed" and state.get("retry_count", 0) < state["max_retries"]:
        return "retry"
    return "finish"


def _generate_candidate_strategies(
    index: NetworkIndex,
    analysis,
    affected_lanes,
    strategy_count: int,
    previous_errors: list[str],
) -> list[StrategyPlan]:
    lane = affected_lanes[0]
    target_movement = lane.movement
    primary_connection = next(iter(index.connections_by_from_lane.get(lane.lane_id, ())), None)
    primary_target = primary_connection.to_edge_id if primary_connection is not None else None
    alternate_targets = _candidate_alternative_targets(index, lane, primary_target)

    templates = [
        {
            "name": "balanced_diversion",
            "summary": "限制受影響車道並延長衝突較低方向的綠燈。",
            "action": "extend_green",
            "delta": 8,
            "reroute": "detour_hint",
            "reroute_share": 0.45,
            "force_change": True,
            "fallback_mode": "stop_before_closure",
            "effect": "以最小號誌改動換取基本繞道路徑。",
        },
        {
            "name": "aggressive_diversion",
            "summary": "提高改道路徑權重並明顯降低事故方向的放行比例。",
            "action": "rebalance_split",
            "delta": 15,
            "reroute": "reroute_flow",
            "reroute_share": 1.0,
            "force_change": True,
            "fallback_mode": "stop_before_closure",
            "effect": "較積極地把受影響 movement 導向替代路徑。",
        },
        {
            "name": "signal_buffer",
            "summary": "保守處理，優先保證模擬穩定並降低衝突。",
            "action": "hold_red",
            "delta": 10,
            "reroute": "warn_only",
            "reroute_share": 0.0,
            "force_change": False,
            "fallback_mode": "stop_before_closure",
            "effect": "以號誌緩衝為主，繞道建議為輔。",
        },
        {
            "name": "through_priority_shift",
            "summary": "維持主幹直行能力，同時繞開事故車道。",
            "action": "shorten_green",
            "delta": 6,
            "reroute": "reroute_flow",
            "reroute_share": 0.7,
            "force_change": True,
            "fallback_mode": "keep_route",
            "effect": "降低事故相位時間並保留整體路網吞吐。",
        },
        {
            "name": "recovery_mode",
            "summary": "針對持續失敗情境採用最保守 fallback。",
            "action": "no_change",
            "delta": None,
            "reroute": "warn_only",
            "reroute_share": 0.0,
            "force_change": False,
            "fallback_mode": "stop_before_closure",
            "effect": "僅保留事故封閉資訊與告警，避免造成額外設定風險。",
        },
    ]

    strategies: list[StrategyPlan] = []
    for priority, template in enumerate(templates[:strategy_count], start=1):
        reroute_target = _strategy_reroute_target(template["reroute"], alternate_targets, primary_target)
        target_lane_index = _source_lane_index_for_target(index, lane.edge_id, reroute_target)
        signal_adjustment = SignalAdjustment(
            signal_id=index.tl_logic_id,
            phase_name=_phase_name_for_movement(target_movement, lane.approach_id),
            secondary_phase_name=_secondary_phase_name_for_adjustment(template["action"], target_movement, lane.approach_id),
            action=template["action"],
            delta_seconds=template["delta"],
            secondary_delta_seconds=template["delta"] if template["action"] == "rebalance_split" else None,
            rationale=f"{template['summary']} 事故嚴重度為 {analysis.severity}。",
        )
        reroute_action = RerouteAction(
            action=template["reroute"],
            from_edge_id=lane.edge_id,
            affected_lane_id=lane.lane_id,
            affected_movement=target_movement,
            target_edge_id=reroute_target,
            target_lane_index=target_lane_index,
            selection_share=template["reroute_share"],
            force_change=template["force_change"],
            fallback_mode=template["fallback_mode"],
            message=_build_reroute_message(lane, template["reroute"], reroute_target),
        )
        rationale = analysis.reasoning
        if previous_errors:
            rationale = f"{analysis.reasoning} 前次失敗: {previous_errors[-1]}"
        strategies.append(
            StrategyPlan(
                id=f"strategy_{priority}_{template['name']}",
                priority=priority,
                summary=template["summary"],
                lane_closures=affected_lanes,
                reroute_actions=[reroute_action],
                signal_adjustments=[signal_adjustment],
                expected_effect=template["effect"],
                rationale=rationale,
                simulation_notes=[],
            )
        )
    return strategies


def _phase_name_for_movement(movement: str, approach_id: str) -> str | None:
    if movement == "through":
        return f"{approach_id}_through_priority"
    if movement == "left":
        return f"{approach_id}_left_priority"
    if movement == "right":
        return f"{approach_id}_right_buffer"
    return None


def _build_reroute_message(lane, action: str, target_edge_id: str | None) -> str:
    if action == "warn_only":
        return f"針對 {lane.lane_id} 發布告警，提醒後續 TraCI 執行器處理。"
    if target_edge_id:
        return f"建議將 {lane.lane_id} 的受影響車流優先導向 {target_edge_id}。"
    return f"建議針對 {lane.lane_id} 的受影響車流進行繞道處理。"


def _candidate_alternative_targets(index: NetworkIndex, lane, primary_target: str | None) -> list[str]:
    approach = index.approaches_by_id.get(lane.approach_id)
    if approach is None:
        return []
    return [edge_id for edge_id in approach.outbound_edge_ids if edge_id != primary_target]


def _strategy_reroute_target(
    action: str,
    alternate_targets: list[str],
    primary_target: str | None,
) -> str | None:
    if action == "warn_only":
        return None
    if not alternate_targets:
        return primary_target
    if action == "detour_hint":
        return alternate_targets[0]
    if action == "reroute_flow":
        return alternate_targets[-1]
    return primary_target


def _source_lane_index_for_target(index: NetworkIndex, from_edge_id: str, target_edge_id: str | None) -> int | None:
    if target_edge_id is None:
        return None
    lane_indexes = sorted(
        {
            connection.from_lane_index
            for connection in index.controlled_connections
            if connection.from_edge_id == from_edge_id and connection.to_edge_id == target_edge_id
        }
    )
    return lane_indexes[0] if lane_indexes else None


def _secondary_phase_name_for_adjustment(action: str, movement: str, approach_id: str) -> str | None:
    if action != "rebalance_split":
        return None
    phase_name = _phase_name_for_movement(movement, approach_id)
    if phase_name is None:
        return None
    if phase_name.startswith("north_") or phase_name.startswith("south_"):
        return phase_name.replace("north_", "east_").replace("south_", "east_")
    if phase_name.startswith("east_") or phase_name.startswith("west_"):
        return phase_name.replace("east_", "north_").replace("west_", "north_")
    return None


def _run_simulation_check(
    scenario_dir: Path,
    sumocfg_file: Path,
    backend: str,
    sumo_binary: str,
    repo_root: Path,
) -> SimulationCheck:
    if backend == "skip":
        return SimulationCheck(status="skipped", backend="skip", command=None, errors=[])

    selected_backend = backend
    command: list[str]
    cwd = scenario_dir
    if backend == "auto":
        if shutil.which(sumo_binary):
            selected_backend = "local"
        elif shutil.which("docker"):
            selected_backend = "docker"
        else:
            return SimulationCheck(
                status="failed",
                backend="auto",
                command=None,
                errors=["Neither local sumo nor docker was found in PATH."],
            )

    if selected_backend == "local":
        command = [sumo_binary, "-c", str(sumocfg_file)]
        cwd = scenario_dir
    elif selected_backend == "docker":
        relative_sumocfg = sumocfg_file.resolve().relative_to(repo_root.resolve())
        posix_sumocfg = "/workspace/" + relative_sumocfg.as_posix()
        command = ["docker", "compose", "run", "--rm", "sumo", "sumo", "-c", posix_sumocfg]
        cwd = repo_root
    else:
        return SimulationCheck(
            status="failed",
            backend="auto",
            command=None,
            errors=[f"Unsupported simulator backend: {backend}"],
        )

    try:
        completed = subprocess.run(
            command,
            cwd=cwd,
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
    except Exception as error:  # noqa: BLE001
        return SimulationCheck(
            status="failed",
            backend=selected_backend,
            command=" ".join(command),
            errors=[str(error)],
        )

    status = "passed" if completed.returncode == 0 else "failed"
    errors = [] if completed.returncode == 0 else [f"Simulator exited with code {completed.returncode}"]
    return SimulationCheck(
        status=status,
        backend=selected_backend,
        command=" ".join(command),
        errors=errors,
        stdout_tail=_tail(completed.stdout),
        stderr_tail=_tail(completed.stderr),
    )


def _tail(text: str | None, limit: int = 1200) -> str | None:
    if not text:
        return None
    return text[-limit:]
