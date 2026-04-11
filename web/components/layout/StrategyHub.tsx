"use client";

import type { StrategyOption } from "@/lib/trips";

type StrategyHubProps = {
  open?: boolean;
  strategyOptions: StrategyOption[];
  selectedStrategyId: string;
  onStrategyChange: (id: string) => void;
};

export function StrategyHub({
  open = true,
  strategyOptions,
  selectedStrategyId,
  onStrategyChange,
}: StrategyHubProps) {
  return (
    <aside
      className={`fixed right-4 top-20 bottom-24 z-40 flex w-80 flex-col rounded-2xl border border-white/5 bg-[#131313]/40 p-4 shadow-2xl shadow-cyan-900/20 backdrop-blur-2xl transition-transform duration-300 ease-out ${
        open
          ? "translate-x-0"
          : "pointer-events-none translate-x-[calc(100%+2rem)]"
      }`}
      aria-hidden={!open}
    >
      <div className="mb-6">
        <div className="mb-1 flex items-start justify-between">
          <h2 className="font-headline text-[10px] uppercase tracking-widest text-[#c3f5ff]">
            STRATEGY HUB
          </h2>
          <span className="rounded-full bg-[#2ff801]/20 px-2 py-0.5 text-[8px] font-bold text-[#79ff5b]">
            LIVE
          </span>
        </div>
        <p className="text-[10px] uppercase tracking-widest text-white/30">Digital Twin Optimization</p>
      </div>

      <div className="mb-6 flex flex-wrap gap-1 rounded-xl bg-[#0e0e0e] p-1">
        {strategyOptions.length === 0 ? (
          <div className="w-full py-3 text-center font-headline text-[10px] text-white/35">載入策略…</div>
        ) : (
          strategyOptions.map((opt) => {
            const active = opt.id === selectedStrategyId;
            return (
              <button
                key={opt.id}
                type="button"
                title={opt.id}
                onClick={() => onStrategyChange(opt.id)}
                className={`min-w-0 flex-1 rounded-lg px-1.5 py-2 font-headline text-[10px] uppercase tracking-widest transition-all ${
                  active ? "bg-[#c3f5ff]/10 text-[#c3f5ff]" : "text-white/30 transition-all hover:bg-white/5"
                }`}
              >
                <span className="block truncate">{opt.label}</span>
              </button>
            );
          })
        )}
      </div>

      <div className="space-y-4">
        <div className="rounded-xl border border-white/5 bg-[#1c1b1b] p-4 transition-all hover:translate-x-[-4px]">
          <div className="mb-2 flex items-start justify-between">
            <span className="material-symbols-outlined text-sm text-[#d7ffc5]">schedule</span>
            <span className="rounded bg-[#2ff801]/10 px-2 py-0.5 font-headline text-[10px] text-[#2ae500]">
              +15.4%
            </span>
          </div>
          <div className="mb-1 font-headline text-2xl font-bold text-white">
            42.8<span className="ml-1 text-xs font-normal opacity-50">s</span>
          </div>
          <div className="font-headline text-[10px] uppercase tracking-widest text-white/40">Average Delay</div>
        </div>

        <div className="rounded-xl border border-white/5 bg-[#1c1b1b] p-4 transition-all hover:translate-x-[-4px]">
          <div className="mb-2 flex items-start justify-between">
            <span className="material-symbols-outlined text-sm text-[#c3f5ff]">reorder</span>
            <span className="rounded bg-[#00e5ff]/10 px-2 py-0.5 font-headline text-[10px] text-[#00e5ff]">
              -8.2%
            </span>
          </div>
          <div className="mb-1 font-headline text-2xl font-bold text-white">
            112<span className="ml-1 text-xs font-normal opacity-50">m</span>
          </div>
          <div className="font-headline text-[10px] uppercase tracking-widest text-white/40">Queue Length</div>
        </div>

        <div className="rounded-xl border border-white/5 bg-[#1c1b1b] p-4">
          <div className="mb-4 font-headline text-[10px] uppercase tracking-widest text-white/40">
            Traffic Density
          </div>
          <div className="h-1 overflow-hidden rounded-full bg-white/10">
            <div className="glow-blue h-full w-[65%] rounded-full bg-[#c3f5ff]" />
          </div>
          <div className="mt-2 flex justify-between font-headline text-[9px] uppercase text-white/20">
            <span>Low</span>
            <span>High</span>
          </div>
        </div>
      </div>

      <div className="mt-auto pt-6">
        <button
          type="button"
          className="w-full rounded-xl bg-gradient-to-br from-[#c3f5ff] to-[#00e5ff] py-4 font-headline text-[11px] font-bold uppercase tracking-widest text-[#00363d] shadow-lg shadow-cyan-500/20 transition-transform active:scale-95"
        >
          Deploy Patch
        </button>
      </div>
    </aside>
  );
}
