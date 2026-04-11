export type LaneRecord = {
  laneId: string;
  path: [number, number][];
};

export type LanesDocument = {
  meta?: {
    crs?: string;
    netFile?: string;
    commandsJson?: string;
    geoAlignment?: Record<string, unknown>;
  };
  lanes: LaneRecord[];
};

export function lanesJsonUrl(): string {
  return process.env.NEXT_PUBLIC_LANES_URL?.trim() || "/lanes.json";
}

/** 若檔案不存在或非 200，回傳 null（不阻擋主畫面） */
export async function fetchLanesDocument(url: string): Promise<LanesDocument | null> {
  try {
    const res = await fetch(url);
    if (!res.ok) return null;
    return res.json() as Promise<LanesDocument>;
  } catch {
    return null;
  }
}

/** 僅有車道線而無軌跡時，供地圖 fitBounds 使用 */
export function computeLngLatBoundsFromLanes(lanes: LaneRecord[]): [[number, number], [number, number]] | null {
  let minLng = Infinity;
  let minLat = Infinity;
  let maxLng = -Infinity;
  let maxLat = -Infinity;
  for (const lane of lanes) {
    for (const p of lane.path) {
      const lng = p[0];
      const lat = p[1];
      if (lng < minLng) minLng = lng;
      if (lat < minLat) minLat = lat;
      if (lng > maxLng) maxLng = lng;
      if (lat > maxLat) maxLat = lat;
    }
  }
  if (!Number.isFinite(minLng)) return null;
  return [
    [minLng, minLat],
    [maxLng, maxLat],
  ];
}
