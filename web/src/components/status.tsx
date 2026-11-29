import { Badge, type Tone } from "@/components/ui/badge";
import { humanize } from "@/lib/format";
import type { Priority } from "@/lib/types";

const STATUS_TONE: Record<string, Tone> = {
  success: "teal", ready: "teal", approved: "teal", written: "teal", sent: "teal", available: "teal", active: "teal", passed: "teal",
  running: "indigo", queued: "indigo", ingesting: "indigo", submitted: "indigo", draft: "neutral", pending: "neutral",
  failed: "crimson", error: "crimson", rejected: "crimson", inactive: "neutral",
  review_required: "amber", warning: "amber", queued_outbox: "amber", open: "amber", linked: "neutral", info: "indigo",
  idle: "neutral", new: "neutral", skipped: "neutral",
};

const STATUS_LABEL: Record<string, string> = {
  OPEN: "Open", SUBMITTED: "Awaiting approval", APPROVED: "Approved", REJECTED: "Sent back", LINKED: "Explained roll-up",
  review_required: "Review needed",
};

export function StatusBadge({ status, className }: { status: string | null | undefined; className?: string }) {
  if (!status) return null;
  const tone = STATUS_TONE[status.toLowerCase()] ?? "neutral";
  return <Badge tone={tone} className={className}>{STATUS_LABEL[status] ?? humanize(status)}</Badge>;
}

const PRIO_TONE: Record<Priority, Tone> = { critical: "crimson", high: "amber", medium: "indigo", low: "neutral" };

export function PriorityBadge({ priority, score }: { priority: Priority; score?: number }) {
  return (
    <Badge tone={PRIO_TONE[priority] ?? "neutral"} title={score !== undefined ? `Risk score ${Math.round(score)} of 100` : undefined}>
      {humanize(priority)}{score !== undefined && <span className="num font-normal opacity-80">{Math.round(score)}</span>}
    </Badge>
  );
}

export const PRIORITY_ORDER: Priority[] = ["critical", "high", "medium", "low"];
export const PRIORITY_COLOR: Record<Priority, string> = {
  critical: "var(--crimson)", high: "var(--amber)", medium: "var(--indigo)", low: "var(--chart-5)",
};
