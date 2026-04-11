/**
 * Merged `signals.json` from scripts/3_traci_executor/export_trips_json.py
 * (merges per-strategy `signals-<strategyId>.json` from run_strategy.py).
 */

export type SignalPhaseSnapshot = {
  phaseIndex: number;
  state: string;
};

export type SignalsTimelineEvent = {
  time: number;
  signals: Record<string, SignalPhaseSnapshot>;
};

export type SignalLocation = {
  signalId: string;
  position: [number, number];
};

export type StrategySignals = {
  strategyId: string;
  programs?: {
    before?: Record<string, unknown>;
    after?: Record<string, unknown>;
  };
  appliedAdjustments?: unknown[];
  signalLocations?: SignalLocation[];
  timeline?: SignalsTimelineEvent[];
};

/** 與 TraCI `getRedYellowGreenState` 字元順序一致：每個 link 對應一條進入車道 */
export type TlsIncomingLink = {
  linkIndex: number;
  laneId: string;
};

/** `signalId` -> 該號誌控制的 link 列表（由 net.xml 匯出） */
export type TlsLinkMap = Record<string, TlsIncomingLink[]>;

export type SignalsMeta = {
  crs?: string;
  timeUnit?: string;
  netFile?: string;
  commandsJson?: string;
  geoAlignment?: Record<string, unknown>;
  /** 用於將 RYG state 字元對應到 `lanes.json` 的車道折線 */
  tlsLinkMap?: TlsLinkMap;
};

export type SignalsDocument = {
  meta?: SignalsMeta;
  strategies: StrategySignals[];
};

export function signalsJsonUrl(): string {
  return process.env.NEXT_PUBLIC_SIGNALS_URL?.trim() || "/signals.json";
}

/** 若檔案不存在或非 200，回傳 null（不阻擋主畫面） */
export async function fetchSignalsDocument(url: string): Promise<SignalsDocument | null> {
  try {
    const res = await fetch(url);
    if (!res.ok) return null;
    return res.json() as Promise<SignalsDocument>;
  } catch {
    return null;
  }
}

export function findStrategySignals(doc: SignalsDocument | null, strategyId: string): StrategySignals | undefined {
  return doc?.strategies?.find((s) => s.strategyId === strategyId);
}

/**
 * 累積 timeline 至 `timeSeconds`（僅更新有出現在事件中的號誌）。
 */
export function resolveSignalStatesAtTime(
  timeline: SignalsTimelineEvent[] | undefined,
  timeSeconds: number,
): Map<string, SignalPhaseSnapshot> {
  const out = new globalThis.Map<string, SignalPhaseSnapshot>();
  if (!timeline?.length) return out;
  const sorted = [...timeline].sort((a, b) => a.time - b.time);
  for (const ev of sorted) {
    if (ev.time > timeSeconds) break;
    const sigs = ev.signals;
    if (!sigs) continue;
    for (const [sid, data] of Object.entries(sigs)) {
      out.set(sid, data);
    }
  }
  return out;
}

/** 依 SUMO RYG state 字串粗分色（整段字串可能很長） */
export function colorForSignalState(state: string): [number, number, number, number] {
  if (!state) return [180, 200, 220, 200];
  const head = state.slice(0, 48);
  if (/[Gg]/.test(head)) return [72, 255, 140, 235];
  if (/[yYoO]/.test(head)) return [255, 214, 96, 235];
  return [255, 96, 112, 235];
}

/**
 * 單一 link 字元（與 SUMO GUI 燈號一致）：寬車道底色用、略透明。
 * - g/G：可通行（綠）
 * - r/u：停止（紅）
 * - y/Y/o/O：黃／閃爍等
 */
export function colorForTlsLinkChar(c: string | undefined): [number, number, number, number] {
  if (!c) return [60, 70, 85, 70];
  switch (c) {
    case "G":
    case "g":
      return [25, 210, 110, 118];
    case "y":
    case "Y":
      return [255, 200, 55, 125];
    case "r":
    case "u":
      return [235, 45, 72, 125];
    case "o":
    case "O":
      return [255, 175, 45, 115];
    default:
      return [95, 105, 120, 85];
  }
}
