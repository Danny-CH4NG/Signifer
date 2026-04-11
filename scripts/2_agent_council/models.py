from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator, model_validator
from typing_extensions import TypedDict


Severity = Literal["low", "medium", "high", "critical"]
Importance = Literal["low", "medium", "high", "critical"]
LaneSelector = Literal["leftmost", "middle", "rightmost", "all", "unknown"]
Movement = Literal["left", "through", "right", "uturn", "unknown"]
ClosureScope = Literal["full_lane", "partial_lane", "shoulder_only", "unknown"]
SimulationStatus = Literal["passed", "failed", "skipped"]


@dataclass(frozen=True)
class ScenarioFiles:
    scenario_dir: Path
    sumocfg_file: Path
    net_file: Path
    route_file: Path | None
    additional_files: tuple[Path, ...]


class IncidentAnalysis(BaseModel):
    summary: str = Field(description="One-sentence summary of the incident.")
    incident_type: str = Field(description="Incident type such as crash, breakdown, flooding, etc.")
    severity: Severity
    importance: Importance
    location_text: str = Field(description="Original location phrase extracted from the user input.")
    approach_hint: str = Field(description="Approach side, such as north/east/south/west.")
    travel_direction: str = Field(description="Travel direction, such as southbound or eastbound.")
    lane_selector: LaneSelector = "unknown"
    target_movement: Movement = "unknown"
    closure_scope: ClosureScope = "full_lane"
    lane_count: int = Field(default=1, ge=1, le=4)
    closure_condition: str = Field(description="Natural-language closure condition.")
    signal_bias_hint: str = Field(description="Suggested signal bias direction or objective.")
    confidence: float = Field(default=0.0, ge=0.0, le=1.0)
    reasoning: str = Field(description="Short reasoning for why this interpretation is selected.")

    @model_validator(mode="after")
    def normalize_middle_lane_count(self) -> "IncidentAnalysis":
        if self.lane_selector == "middle":
            self.lane_count = 1
        return self


class ResolvedLane(BaseModel):
    approach_id: str
    edge_id: str
    lane_index: int = Field(ge=0)
    lane_id: str
    lane_position: str
    movement: str
    travel_direction: str
    closure_scope: ClosureScope
    reason: str


class RerouteAction(BaseModel):
    action: Literal["reroute_flow", "detour_hint", "warn_only"]
    from_edge_id: str
    affected_lane_id: str
    affected_movement: str
    target_edge_id: str | None = None
    target_lane_index: int | None = None
    selection_share: float = Field(default=0.0, ge=0.0, le=1.0)
    force_change: bool = False
    fallback_mode: Literal["stop_before_closure", "keep_route", "remove_vehicle"] = "stop_before_closure"
    message: str


class SignalAdjustment(BaseModel):
    signal_id: str
    phase_name: str | None = None
    secondary_phase_name: str | None = None
    action: Literal["extend_green", "shorten_green", "rebalance_split", "hold_red", "no_change"]
    delta_seconds: int | None = None
    secondary_delta_seconds: int | None = None
    rationale: str


class StrategyPlan(BaseModel):
    id: str
    priority: int = Field(ge=1)
    summary: str
    lane_closures: list[ResolvedLane]
    reroute_actions: list[RerouteAction] = Field(default_factory=list)
    signal_adjustments: list[SignalAdjustment] = Field(default_factory=list)
    expected_effect: str
    rationale: str
    simulation_notes: list[str] = Field(default_factory=list)


class SimulationCheck(BaseModel):
    selected_strategy_id: str | None = None
    status: SimulationStatus
    attempts: int = Field(default=0, ge=0)
    command: str | None = None
    backend: Literal["auto", "local", "docker", "skip"]
    errors: list[str] = Field(default_factory=list)
    stdout_tail: str | None = None
    stderr_tail: str | None = None


class ValidationResult(BaseModel):
    lane_ids_exist_in_net: bool
    edge_lane_pairs_valid: bool
    missing_lane_ids: list[str] = Field(default_factory=list)
    mismatched_lane_indexes: list[str] = Field(default_factory=list)


class CommandMeta(BaseModel):
    source_text: str
    strategy_count: int = Field(ge=1)
    model: str
    scenario_dir: str
    sumocfg_file: str
    net_file: str
    generated_at: str


class CommandsDocument(BaseModel):
    meta: CommandMeta
    incident: IncidentAnalysis
    affected_lanes: list[ResolvedLane]
    strategies: list[StrategyPlan]
    simulation_check: SimulationCheck
    validation: ValidationResult

    @model_validator(mode="after")
    def ensure_selected_strategy_exists(self) -> "CommandsDocument":
        if self.simulation_check.selected_strategy_id is None:
            return self
        strategy_ids = {strategy.id for strategy in self.strategies}
        if self.simulation_check.selected_strategy_id not in strategy_ids:
            raise ValueError("simulation_check.selected_strategy_id must refer to one of the strategies")
        return self


class GraphState(TypedDict, total=False):
    user_input: str
    strategy_count: int
    model_name: str
    scenario: ScenarioFiles
    network_index: Any
    analyst_prompt: str
    analysis: IncidentAnalysis
    affected_lanes: list[ResolvedLane]
    strategies: list[StrategyPlan]
    selected_strategy_index: int
    simulation_check: SimulationCheck
    validation: ValidationResult
    commands_document: CommandsDocument
    retry_count: int
    max_retries: int
    simulator_backend: str
    sumo_binary: str
    errors: list[str]


class CliConfig(BaseModel):
    input_text: str
    strategy_count: int = Field(ge=1, le=10)
    scenario_dir: Path
    output_json: Path
    model_name: str
    junction_id: str | None = None
    simulator_backend: Literal["auto", "local", "docker", "skip"] = "auto"
    sumo_binary: str = "sumo"
    sumocfg_name: str | None = None

    @field_validator("scenario_dir", "output_json", mode="before")
    @classmethod
    def _coerce_path(cls, value: Any) -> Path:
        return Path(value)
