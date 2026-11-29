import { Bar, BarChart, Cell, LabelList, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { formatNumber, humanize } from "@/lib/format";

/** Single-series horizontal bars: one hue, values labelled in text colour, hover tooltip per bar. */
export function BarList({ data, color = "var(--chart-1)", labelize = true, max = 10, onSelect }: {
  data: Record<string, number>; color?: string; labelize?: boolean; max?: number; onSelect?: (key: string) => void;
}) {
  const rows = Object.entries(data)
    .filter(([, v]) => v > 0)
    .sort((a, b) => b[1] - a[1])
    .slice(0, max)
    .map(([k, v]) => ({ key: k, label: labelize && k.includes("_") ? humanize(k) : k, value: v }));
  if (!rows.length) return <p className="py-6 text-[13px] text-muted">Nothing open here.</p>;
  return (
    <div style={{ height: rows.length * 30 + 8 }} role="img" aria-label={rows.map((r) => `${r.label}: ${r.value}`).join(", ")}>
      <ResponsiveContainer width="100%" height="100%">
        <BarChart data={rows} layout="vertical" margin={{ top: 0, right: 56, bottom: 0, left: 0 }} barCategoryGap={8}>
          <XAxis type="number" hide domain={[0, "dataMax"]} />
          <YAxis type="category" dataKey="label" width={150} tickLine={false} axisLine={false}
            tick={{ fill: "var(--muted)", fontSize: 12 }} interval={0} />
          <Tooltip cursor={{ fill: "var(--subtle)" }} content={({ active, payload }) => active && payload?.[0] ? (
            <div className="rounded-md border border-line bg-surface px-3 py-2 text-xs shadow-lg">
              <div className="font-medium">{payload[0].payload.label}</div>
              <div className="num text-muted">{formatNumber(payload[0].payload.value)} open</div>
            </div>
          ) : null} />
          <Bar dataKey="value" radius={[0, 4, 4, 0]} maxBarSize={16} isAnimationActive={false}
            onClick={onSelect ? (d) => onSelect((d as unknown as { key: string }).key) : undefined}
            cursor={onSelect ? "pointer" : undefined}>
            {rows.map((r) => <Cell key={r.key} fill={color} />)}
            <LabelList dataKey="value" position="right" formatter={(v) => formatNumber(v as number)}
              style={{ fill: "var(--fg)", fontSize: 12, fontVariantNumeric: "tabular-nums" }} />
          </Bar>
        </BarChart>
      </ResponsiveContainer>
    </div>
  );
}
