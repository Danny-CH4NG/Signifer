"use client";

import { PathLayer, ScatterplotLayer } from "@deck.gl/layers";
import type { PathLayerProps } from "@deck.gl/layers";
import { TripsLayer } from "@deck.gl/geo-layers";
import { PathStyleExtension } from "@deck.gl/extensions";
import type { PathStyleExtensionProps } from "@deck.gl/extensions";
import { MapboxOverlay } from "@deck.gl/mapbox";
import type { Layer } from "@deck.gl/core";
import { useEffect, useMemo, useRef } from "react";
import Map, { useControl, type MapRef } from "react-map-gl/mapbox";

import type { LaneRecord } from "@/lib/lanes";
import {
  colorForSignalState,
  colorForTlsLinkChar,
  resolveSignalStatesAtTime,
  type StrategySignals,
  type TlsLinkMap,
} from "@/lib/signals";
import type { TripRecord } from "@/lib/trips";
import { lightenTrailRgb, positionAtTime } from "@/lib/trips";

import "mapbox-gl/dist/mapbox-gl.css";

const DEFAULT_VIEW = {
  longitude: 121.5654,
  latitude: 25.033,
  zoom: 16,
  pitch: 62,
  bearing: -18,
};

function DeckGLOverlay({ layers }: { layers: Layer[] }) {
  const overlay = useControl<MapboxOverlay>(
    () =>
      new MapboxOverlay({
        interleaved: true,
        layers: [],
      }),
  );
  overlay.setProps({ layers });
  return null;
}

export type MapSceneProps = {
  className?: string;
  /** 篩選後、已限制數量的軌跡 */
  trips: TripRecord[];
  /** 與 `timestamps` 同單位（秒） */
  currentTime: number;
  /** TripsLayer 尾跡長度（秒） */
  trailLength?: number;
  /** 是否繪製完整路徑（半透明 PathLayer） */
  showFullPath?: boolean;
  /** 有值時在資料變更後 fit 地圖範圍 */
  fitBounds?: [[number, number], [number, number]] | null;
  /** 車道中心線（由 `export_lanes_json.py` 產生）；無則不畫 */
  lanes?: LaneRecord[];
  /** 目前策略的號誌（合併後 `signals.json` 中的一筆） */
  strategySignals?: StrategySignals | null;
  /** `signals.json` meta：linkIndex → 進入車道，對應 TraCI 燈態字串 */
  tlsLinkMap?: TlsLinkMap | null;
};

/**
 * Mapbox 3D 底圖 + Deck.gl MapboxOverlay：TripsLayer 動畫車流 + 可選完整軌跡。
 */
