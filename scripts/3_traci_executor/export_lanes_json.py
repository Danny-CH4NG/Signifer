"""
Export SUMO net lane centerlines to lon/lat JSON for deck.gl PathLayer (no FCD parsing).

Uses the same projection as export_trips_json.py / trips.json.
Prefer ``export_trips_json.py --lanes-output ...`` when regenerating trips + lanes together.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

_SCRIPTS_DIR = Path(__file__).resolve().parent.parent
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

from common.sumo_projection import parse_net_location

_ETJ_DIR = Path(__file__).resolve().parent
if str(_ETJ_DIR) not in sys.path:
    sys.path.insert(0, str(_ETJ_DIR))

from export_trips_json import _load_lane_polylines_xy, _resolve_commands_paths, _write_lanes_json


def main() -> None:
    parser = argparse.ArgumentParser(description="Export lane polylines from SUMO net to deck.gl JSON.")
    parser.add_argument(
        "--commands-json",
        type=Path,
        required=True,
        help="commands.json (meta locates the network).",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=Path("lanes.json"),
        help="Output JSON path (default: ./lanes.json).",
    )
    args = parser.parse_args()

    _, net_file = _resolve_commands_paths(args.commands_json.resolve())
    loc = parse_net_location(net_file)
    lanes_xy = _load_lane_polylines_xy(net_file)
    _write_lanes_json(lanes_xy, net_file, loc, args.commands_json.resolve(), args.output)
    print(f"Wrote {len(lanes_xy)} lanes to {args.output}")


if __name__ == "__main__":
    main()
