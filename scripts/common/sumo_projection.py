"""SUMO network plane coordinates to WGS84 lon/lat using pyproj."""

from __future__ import annotations

import math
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


def haversine_meters(lon1: float, lat1: float, lon2: float, lat2: float) -> float:
    """Great-circle distance between two WGS84 points in meters."""
    r = 6371000.0
    p1 = math.radians(lat1)
    p2 = math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlmb = math.radians(lon2 - lon1)
    a = math.sin(dphi / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dlmb / 2) ** 2
    return 2 * r * math.asin(min(1.0, math.sqrt(a)))


def parse_junction_xy(net_file: Path | str, junction_id: str) -> tuple[float, float] | None:
    """Return SUMO (x, y) for a ``<junction id=...>`` or None if missing."""
    path = Path(net_file)
    root = ET.parse(path).getroot()
    for j in root.findall("junction"):
        if j.get("id") == junction_id:
            try:
                return float(j.get("x", "0")), float(j.get("y", "0"))
            except (TypeError, ValueError):
                return None
    return None


def first_traffic_light_junction_id(net_file: Path | str) -> str | None:
    """First junction with ``type=\"traffic_light\"``."""
    path = Path(net_file)
    root = ET.parse(path).getroot()
    for j in root.findall("junction"):
        if j.get("type") == "traffic_light" and j.get("id"):
            return str(j.get("id"))
    return None


def junction_wgs84(net_file: Path | str, junction_id: str) -> tuple[float, float] | None:
    """Project a junction center from SUMO coordinates to WGS84 (lon, lat)."""
    xy = parse_junction_xy(net_file, junction_id)
    if xy is None:
        return None
    loc = parse_net_location(net_file)
    return local_xy_to_lon_lat(
        xy[0],
        xy[1],
        loc.net_offset_x,
        loc.net_offset_y,
        loc.proj_parameter,
    )


def lon_lat_shift_for_anchor(
    projected_lon: float,
    projected_lat: float,
    reference_lon: float,
    reference_lat: float,
) -> tuple[float, float, float]:
    """
    Return (delta_lon, delta_lat, error_meters_before) so that
    (projected_lon + delta_lon, projected_lat + delta_lat) == reference (approximately).
    """
    err_m = haversine_meters(projected_lon, projected_lat, reference_lon, reference_lat)
    return reference_lon - projected_lon, reference_lat - projected_lat, err_m


def apply_lon_lat_shift_to_path(path: list[list[float]], delta_lon: float, delta_lat: float) -> None:
    """In-place shift for deck.gl paths ``[[lng, lat], ...]``."""
    for p in path:
        if len(p) >= 2:
            p[0] = float(p[0]) + delta_lon
            p[1] = float(p[1]) + delta_lat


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
