"use client";

import dynamic from "next/dynamic";
import { useCallback, useEffect, useMemo, useState } from "react";

import { FloatingActionButton } from "@/components/layout/FloatingActionButton";
import { MapDecorativeOverlay } from "@/components/layout/MapDecorativeOverlay";
import { StrategyHub } from "@/components/layout/StrategyHub";
import { TimelineControls, type PlaybackRate } from "@/components/layout/TimelineControls";
import { TopBar } from "@/components/layout/TopBar";
import {
  computeLngLatBoundsFromLanes,
  fetchLanesDocument,
  type LanesDocument,
  lanesJsonUrl,
} from "@/lib/lanes";
import {
  fetchSignalsDocument,
  findStrategySignals,
  type SignalsDocument,
  signalsJsonUrl,
} from "@/lib/signals";
import {
  type TripsDocument,
  computeLngLatBounds,
  computeTimeRange,
  fetchTripsDocument,
  filterTripsByStrategy,
  getMaxTripsCap,
  limitTrips,
  resolveStrategyOptions,
  tripsJsonUrl,
} from "@/lib/trips";

const MapScene = dynamic(() => import("@/components/map/MapScene").then((m) => m.MapScene), {
  ssr: false,
  loading: () => <div className="absolute inset-0 bg-[#020408]" />,
});

