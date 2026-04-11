/**
 * 疊在 Mapbox 之上的靜態漸層與淡網格（不含動態光軌）。
 */
export function MapDecorativeOverlay() {
  return (
    <div
      className="pointer-events-none absolute inset-0 z-[1] mt-16 overflow-hidden"
      aria-hidden
    >
      <div className="absolute inset-0 bg-gradient-to-b from-[#050505]/50 via-transparent to-[#050505]/70" />
      <div className="absolute inset-0 opacity-[0.45] [background:radial-gradient(circle_at_center,_transparent_0%,_#050505_100%)]" />

      <div
        className="absolute inset-0 opacity-[0.03]"
        style={{
          backgroundImage:
            "linear-gradient(#fff 1px, transparent 1px), linear-gradient(90deg, #fff 1px, transparent 1px)",
          backgroundSize: "100px 100px",
        }}
      />
    </div>
  );
}
