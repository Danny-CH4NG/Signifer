/**
 * Types and helpers for `public/trips.json` (see scripts/3_traci_executor/export_trips_json.py).
 */

export type TripRecord = {
  strategyId: string;
  vehicleId: string;
  path: [number, number][];
  timestamps: number[];
};

export type TripsMeta = {
  crs?: string;
  timeUnit?: string;
  netFile?: string;
  commandsJson?: string;
  fcdSources?: { strategyId: string; path: string }[];
  projParameter?: string;
  netOffset?: [number, number];
  /** 與 `export_trips_json` 地理對齊（junction anchor）相關 metadata */
  geoAlignment?: Record<string, unknown>;
};

export type TripsDocument = {
  meta?: TripsMeta;
  trips: TripRecord[];
  validation?: unknown;
};

/** 策略 id 與 `trips.json` / `meta.fcdSources[].strategyId` 一致（動態字串）。 */
export type StrategyId = string;

export type StrategyOption = {
  id: string;
  /** 短標籤（來自 fcdSources 順序與 strategyId） */
  label: string;
};

/** 由 strategyId 產生短標籤：去掉 `strategy_<n>_` 前綴後把底線改成空白；過長則顯示 S1、S2… */
export function shortStrategyLabel(strategyId: string, index: number): string {
  const tail = strategyId.replace(/^strategy_\d+_/, "");
  const readable = tail.replace(/_/g, " ").trim();
  if (readable.length > 0 && readable.length <= 18) return readable;
  if (strategyId.length <= 20) return strategyId;
  return `S${index + 1}`;
}

/**
 * 優先使用 `meta.fcdSources` 的順序與 id；若無則從 `trips` 依出現順序去重。
 */
export function resolveStrategyOptions(meta: TripsMeta | undefined, trips: TripRecord[]): StrategyOption[] {
  const fromMeta = meta?.fcdSources;
  if (fromMeta?.length) {
    return fromMeta.map((s, i) => ({
      id: s.strategyId,
      label: shortStrategyLabel(s.strategyId, i),
    }));
  }
  const seen = new Set<string>();
  const order: string[] = [];
  for (const t of trips) {
    if (!seen.has(t.strategyId)) {
      seen.add(t.strategyId);
      order.push(t.strategyId);
    }
  }
  return order.map((id, i) => ({ id, label: shortStrategyLabel(id, i) }));
}

export function tripsJsonUrl(): string {
  return process.env.NEXT_PUBLIC_TRIPS_URL?.trim() || "/trips.json";
}

/** 0 = no cap (use all trips after strategy filter). */
export function getMaxTripsCap(): number {
  const raw = process.env.NEXT_PUBLIC_TRIPS_MAX_VEHICLES?.trim();
  if (!raw) return 0;
  const n = Number.parseInt(raw, 10);
  return Number.isFinite(n) && n > 0 ? n : 0;
}

export async function fetchTripsDocument(url: string): Promise<TripsDocument> {
  const res = await fetch(url);
  if (!res.ok) {
    throw new Error(`無法載入軌跡資料 (${res.status}): ${url}`);
  }
  return res.json() as Promise<TripsDocument>;
}

export function filterTripsByStrategy(trips: TripRecord[], strategyId: string): TripRecord[] {
  return trips.filter((t) => t.strategyId === strategyId);
}

export function limitTrips(trips: TripRecord[], max: number): TripRecord[] {
  if (max <= 0 || trips.length <= max) return trips;
  return trips.slice(0, max);
}

export function computeTimeRange(trips: TripRecord[]): { min: number; max: number } {
  let minT = Infinity;
  let maxT = -Infinity;
  for (const trip of trips) {
    const ts = trip.timestamps;
    if (!ts.length) continue;
    const a = ts[0];
    const b = ts[ts.length - 1];
    if (a < minT) minT = a;
    if (b > maxT) maxT = b;
  }
  if (!Number.isFinite(minT) || !Number.isFinite(maxT)) {
    return { min: 0, max: 1 };
  }
  return { min: minT, max: maxT };
}

/** Mapbox / deck.gl fitBounds: [[west, south], [east, north]] */
export function computeLngLatBounds(
  trips: TripRecord[],
): [[number, number], [number, number]] | null {
  let minLng = Infinity;
  let minLat = Infinity;
  let maxLng = -Infinity;
  let maxLat = -Infinity;
  for (const trip of trips) {
    for (const p of trip.path) {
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

/** Stable RGBA per vehicle (cyan / mint palette aligned with HUD). */
const VEHICLE_RGB: [number, number, number][] = [
  [0, 229, 255],
  [195, 245, 255],
  [0, 229, 255],
  [121, 255, 209],
  [0, 197, 255],
  [79, 255, 91],
];

export function colorForVehicleId(vehicleId: string, alpha = 255): [number, number, number, number] {
  let h = 2166136261;
  for (let i = 0; i < vehicleId.length; i++) {
    h ^= vehicleId.charCodeAt(i);
    h = Math.imul(h, 16777619);
  }
  const idx = (h >>> 0) % VEHICLE_RGB.length;
  const [r, g, b] = VEHICLE_RGB[idx]!;
  return [r, g, b, alpha];
}

/** 線條用：提高亮度、降低厚重感（偏淺青白） */
export function lightenTrailRgb(
  vehicleId: string,
  alpha: number,
  mix = 0.42,
): [number, number, number, number] {
  const [r, g, b] = colorForVehicleId(vehicleId, 255);
  const lr = Math.round(r + (255 - r) * mix);
  const lg = Math.round(g + (255 - g) * mix);
  const lb = Math.round(b + (255 - b) * mix);
  return [lr, lg, lb, alpha];
}

/**
 * 依模擬時間在 path 上線性內插車輛位置（與 TripsLayer 的 currentTime 對齊）。
 * 若時間不在該趟次區間內則回傳 null（不顯示車頭點）。
 */
export function positionAtTime(trip: TripRecord, timeSeconds: number): [number, number] | null {
  const { path, timestamps } = trip;
  const n = Math.min(path.length, timestamps.length);
  if (n < 2) return null;
  const t0 = timestamps[0]!;
  const t1 = timestamps[n - 1]!;
  if (timeSeconds < t0 || timeSeconds > t1) return null;

  for (let i = 0; i < n - 1; i++) {
    const a = timestamps[i]!;
    const b = timestamps[i + 1]!;
    if (timeSeconds >= a && timeSeconds <= b) {
      const u = b === a ? 0 : (timeSeconds - a) / (b - a);
      const p0 = path[i]!;
      const p1 = path[i + 1]!;
      return [p0[0] + u * (p1[0] - p0[0]), p0[1] + u * (p1[1] - p0[1])];
    }
  }
  return null;
}