export function HomeView() {
  const [strategyHubOpen, setStrategyHubOpen] = useState(true);
  const [tripsDoc, setTripsDoc] = useState<TripsDocument | null>(null);
  const [lanesDoc, setLanesDoc] = useState<LanesDocument | null>(null);
  const [signalsDoc, setSignalsDoc] = useState<SignalsDocument | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [tripsLoading, setTripsLoading] = useState(true);

  const [selectedStrategyId, setSelectedStrategyId] = useState<string>("");
  const [currentTime, setCurrentTime] = useState(0);
  const [isPlaying, setIsPlaying] = useState(false);
  const [playbackRate, setPlaybackRate] = useState<PlaybackRate>(1);
  const [showFullPath, setShowFullPath] = useState(true);

  useEffect(() => {
    let cancelled = false;
    fetchTripsDocument(tripsJsonUrl())
      .then((doc) => {
        if (!cancelled) {
          setTripsDoc(doc);
          setLoadError(null);
        }
      })
      .catch((e: unknown) => {
        if (!cancelled) {
          setLoadError(e instanceof Error ? e.message : String(e));
        }
      })
      .finally(() => {
        if (!cancelled) setTripsLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, []);

  useEffect(() => {
    let cancelled = false;
    fetchLanesDocument(lanesJsonUrl()).then((doc) => {
      if (!cancelled) setLanesDoc(doc);
    });
    return () => {
      cancelled = true;
    };
  }, []);

  useEffect(() => {
    let cancelled = false;
    fetchSignalsDocument(signalsJsonUrl()).then((doc) => {
      if (!cancelled) setSignalsDoc(doc);
    });
    return () => {
      cancelled = true;
    };
  }, []);

  const strategyOptions = useMemo(
    () => resolveStrategyOptions(tripsDoc?.meta, tripsDoc?.trips ?? []),
    [tripsDoc],
  );

  useEffect(() => {
    if (!strategyOptions.length) return;
    queueMicrotask(() => {
      setSelectedStrategyId((cur) => {
        if (cur && strategyOptions.some((o) => o.id === cur)) return cur;
        return strategyOptions[0]!.id;
      });
    });
  }, [strategyOptions]);

  const activeTrips = useMemo(() => {
    if (!tripsDoc?.trips?.length || !selectedStrategyId) return [];
    const filtered = filterTripsByStrategy(tripsDoc.trips, selectedStrategyId);
    return limitTrips(filtered, getMaxTripsCap());
  }, [tripsDoc, selectedStrategyId]);

  const strategySignals = useMemo(
    () => findStrategySignals(signalsDoc, selectedStrategyId),
    [signalsDoc, selectedStrategyId],
  );

  const { min: timeMin, max: timeMax } = useMemo(() => computeTimeRange(activeTrips), [activeTrips]);

  const bounds = useMemo(() => {
    const fromTrips = computeLngLatBounds(activeTrips);
    if (fromTrips) return fromTrips;
    return computeLngLatBoundsFromLanes(lanesDoc?.lanes ?? []);
  }, [activeTrips, lanesDoc]);

  /** 資料載入完成或切換策略時，對齊時間軸起點（以 microtask 避免 react-hooks/set-state-in-effect） */
  useEffect(() => {
    if (!tripsDoc || activeTrips.length === 0) return;
    const { min } = computeTimeRange(activeTrips);
    queueMicrotask(() => {
      setCurrentTime(min);
    });
  }, [selectedStrategyId, tripsDoc, activeTrips]);

  useEffect(() => {
    if (!isPlaying || activeTrips.length === 0) return;
    let raf = 0;
    let last = performance.now();
    const tick = (now: number) => {
      const dt = ((now - last) / 1000) * playbackRate;
      last = now;
      setCurrentTime((t) => {
        const next = t + dt;
        if (next >= timeMax) return timeMin;
        return next;
      });
      raf = requestAnimationFrame(tick);
    };
    raf = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(raf);
  }, [isPlaying, playbackRate, timeMin, timeMax, activeTrips.length]);

  const toggleStrategyHub = useCallback(() => {
    setStrategyHubOpen((v) => !v);
  }, []);

  const onSeek = useCallback((t: number) => {
    setCurrentTime(Math.min(timeMax, Math.max(timeMin, t)));
  }, [timeMin, timeMax]);

  const timelineDisabled = tripsLoading || !!loadError || activeTrips.length === 0;

  return (
    <div className="relative h-screen w-screen overflow-hidden bg-[#050505] text-[#e5e2e1]">
      <div className="absolute inset-0 z-0">
        <MapScene
          className="h-full w-full"
          trips={activeTrips}
          currentTime={currentTime}
          trailLength={32}
          showFullPath={showFullPath}
          fitBounds={bounds}
          lanes={lanesDoc?.lanes ?? []}
          strategySignals={strategySignals}
          tlsLinkMap={signalsDoc?.meta?.tlsLinkMap}
        />
      </div>

      {tripsLoading && (
        <div className="pointer-events-none absolute inset-0 z-20 flex items-center justify-center bg-black/40 font-mono text-sm text-[#c3f5ff]/90">
          載入軌跡資料…
        </div>
      )}

      {loadError && (
        <div className="absolute bottom-28 left-1/2 z-30 max-w-lg -translate-x-1/2 rounded-xl border border-red-500/30 bg-red-950/80 px-4 py-3 text-center text-xs text-red-100">
          {loadError}
        </div>
      )}

      <MapDecorativeOverlay />

      <TopBar />

      <main className="relative z-10 mt-16 min-h-0 flex-1">
        <StrategyHub
          open={strategyHubOpen}
          strategyOptions={strategyOptions}
          selectedStrategyId={selectedStrategyId}
          onStrategyChange={setSelectedStrategyId}
        />
        <TimelineControls
          timeMin={timeMin}
          timeMax={timeMax}
          currentTime={currentTime}
          onSeek={onSeek}
          isPlaying={isPlaying}
          onTogglePlay={() => setIsPlaying((p) => !p)}
          playbackRate={playbackRate}
          onPlaybackRateChange={setPlaybackRate}
          showFullPath={showFullPath}
          onToggleFullPath={() => setShowFullPath((v) => !v)}
          disabled={timelineDisabled}
        />
        <FloatingActionButton strategyHubOpen={strategyHubOpen} onToggleStrategyHub={toggleStrategyHub} />
      </main>
    </div>
  );
}
