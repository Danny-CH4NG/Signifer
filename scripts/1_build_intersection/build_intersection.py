import argparse
from pathlib import Path
import subprocess
import sys

from intersection_schema import SchemaError, load_intersection_config
from intersection_to_xml import write_plain_artifacts
from osm_patch_pipeline import (
    anchor_config_to_junction,
    apply_location_from_base,
    export_osm_base_network,
    patch_final_net_file,
    patch_plain_files,
    read_base_network_anchor,
    rebuild_plain_network,
    rebuild_patched_network,
    verify_collapsed_network,
    verify_final_network,
)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Build a SUMO single-intersection scenario from OSM + JSON patch data.")
    parser.add_argument(
        "--input-json",
        "--input",
        dest="input_json",
        required=True,
        help="Path to the intersection JSON file.",
    )
    parser.add_argument(
        "--osm-file",
        required=True,
        help="Path to the source OSM file.",
    )
    parser.add_argument(
        "--output-dir",
        required=True,
        help="Directory for generated SUMO artifacts.",
    )
    parser.add_argument(
        "--netconvert",
        default="netconvert",
        help="Path to the netconvert binary.",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    try:
        config = load_intersection_config(args.input_json)
    except (OSError, SchemaError, ValueError) as error:
        print(f"Failed to load intersection config: {error}", file=sys.stderr)
        return 1

    output_dir = Path(args.output_dir)
    osm_file = Path(args.osm_file)
    output_dir.mkdir(parents=True, exist_ok=True)
    network_model = str(config.metadata.get("network_model", "osm_patch"))

    try:
        if network_model == "collapsed_single_intersection":
            base_artifacts = export_osm_base_network(config, osm_file, output_dir, args.netconvert)
            anchor = read_base_network_anchor(base_artifacts.base_net_file, config.intersection.osm.junction_id)
            anchored_config = anchor_config_to_junction(config, anchor)
            final_artifacts = write_plain_artifacts(anchored_config, output_dir)
            rebuild_plain_network(final_artifacts, args.netconvert)
            apply_location_from_base(
                base_artifacts.base_net_file,
                final_artifacts.net_file,
                config.intersection.osm.junction_id,
                anchored_config.intersection.id,
            )
            verification = verify_collapsed_network(anchored_config, final_artifacts.net_file)
            artifacts = base_artifacts
            route_file = final_artifacts.route_file
            sumocfg_file = final_artifacts.sumocfg_file
            final_net_file = final_artifacts.net_file
        else:
            artifacts = export_osm_base_network(config, osm_file, output_dir, args.netconvert)
            patch_plain_files(config, artifacts)
            rebuild_patched_network(artifacts, args.netconvert)
            patch_final_net_file(config, artifacts)
            route_file = output_dir / f"{config.intersection.id}.rou.xml"
            sumocfg_file = output_dir / f"{config.intersection.id}.sumocfg"
            verification = verify_final_network(config, artifacts.final_net_file)
            final_net_file = artifacts.final_net_file
    except subprocess.CalledProcessError as error:
        print(f"netconvert failed with exit code {error.returncode}", file=sys.stderr)
        return error.returncode or 1
    except Exception as error:  # noqa: BLE001
        print(f"Build failed: {error}", file=sys.stderr)
        return 1

    print("Build completed successfully.")
    print(f"Base OSM net: {artifacts.base_net_file}")
    print(f"Patched net:  {final_net_file}")
    print(f"Routes:       {route_file}")
    print(f"Config:       {sumocfg_file}")
    for note in verification.notes:
        print(f"Verify:       {note}")
    if verification.origin_lon_lat is not None:
        print(
            "Origin lon/lat: "
            f"{verification.origin_lon_lat[0]:.7f}, {verification.origin_lon_lat[1]:.7f}"
        )
    if verification.junction_lon_lat is not None:
        print(
            "Junction lon/lat: "
            f"{verification.junction_lon_lat[0]:.7f}, {verification.junction_lon_lat[1]:.7f}"
        )
    if verification.center_error_m is not None:
        print(f"Center error:    {verification.center_error_m:.2f} m")
    print("Run with:")
    print(f"  sumo -c {sumocfg_file}")
    print(f"  sumo-gui -c {sumocfg_file}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
