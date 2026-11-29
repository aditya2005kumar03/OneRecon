export function Logo({ dark = true }: { dark?: boolean }) {
  return (
    <div className="flex items-center gap-2.5">
      <svg viewBox="0 0 32 32" className="size-8 shrink-0" aria-hidden>
        <rect width="32" height="32" rx="7" fill={dark ? "#1c3560" : "#14284B"} />
        <rect x="7" y="9" width="18" height="3.2" rx="1.6" fill="#2BC4AE" />
        <rect x="7" y="14.4" width="18" height="3.2" rx="1.6" fill="#2BC4AE" />
        <rect x="7" y="19.8" width="11" height="3.2" rx="1.6" fill="#C9A227" />
      </svg>
      <span className={dark ? "text-lg font-semibold tracking-tight text-navy-fg" : "text-lg font-semibold tracking-tight text-fg"}>OneRecon</span>
    </div>
  );
}
