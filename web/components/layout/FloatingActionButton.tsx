type FloatingActionButtonProps = {
  strategyHubOpen: boolean;
  onToggleStrategyHub: () => void;
};

export function FloatingActionButton({
  strategyHubOpen,
  onToggleStrategyHub,
}: FloatingActionButtonProps) {
  return (
    <button
      type="button"
      onClick={onToggleStrategyHub}
      className="fixed bottom-6 right-6 z-50 flex h-14 w-14 items-center justify-center rounded-2xl bg-[#2ff801] text-[#053900] shadow-2xl shadow-green-900/30 transition-all hover:translate-y-[-4px]"
      aria-label={strategyHubOpen ? "關閉 Strategy Hub" : "開啟 Strategy Hub"}
      aria-expanded={strategyHubOpen}
    >
      <span className="material-symbols-outlined text-2xl" style={{ fontVariationSettings: "'FILL' 1" }}>
        psychology
      </span>
    </button>
  );
}
