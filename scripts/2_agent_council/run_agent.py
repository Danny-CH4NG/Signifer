from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys


SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from models import CliConfig
from net_index import ScenarioDiscoveryError, build_network_index, discover_scenario_files


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Parse a natural-language incident into a validated SUMO commands.json via LangGraph."
    )
    parser.add_argument(
        "--input",
        required=True,
        help="Natural-language incident description.",
    )
    parser.add_argument(
        "--strategy",
        type=int,
        required=True,
        help="How many strategy candidates to generate.",
    )
    parser.add_argument(
        "--scenario-dir",
        required=True,
        help="Directory containing a built SUMO scenario, including .sumocfg and .net.xml.",
    )
    parser.add_argument(
        "--output-json",
        help="Output path for commands.json. Defaults to <scenario-dir>/commands.json.",
    )
    parser.add_argument(
        "--model",
        default="gpt-5.4-mini",
        help="OpenAI model name for the Incident Analyst node.",
    )
    parser.add_argument(
        "--sumocfg",
        help="Optional explicit .sumocfg filename inside the scenario directory.",
    )
    parser.add_argument(
        "--junction-id",
        help="Optional explicit target junction / tlLogic id. If omitted, the CLI tries to infer it from the net filename.",
    )
    parser.add_argument(
        "--simulator",
        choices=("auto", "local", "docker", "skip"),
        default="auto",
        help="Simulation backend for the Simulated Execution node.",
    )
    parser.add_argument(
        "--sumo-binary",
        default="sumo",
        help="SUMO binary name or path for local simulation mode.",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    scenario_dir = Path(args.scenario_dir).expanduser().resolve()
    output_json = Path(args.output_json).expanduser().resolve() if args.output_json else scenario_dir / "commands.json"

    config = CliConfig(
        input_text=args.input,
        strategy_count=args.strategy,
        scenario_dir=scenario_dir,
        output_json=output_json,
        model_name=args.model,
        junction_id=args.junction_id,
        simulator_backend=args.simulator,
        sumo_binary=args.sumo_binary,
        sumocfg_name=args.sumocfg,
    )

    try:
        scenario = discover_scenario_files(config.scenario_dir, config.sumocfg_name)
        network_index = build_network_index(scenario, preferred_tl_id=config.junction_id)
    except ScenarioDiscoveryError as error:
        print(f"Scenario discovery failed: {error}", file=sys.stderr)
        return 1
    except Exception as error:  # noqa: BLE001
        print(f"Failed to load scenario assets: {error}", file=sys.stderr)
        return 1

    try:
        from graph import build_agent_graph
    except ImportError as error:
        print(
            "Missing runtime dependencies. Install them first, for example: `pip install -r requirements.txt`.",
            file=sys.stderr,
        )
        print(str(error), file=sys.stderr)
        return 1

    app = build_agent_graph()
    try:
        final_state = app.invoke(
            {
                "user_input": config.input_text,
                "strategy_count": config.strategy_count,
                "model_name": config.model_name,
                "scenario": scenario,
                "network_index": network_index,
                "max_retries": config.strategy_count,
                "simulator_backend": config.simulator_backend,
                "sumo_binary": config.sumo_binary,
            }
        )
    except Exception as error:  # noqa: BLE001
        print(f"Agent execution failed: {error}", file=sys.stderr)
        return 1

    document = final_state["commands_document"]
    config.output_json.parent.mkdir(parents=True, exist_ok=True)
    with config.output_json.open("w", encoding="utf-8") as file:
        json.dump(document.model_dump(mode="json"), file, ensure_ascii=False, indent=2)
        file.write("\n")

    print(f"Scenario dir:   {scenario.scenario_dir}")
    print(f"SUMO config:    {scenario.sumocfg_file}")
    print(f"SUMO net:       {scenario.net_file}")
    print(f"Output JSON:    {config.output_json}")
    print(f"Selected model: {config.model_name}")
    print(f"Simulation:     {document.simulation_check.status}")
    if document.simulation_check.selected_strategy_id:
        print(f"Strategy:       {document.simulation_check.selected_strategy_id}")
    for lane in document.affected_lanes:
        print(f"Affected lane:  {lane.lane_id} ({lane.edge_id} lane {lane.lane_index})")

    return 0 if document.simulation_check.status in {"passed", "skipped"} else 1


if __name__ == "__main__":
    raise SystemExit(main())
