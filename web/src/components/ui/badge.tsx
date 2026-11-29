import type { ReactNode } from "react";
import { cn } from "@/lib/cn";

export type Tone = "neutral" | "teal" | "crimson" | "amber" | "indigo" | "gold" | "navy";

const tones: Record<Tone, string> = {
  neutral: "bg-slate-soft text-muted",
  teal: "bg-teal-soft text-teal",
  crimson: "bg-crimson-soft text-crimson",
  amber: "bg-amber-soft text-amber",
  indigo: "bg-indigo-soft text-indigo",
  gold: "bg-gold-soft text-gold",
  navy: "bg-navy text-navy-fg",
};

export function Badge({ tone = "neutral", children, className, title }: { tone?: Tone; children: ReactNode; className?: string; title?: string }) {
  return (
    <span title={title} className={cn("inline-flex h-[22px] items-center gap-1 whitespace-nowrap rounded px-1.5 text-xs font-medium", tones[tone], className)}>
      {children}
    </span>
  );
}