export function MapScene({
  className,
  trips,
  currentTime,
  trailLength = 32,
  showFullPath = true,
  fitBounds,
  lanes = [],
  strategySignals = null,
  tlsLinkMap = null,
}: MapSceneProps) {
  const token = process.env.NEXT_PUBLIC_MAPBOX_ACCESS_TOKEN;
  const mapRef = useRef<MapRef>(null);

  const laneDashExtension = useMemo(
    () => new PathStyleExtension({ dash: true, highPrecisionDash: false }),
    [],
  );

  type SignalMarker = { signalId: string; position: [number, number]; state: string };

  const signalMarkers = useMemo<SignalMarker[]>(() => {
    const locs = strategySignals?.signalLocations;
    if (!locs?.length) return [];
    const states = resolveSignalStatesAtTime(strategySignals?.timeline, currentTime);
    return locs.map((loc) => ({
      signalId: loc.signalId,
      position: loc.position,
      state: states.get(loc.signalId)?.state ?? "",
    }));
  }, [strategySignals, currentTime]);

  type TlsFillRow = { path: [number, number][]; color: [number, number, number, number]; key: string };

  const tlsLaneFillRows = useMemo<TlsFillRow[]>(() => {
    if (!tlsLinkMap || !lanes.length || !strategySignals) return [];
    const pathByLane = new globalThis.Map<string, [number, number][]>();
    for (const lane of lanes) {
      pathByLane.set(lane.laneId, lane.path);
    }
    const states = resolveSignalStatesAtTime(strategySignals.timeline, currentTime);
    const rows: TlsFillRow[] = [];
    const softenAlpha = (base: [number, number, number, number]): [number, number, number, number] => {
      return [base[0], base[1], base[2], Math.round(base[3] * 0.72)];
    };
    for (const [signalId, links] of Object.entries(tlsLinkMap)) {
      const stateStr = states.get(signalId)?.state ?? "";
      for (const link of links) {
        const path = pathByLane.get(link.laneId);
        if (!path?.length) continue;
        const ch = link.linkIndex < stateStr.length ? stateStr[link.linkIndex] : "";
        rows.push({
          path,
          color: softenAlpha(colorForTlsLinkChar(ch)),
          key: `${signalId}-${link.linkIndex}-${link.laneId}`,
        });
      }
    }
    return rows;
  }, [tlsLinkMap, lanes, strategySignals, currentTime]);

  const layers = useMemo<Layer[]>(() => {
    const stack: Layer[] = [];

    if (tlsLaneFillRows.length > 0) {
      stack.push(
        new PathLayer({
          id: "tls-lane-signal-fill",
          data: tlsLaneFillRows,
          pickable: false,
          widthUnits: "meters",
          widthScale: 1,
          widthMinPixels: 3.9,
          widthMaxPixels: 21,
          getWidth: 3.2,
          capRounded: false,
          jointRounded: false,
          opacity: 1,
          getPath: (d: TlsFillRow) => d.path,
          getColor: (d: TlsFillRow) => d.color,
          updateTriggers: {
            getColor: [currentTime, tlsLaneFillRows],
            getPath: [tlsLaneFillRows],
          },
        }),
      );
    }

    if (lanes.length > 0) {
      const laneProps = {
        id: "lane-centerlines",
        data: lanes,
        pickable: false,
        widthUnits: "pixels" as const,
        widthMinPixels: 1,
        widthMaxPixels: 1.5,
        capRounded: true,
        jointRounded: true,
        opacity: 0.3,
        getPath: (d: LaneRecord) => d.path,
        getColor: [200, 220, 255, 95] as [number, number, number, number],
        extensions: [laneDashExtension],
        getDashArray: [3.2, 2.8] as [number, number],
        updateTriggers: { getPath: [lanes] },
      } satisfies PathLayerProps<LaneRecord> & PathStyleExtensionProps<LaneRecord>;
      stack.push(new PathLayer<LaneRecord>(laneProps));
    }

    if (!trips.length) {
      if (signalMarkers.length > 0 && tlsLaneFillRows.length === 0) {
        stack.push(
          new ScatterplotLayer<SignalMarker>({
            id: "traffic-signals",
            data: signalMarkers,
            pickable: false,
            radiusUnits: "meters",
            radiusScale: 1,
            radiusMinPixels: 5,
            radiusMaxPixels: 14,
            stroked: true,
            filled: true,
            billboard: true,
            lineWidthUnits: "pixels",
            lineWidthMinPixels: 1,
            opacity: 0.92,
            getPosition: (d) => d.position,
            getRadius: 3.2,
            getFillColor: (d) => colorForSignalState(d.state),
            getLineColor: [255, 255, 255, 210] as [number, number, number, number],
            updateTriggers: {
              getFillColor: [currentTime, signalMarkers],
              getPosition: [signalMarkers],
            },
          }),
        );
      }
      return stack;
    }

    type VehicleHead = { vehicleId: string; position: [number, number] };
    const vehicleHeads: VehicleHead[] = [];
    for (const trip of trips) {
      const p = positionAtTime(trip, currentTime);
      if (p) vehicleHeads.push({ vehicleId: trip.vehicleId, position: p });
    }

    const pathLayer = showFullPath
      ? new PathLayer<TripRecord>({
          id: "trips-full-path",
          data: trips,
          pickable: false,
          widthUnits: "pixels",
          widthMinPixels: 1,
          widthMaxPixels: 1.5,
          capRounded: true,
          jointRounded: true,
          miterLimit: 3,
          opacity: 0.09,
          getPath: (d) => d.path,
          getColor: (d) => lightenTrailRgb(d.vehicleId, 38, 0.5),
          updateTriggers: {
            getPath: [trips],
            getColor: [trips],
          },
        })
      : null;

    const glowLayer = new TripsLayer<TripRecord>({
      id: "trips-glow",
      data: trips,
      pickable: false,
      fadeTrail: true,
      trailLength: trailLength * 1.06,
      currentTime,
      widthUnits: "pixels",
      widthMinPixels: 2.5,
      widthMaxPixels: 7,
      capRounded: true,
      jointRounded: true,
      miterLimit: 3,
      opacity: 0.16,
      getPath: (d) => d.path,
      getTimestamps: (d) => d.timestamps,
      getColor: (d) => lightenTrailRgb(d.vehicleId, 48, 0.48),
      updateTriggers: {
        getPath: [trips],
        getTimestamps: [trips],
        getColor: [trips],
      },
    });

    const tripsLayer = new TripsLayer<TripRecord>({
      id: "trips-animated",
      data: trips,
      pickable: false,
      fadeTrail: true,
      trailLength,
      currentTime,
      widthUnits: "pixels",
      widthMinPixels: 1.5,
      widthMaxPixels: 4.5,
      capRounded: true,
      jointRounded: true,
      miterLimit: 3,
      opacity: 0.55,
      getPath: (d) => d.path,
      getTimestamps: (d) => d.timestamps,
      getColor: (d) => lightenTrailRgb(d.vehicleId, 200, 0.38),
      updateTriggers: {
        getPath: [trips],
        getTimestamps: [trips],
        getColor: [trips],
      },
    });

    const headLayer = new ScatterplotLayer<VehicleHead>({
      id: "vehicle-heads",
      data: vehicleHeads,
      pickable: false,
      radiusUnits: "pixels",
      radiusMinPixels: 4,
      radiusMaxPixels: 6.5,
      stroked: true,
      filled: true,
      billboard: true,
      lineWidthUnits: "pixels",
      lineWidthMinPixels: 1.25,
      lineWidthMaxPixels: 2,
      opacity: 1,
      getPosition: (d) => d.position,
      getRadius: 5,
      getFillColor: (d) => {
        const [r, g, b] = lightenTrailRgb(d.vehicleId, 255, 0.2);
        return [r, g, b, 255] as [number, number, number, number];
      },
      getLineColor: [248, 255, 255, 235] as [number, number, number, number],
      updateTriggers: {
        getPosition: [currentTime, trips],
        getFillColor: [trips],
      },
    });

    const overlayLayers: Layer[] = [];
    if (pathLayer) overlayLayers.push(pathLayer);
    overlayLayers.push(glowLayer, tripsLayer, headLayer);

    if (signalMarkers.length > 0 && tlsLaneFillRows.length === 0) {
      overlayLayers.push(
        new ScatterplotLayer<SignalMarker>({
          id: "traffic-signals",
          data: signalMarkers,
          pickable: false,
          radiusUnits: "meters",
          radiusScale: 1,
          radiusMinPixels: 5,
          radiusMaxPixels: 14,
          stroked: true,
          filled: true,
          billboard: true,
          lineWidthUnits: "pixels",
          lineWidthMinPixels: 1,
          opacity: 0.92,
          getPosition: (d) => d.position,
          getRadius: 3.2,
          getFillColor: (d) => colorForSignalState(d.state),
          getLineColor: [255, 255, 255, 210] as [number, number, number, number],
          updateTriggers: {
            getFillColor: [currentTime, signalMarkers],
            getPosition: [signalMarkers],
          },
        }),
      );
    }

    stack.push(...overlayLayers);
    return stack;
  }, [
    trips,
    currentTime,
    trailLength,
    showFullPath,
    lanes,
    laneDashExtension,
    signalMarkers,
    tlsLaneFillRows,
  ]);

  useEffect(() => {
    if (!fitBounds) return;
    const map = mapRef.current?.getMap();
    if (!map) return;
    try {
      map.fitBounds(fitBounds, {
        padding: { top: 96, bottom: 168, left: 56, right: 340 },
        duration: 900,
        maxZoom: 19,
      });
    } catch {
      // ignore
    }
  }, [fitBounds]);

  if (!token) {
    return (
      <div
        className={
          className ??
          "flex h-full w-full items-center justify-center bg-[#020408] px-6 text-center text-sm text-white/70"
        }
      >
        <p>
          請在 <code className="rounded bg-white/10 px-1.5 py-0.5 font-mono text-[#c3f5ff]">web/.env.local</code>{" "}
          設定{" "}
          <code className="rounded bg-white/10 px-1.5 py-0.5 font-mono text-[#c3f5ff]">
            NEXT_PUBLIC_MAPBOX_ACCESS_TOKEN
          </code>
        </p>
      </div>
    );
  }

  return (
    <div className={className ?? "relative h-full w-full"}>
      <Map
        ref={mapRef}
        mapboxAccessToken={token}
        initialViewState={DEFAULT_VIEW}
        style={{ width: "100%", height: "100%" }}
        mapStyle="mapbox://styles/mapbox/standard"
        reuseMaps
        onLoad={(e) => {
          const map = e.target;
          try {
            map.setConfigProperty("basemap", "lightPreset", "night");
            map.setConfigProperty("basemap", "showPointOfInterestLabels", false);
          } catch {
            // 舊版 style 可能不支援 config：略過
          }
        }}
      >
        <DeckGLOverlay layers={layers} />
      </Map>
    </div>
  );
}
