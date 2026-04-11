from __future__ import annotations

import os

from langchain_openai import ChatOpenAI

from models import IncidentAnalysis
from net_index import NetworkIndex


DEFAULT_MODEL = "gpt-4.1-mini"


def build_openai_llm(model_name: str | None = None) -> ChatOpenAI:
    if not os.environ.get("OPENAI_API_KEY"):
        raise EnvironmentError("OPENAI_API_KEY is not set. Export it before running the CLI agent.")
    return ChatOpenAI(model=model_name or DEFAULT_MODEL, temperature=0)


def build_incident_prompt(user_input: str, index: NetworkIndex) -> str:
    approach_lines = []
    for approach_id, approach in sorted(index.approaches_by_id.items()):
        lane_descriptions = []
        for lane in sorted(approach.entry_lanes, key=lambda lane: lane.lane_index, reverse=True):
            connections = index.connections_by_from_lane.get(lane.lane_id, ())
            movements = sorted({connection.movement for connection in connections})
            lane_descriptions.append(f"lane_index={lane.lane_index}, lane_id={lane.lane_id}, movements={movements}")
        approach_lines.append(
            f"- approach={approach_id}, inbound_edge_id={approach.inbound_edge_id}, entry_lanes=[{'; '.join(lane_descriptions)}]"
        )

    return f"""
你是 SIGNIFER 的 Incident Analyst。

任務:
1. 解析使用者輸入的事故位置、方向、車道、事件型態、嚴重度與封閉條件。
2. 只能使用下列 scenario context 中存在的 approach 名稱。
3. 若使用者提到「北往南/南往北/東往西/西往東」，請將它理解為 travel_direction。
4. `lane_selector` 只能輸出 `leftmost`, `middle`, `rightmost`, `all`, `unknown`。
5. `target_movement` 只能輸出 `left`, `through`, `right`, `uturn`, `unknown`。
6. `closure_scope` 只能輸出 `full_lane`, `partial_lane`, `shoulder_only`, `unknown`。
7. `confidence` 請輸出 0 到 1 之間。
8. 請用繁體中文撰寫 summary、closure_condition、reasoning。
9. 若 `lane_selector` 為 `middle`，`lane_count` 必須輸出 1。

Scenario context:
{chr(10).join(approach_lines)}

User input:
{user_input}
""".strip()


def analyst_chain(model_name: str | None = None):
    llm = build_openai_llm(model_name)
    return llm.with_structured_output(IncidentAnalysis)
