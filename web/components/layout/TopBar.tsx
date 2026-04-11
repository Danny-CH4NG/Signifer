export function TopBar() {
  return (
    <header className="fixed top-0 z-50 flex h-16 w-full items-center justify-between border-b border-white/10 bg-[#131313]/60 px-6 shadow-[0_8px_32px_0_rgba(0,229,255,0.08)] backdrop-blur-xl">
      <div className="flex items-center gap-4">
        <h1 className="font-headline text-xl font-bold tracking-tighter text-[#c3f5ff]">SIGNIFER</h1>
        <div className="h-4 w-px bg-white/20" aria-hidden />
        <span className="font-headline text-xs uppercase tracking-widest text-[#c3f5ff]/80">
          MVP 演示
        </span>
      </div>
      <div className="flex items-center gap-6">
        <div className="flex flex-col items-end">
          <div className="flex gap-3 font-mono text-[10px] tracking-wider text-white/40">
            <span>Source: trips.json</span>
          </div>
        </div>
      </div>
    </header>
  );
}
