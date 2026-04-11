"use client";

import { useCallback, type ChangeEvent } from "react";

function formatSimHms(seconds: number): string {
  if (!Number.isFinite(seconds)) return "—";
  const s = Math.max(0, seconds);
  const whole = Math.floor(s);
  const h = Math.floor(whole / 3600);
  const m = Math.floor((whole % 3600) / 60);
  const sec = whole % 60;
  const frac = s - whole;
  return `${String(h).padStart(2, "0")}:${String(m).padStart(2, "0")}:${String(sec).padStart(2, "0")}.${Math.floor(frac * 10)}`;
}

export type PlaybackRate = 1 | 10 | 100;

export type TimelineControlsProps = {
  timeMin: number;
  timeMax: number;
  currentTime: number;
  onSeek: (time: number) => void;
  isPlaying: boolean;
  onTogglePlay: () => void;
  playbackRate: PlaybackRate;
  onPlaybackRateChange: (rate: PlaybackRate) => void;
  showFullPath: boolean;
  onToggleFullPath: () => void;
  disabled?: boolean;
};

export function TimelineControls({
  timeMin,
  timeMax,
  currentTime,
  onSeek,
  isPlaying,
  onTogglePlay,
  playbackRate,
  onPlaybackRateChange,
  showFullPath,
  onToggleFullPath,
  disabled,
}: TimelineControlsProps) {
  const span = Math.max(1e-6, timeMax - timeMin);
  const progress = Math.min(1, Math.max(0, (currentTime - timeMin) / span));

  const onRangeChange = useCallback(
    (e: ChangeEvent<HTMLInputElement>) => {
      const t = timeMin + Number.parseFloat(e.target.value) * span;
      onSeek(t);
    },
    [onSeek, span, timeMin],
  );

  return (
    <div className="fixed bottom-6 left-1/2 z-50 flex w-[800px] max-w-[90vw] -translate-x-1/2 flex-col gap-3 rounded-2xl border border-white/5 bg-[#131313]/80 px-6 py-3 shadow-[0_0_40px_rgba(0,229,255,0.15)] backdrop-blur-md">
      <div className="flex items-center gap-6">
        <div className="flex items-center gap-4">
          <button
            type="button"
            disabled={disabled}
            className="text-white/40 transition-all hover:text-[#c3f5ff] active:scale-90 disabled:opacity-30"
            aria-label="回到開始"
            onClick={() => onSeek(timeMin)}
          >
            <span className="material-symbols-outlined text-xl">fast_rewind</span>
          </button>
          <button
            type="button"
            disabled={disabled}
            className="flex h-10 w-10 items-center justify-center rounded-full bg-[#c3f5ff] text-[#00363d] shadow-lg shadow-[#c3f5ff]/20 transition-all active:scale-90 disabled:opacity-30"
            aria-label={isPlaying ? "暫停" : "播放"}
            onClick={onTogglePlay}
          >
            <span className="material-symbols-outlined text-2xl" style={{ fontVariationSettings: "'FILL' 1" }}>
              {isPlaying ? "pause" : "play_arrow"}
            </span>
          </button>
          <button
            type="button"
            disabled={disabled}
            className="text-white/40 transition-all hover:text-[#c3f5ff] active:scale-90 disabled:opacity-30"
            aria-label="跳到結束"
            onClick={() => onSeek(timeMax)}
          >
            <span className="material-symbols-outlined text-xl">fast_forward</span>
          </button>
        </div>

        <div className="flex min-w-0 flex-grow flex-col gap-1">
          <div className="flex justify-between font-headline text-[9px] uppercase tracking-tighter text-white/30">
            <span className="font-mono text-[#c3f5ff]/90">{formatSimHms(currentTime - timeMin)}</span>
            <span className="font-mono text-white/40">{formatSimHms(span)}</span>
          </div>
          <div className="relative">
            <input
              type="range"
              min={0}
              max={1}
              step={0.0001}
              value={progress}
              disabled={disabled}
              onChange={onRangeChange}
              className="h-1.5 w-full cursor-pointer appearance-none rounded-full bg-white/5 accent-[#c3f5ff] disabled:cursor-not-allowed disabled:opacity-40"
              aria-label="模擬時間軸"
            />
          </div>
        </div>

        <div className="flex items-center gap-1 rounded-full border border-white/5 bg-[#0e0e0e] p-1">
          {([1, 10, 100] as const).map((rate) => (
            <button
              key={rate}
              type="button"
              disabled={disabled}
              onClick={() => onPlaybackRateChange(rate)}
              className={`rounded-full px-3 py-1 font-headline text-[10px] transition-colors ${
                playbackRate === rate ? "bg-white/10 text-[#c3f5ff]" : "text-white/30 hover:text-white/60"
              }`}
            >
              {rate}x
            </button>
          ))}
        </div>
      </div>

      <div className="flex items-center justify-between border-t border-white/5 pt-2">
        <button
          type="button"
          disabled={disabled}
          onClick={onToggleFullPath}
          className={`font-headline text-[10px] uppercase tracking-widest transition-colors ${
            showFullPath ? "text-[#c3f5ff]" : "text-white/35 hover:text-white/60"
          }`}
        >
          {showFullPath ? "● 完整軌跡" : "○ 完整軌跡"}
        </button>
        <span className="font-mono text-[9px] text-white/25">模擬時間（秒）: {currentTime.toFixed(2)}</span>
      </div>
    </div>
  );
}
