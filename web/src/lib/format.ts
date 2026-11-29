// Display formatting. Money arrives from the API as exact decimal strings ("3126284.960000"); it is
// rounded and grouped as text so no value ever passes through floating point.

const DASH = "–";
const empty = (v: unknown) => v === null || v === undefined || v === "";

function groupThousands(intDigits: string): string {
  return intDigits.replace(/\B(?=(\d{3})+(?!\d))/g, ",");
}

/** Round a decimal string half-up (away from zero) to `places` and group thousands. */
export function formatDecimalString(raw: string, places = 2): string | null {
  const m = /^\s*([+-]?)(\d*)(?:\.(\d*))?\s*$/.exec(raw);
  if (!m || (m[2] === "" && (m[3] ?? "") === "")) return null;
  const neg = m[1] === "-";
  let intPart = (m[2] || "0").replace(/^0+(?=\d)/, "");
  let frac = (m[3] ?? "").padEnd(places + 1, "0");
  const roundUp = Number(frac[places]) >= 5;
  frac = frac.slice(0, places);
  if (roundUp) {
    // add one unit in the last place, carrying through fraction and integer digits
    const digits = (intPart + frac).split("").map(Number);
    let i = digits.length - 1;
    while (i >= 0) {
      if (digits[i] === 9) { digits[i] = 0; i--; } else { digits[i] += 1; break; }
    }
    if (i < 0) digits.unshift(1);
    const all = digits.join("");
    intPart = all.slice(0, all.length - places) || "0";
    frac = all.slice(all.length - places);
  }
  const isZero = /^0*$/.test(intPart + frac);
  const body = groupThousands(intPart) + (places ? "." + frac : "");
  return (neg && !isZero ? "-" : "") + body;
}

export function formatMoney(v: string | number | null | undefined, places = 2): string {
  if (empty(v)) return DASH;
  if (typeof v === "number") {
    if (!Number.isFinite(v)) return DASH;
    return formatDecimalString(v.toFixed(Math.min(20, places + 4)), places) ?? DASH;
  }
  return formatDecimalString(v, places) ?? String(v);
}

export function formatNumber(v: number | string | null | undefined, digits = 0): string {
  if (empty(v)) return DASH;
  const n = Number(v);
  if (!Number.isFinite(n)) return String(v);
  return n.toLocaleString("en-US", { minimumFractionDigits: digits, maximumFractionDigits: digits });
}

export function formatPct(v: number | null | undefined, digits = 2): string {
  if (empty(v)) return DASH;
  return `${Number(v).toFixed(digits)}%`;
}

export function formatDuration(ms: number | null | undefined): string {
  if (empty(ms)) return DASH;
  const n = Number(ms);
  return n < 1000 ? `${n} ms` : `${(n / 1000).toFixed(1)} s`;
}

/** Backend timestamps are naive UTC ("2026-11-29T05:53:18.28"). */
export function parseUtc(v: string): Date {
  return new Date(/[zZ]|[+-]\d\d:?\d\d$/.test(v) ? v : `${v}Z`);
}

export function formatDate(v: string | null | undefined): string {
  if (!v) return DASH;
  const d = parseUtc(v);
  if (Number.isNaN(d.getTime())) return v;
  return d.toLocaleString(undefined, { day: "numeric", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit" });
}

export function formatRelative(v: string | null | undefined, now = Date.now()): string {
  if (!v) return DASH;
  const s = Math.round((now - parseUtc(v).getTime()) / 1000);
  if (s < 60) return "just now";
  if (s < 3600) return `${Math.floor(s / 60)} min ago`;
  if (s < 86400) return `${Math.floor(s / 3600)} h ago`;
  return formatDate(v);
}

export function humanize(label: string | null | undefined): string {
  const s = String(label ?? "").replaceAll("_", " ").trim().toLowerCase()
    .replace(/\b(ai|api|mq|fx|csv|pdf|id)\b/g, (w) => w.toUpperCase());
  return s ? s[0].toUpperCase() + s.slice(1) : "";
}

export function isNonZeroMoney(v: string | number | null | undefined): boolean {
  if (empty(v)) return false;
  return !/^[+-]?0*\.?0*$/.test(String(v).trim());
}

/** "1 error", "3 errors", "0 warnings". */
export function plural(n: number | null | undefined, one: string, many = `${one}s`): string {
  const v = Number(n ?? 0);
  return `${formatNumber(v)} ${v === 1 ? one : many}`;
}
