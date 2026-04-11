"""
One-command pipeline:
1) Run all strategies from commands.json via run_strategy.py
2) Export trips/lanes/signals JSON via export_trips_json.py
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path


SCRIPT_DIR = Path(__file__).resolve().parent


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Run all strategies and generate trips/lanes/signals JSON in one command."
    )
    parser.add_argument(
        "--commands-json",
        type=Path,
        required=True,
        help="Path to commands.json.",
    )
    parser.add_argument(
        "--json-dir",
        type=Path,
        default=None,
        help="Output directory for trips.json / lanes.json / signals.json (default: <scenario_dir>/json).",
    )
    parser.add_argument(
        "--skip-simulation",
        action="store_true",
        help="Skip run_strategy loop and only merge/export JSON from existing files.",
    )
    parser.add_argument(
        "--force-local",
        action="store_true",
        help="Pass --force-local to run_strategy.py.",
    )
    parser.add_argument(
        "--sumo-binary",
        default=None,
        help="Pass --sumo-binary to run_strategy.py.",
    )
    parser.add_argument(
        "--begin",
        type=float,
        default=None,
        help="Pass --begin to run_strategy.py.",
    )
    parser.add_argument(
        "--end",
        type=float,
        default=None,
        help="Pass --end to run_strategy.py.",
    )
    parser.add_argument(
        "--no-validation",
        action="store_true",
        help="Pass --no-validation to export_trips_json.py.",
    )
    parser.add_argument(
        "--no-geo-alignment",
        action="store_true",
        help="Pass --no-geo-alignment to export_trips_json.py.",
    )
    parser.add_argument("--geo-ref-json", type=Path, default=None)
    parser.add_argument("--geo-ref-junction-id", default=None)
    parser.add_argument("--geo-ref-lat", type=float, default=None)
    parser.add_argument("--geo-ref-lon", type=float, default=None)
    return parser.parse_args()


def _resolve_scenario_dir(commands_json: Path, doc: dict) -> Path:
    raw = (doc.get("meta") or {}).get("scenario_dir")
    if not raw:
        raise ValueError("commands.json meta.scenario_dir is required")
    p = Path(raw).expanduser()
    if not p.is_absolute():
        p = (commands_json.parent / p).resolve()
    return p.resolve()


def _strategy_ids(doc: dict) -> list[str]:
    strategies = doc.get("strategies") or []
    out = [str(s["id"]) for s in strategies if isinstance(s, dict) and s.get("id")]
    if not out:
        raise ValueError("commands.json does not contain any strategy id")
    return out


def _run(cmd: list[str]) -> None:
    print("$ " + " ".join(cmd))
    subprocess.run(cmd, check=True)


def main() -> int:
    args = parse_args()
    commands_json = args.commands_json.expanduser().resolve()
    with commands_json.open("r", encoding="utf-8") as f:
        doc = json.load(f)

    scenario_dir = _resolve_scenario_dir(commands_json, doc)
    strategy_ids = _strategy_ids(doc)
    json_dir = (args.json_dir.expanduser().resolve() if args.json_dir else scenario_dir / "json").resolve()
    json_dir.mkdir(parents=True, exist_ok=True)

    run_strategy_script = (SCRIPT_DIR / "run_strategy.py").resolve()
    export_script = (SCRIPT_DIR / "export_trips_json.py").resolve()
    python_exec = sys.executable

    if not args.skip_simulation:
        for sid in strategy_ids:
            cmd = [
                python_exec,
                str(run_strategy_script),
                "--commands-json",
                str(commands_json),
                "--strategy-id",
                sid,
            ]
            if args.force_local:
                cmd.append("--force-local")
            if args.sumo_binary:
                cmd.extend(["--sumo-binary", args.sumo_binary])
            if args.begin is not None:
                cmd.extend(["--begin", str(args.begin)])
            if args.end is not None:
                cmd.extend(["--end", str(args.end)])
            _run(cmd)

    export_cmd = [
        python_exec,
        str(export_script),
        "--commands-json",
        str(commands_json),
        "--output",
        str(json_dir / "trips.json"),
        "--lanes-output",
        str(json_dir / "lanes.json"),
        "--signals-output",
        str(json_dir / "signals.json"),
    ]
    if args.no_validation:
        export_cmd.append("--no-validation")
    if args.no_geo_alignment:
        export_cmd.append("--no-geo-alignment")
    if args.geo_ref_json is not None:
        export_cmd.extend(["--geo-ref-json", str(args.geo_ref_json.expanduser().resolve())])
    if args.geo_ref_junction_id:
        export_cmd.extend(["--geo-ref-junction-id", args.geo_ref_junction_id])
    if args.geo_ref_lat is not None:
        export_cmd.extend(["--geo-ref-lat", str(args.geo_ref_lat)])
    if args.geo_ref_lon is not None:
        export_cmd.extend(["--geo-ref-lon", str(args.geo_ref_lon)])
    _run(export_cmd)

    print("")
    print("Done.")
    print(f"- strategies: {len(strategy_ids)}")
    print(f"- trips:   {json_dir / 'trips.json'}")
    print(f"- lanes:   {json_dir / 'lanes.json'}")
    print(f"- signals: {json_dir / 'signals.json'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
