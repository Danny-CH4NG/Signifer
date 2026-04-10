import argparse
import os
import sys


def ensure_sumo_tools_on_path() -> None:
    sumo_home = os.environ.get("SUMO_HOME")
    if not sumo_home:
        raise RuntimeError("SUMO_HOME is not set. Please set SUMO_HOME to your SUMO install path.")

    tools_path = os.path.join(sumo_home, "tools")
    if tools_path not in sys.path:
        sys.path.append(tools_path)


def run_simulation(use_gui: bool) -> str:
    ensure_sumo_tools_on_path()

    import traci  # noqa: WPS433

    base_dir = "/workspace/examples/hello"
    config_path = os.path.join(base_dir, "hello.sumocfg")
    binary = "sumo-gui" if use_gui else "sumo"

    traci.start([binary, "-c", config_path, "--start"])

    step_count = 0
    while traci.simulation.getMinExpectedNumber() > 0:
        traci.simulationStep()
        step_count += 1

    traci.close()

    output_dir = "/shared_output"
    os.makedirs(output_dir, exist_ok=True)
    output_file = os.path.join(output_dir, "traci_hello_output.txt")

    with open(output_file, "w", encoding="utf-8") as file:
        file.write(f"TraCI hello world completed. Steps run: {step_count}\n")

    return output_file


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Simple TraCI hello-world script for SUMO.")
    parser.add_argument(
        "--gui",
        action="store_true",
        help="Run with sumo-gui instead of sumo.",
    )
    return parser.parse_args()


if __name__ == "__main__":
    args = parse_args()
    result_path = run_simulation(use_gui=args.gui)
    print(f"Output written to: {result_path}")
