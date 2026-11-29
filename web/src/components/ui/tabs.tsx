import * as T from "@radix-ui/react-tabs";
import type { ReactNode } from "react";
import { cn } from "@/lib/cn";

export const Tabs = T.Root;
export const TabsContent = T.Content;

export function TabsList({ children, className }: { children: ReactNode; className?: string }) {
  return <T.List className={cn("flex gap-1 overflow-x-auto border-b border-line", className)}>{children}</T.List>;
}

export function TabsTrigger({ value, children }: { value: string; children: ReactNode }) {
  return (
    <T.Trigger
      value={value}
      className="-mb-px whitespace-nowrap border-b-2 border-transparent px-3 py-2 text-sm text-muted hover:text-fg data-[state=active]:border-teal data-[state=active]:font-medium data-[state=active]:text-fg"
    >
      {children}
    </T.Trigger>
  );
}

/** Link-style tabs for route-driven navigation. */
export function SegmentTabs<T extends string>({ value, options, onChange, label }: {
  value: T; options: [T, ReactNode][]; onChange: (v: T) => void; label: string;
}) {
  return (
    <div role="tablist" aria-label={label} className="flex gap-1 overflow-x-auto border-b border-line">
      {options.map(([v, l]) => (
        <button
          key={v} role="tab" aria-selected={v === value} type="button" onClick={() => onChange(v)}
          className={cn("-mb-px whitespace-nowrap border-b-2 px-3 py-2 text-sm", v === value ? "border-teal font-medium text-fg" : "border-transparent text-muted hover:text-fg")}
        >
          {l}
        </button>
      ))}
    </div>
  );
}
