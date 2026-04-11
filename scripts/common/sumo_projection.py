"""SUMO network plane coordinates to WGS84 lon/lat using pyproj."""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
import xml.etree.ElementTree as ET

from pyproj import Transformer


@dataclass(frozen=True)
class SumoNetLocation:
    """Parsed `<location>` from a SUMO `net.xml`."""

    net_offset_x: float
    net_offset_y: float
    proj_parameter: str
    orig_boundary: str | None = None
    conv_boundary: str | None = None


def parse_net_location(net_file: Path | str) -> SumoNetLocation:
    """Read `<location>` attributes from a SUMO network file."""
    path = Path(net_file)
    root = ET.parse(path).getroot()
    location = root.find("location")
    if location is None:
        raise ValueError(f"{path} does not contain a <location> element")
    net_offset_raw = location.get("netOffset")
    if net_offset_raw is None:
        raise ValueError(f"{path} does not define netOffset")
    net_offset_x, net_offset_y = (float(v) for v in net_offset_raw.split(","))
    proj_parameter = location.get("projParameter", "") or ""
    if not proj_parameter.strip():
        raise ValueError(f"{path} does not define projParameter")
    return SumoNetLocation(
        net_offset_x=net_offset_x,
        net_offset_y=net_offset_y,
        proj_parameter=proj_parameter.strip(),
        orig_boundary=location.get("origBoundary"),
        conv_boundary=location.get("convBoundary"),
    )


@lru_cache(maxsize=32)
def _lonlat_transformer(proj_parameter: str) -> Transformer:
    """Build cached Transformer from projected CRS (SUMO proj string) to WGS84."""
    return Transformer.from_crs(proj_parameter, "EPSG:4326", always_xy=True)


def local_xy_to_lon_lat(
    local_x: float,
    local_y: float,
    net_offset_x: float,
    net_offset_y: float,
    proj_parameter: str,
) -> tuple[float, float]:
    """
    Convert SUMO network (x, y) to (longitude, latitude) in degrees.

    SUMO stores positions in a local metric plane; `<location>` gives netOffset
    and projParameter. Easting/northing in the projected CRS are:
      easting  = local_x - net_offset_x
      northing = local_y - net_offset_y
    """
    easting = local_x - net_offset_x
    northing = local_y - net_offset_y
    lon, lat = _lonlat_transformer(proj_parameter).transform(easting, northing)
    return float(lon), float(lat)


def net_file_to_lon_lat_fn(net_file: Path | str):
    """
    Return a callable ``(x, y) -> (lon, lat)`` bound to the given net's projection.
    """
    loc = parse_net_location(net_file)

    def convert(local_x: float, local_y: float) -> tuple[float, float]:
        return local_xy_to_lon_lat(
            local_x,
            local_y,
            loc.net_offset_x,
            loc.net_offset_y,
            loc.proj_parameter,
        )

    return convert
