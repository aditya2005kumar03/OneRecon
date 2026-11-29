import { Card, CardBody, CardHeader } from "@/components/ui/card";
import { CheckField, Field } from "@/components/ui/field";
import { Checkbox, Input } from "@/components/ui/input";
import type { MatchingConfig } from "@/lib/types";

export interface MatchingForm {
  rule_pass: boolean; probabilistic_pass: boolean;
  match_date_window_days: string; auto_match_threshold: string; suggest_threshold: string;
}

export const MATCHING_DEFAULTS: MatchingConfig = {
  rule_pass: true, probabilistic_pass: true, match_date_window_days: 3, auto_match_threshold: 0.99, suggest_threshold: 0.8,
};

export function matchingForm(c?: Partial<MatchingConfig>): MatchingForm {
  const m = { ...MATCHING_DEFAULTS, ...(c ?? {}) };
  return { rule_pass: m.rule_pass, probabilistic_pass: m.probabilistic_pass, match_date_window_days: String(m.match_date_window_days),
    auto_match_threshold: String(m.auto_match_threshold), suggest_threshold: String(m.suggest_threshold) };
}

export function matchingPayload(f: MatchingForm): MatchingConfig {
  return { rule_pass: f.rule_pass, probabilistic_pass: f.probabilistic_pass, match_date_window_days: Number(f.match_date_window_days),
    auto_match_threshold: Number(f.auto_match_threshold), suggest_threshold: Number(f.suggest_threshold) };
}

/** The same rules the server enforces, checked before saving. */
export function matchingError(f: MatchingForm): string | null {
  const days = Number(f.match_date_window_days);
  if (!Number.isInteger(days) || days < 0 || days > 31) return "The matching date window must be a whole number of days between 0 and 31.";
  const auto = Number(f.auto_match_threshold), sug = Number(f.suggest_threshold);
  if ([auto, sug].some((x) => Number.isNaN(x) || x < 0.5 || x > 1)) return "Matching thresholds must be between 0.5 and 1.";
  if (sug >= auto) return "The suggestion threshold must be lower than the automatic match threshold.";
  return null;
}

export function MatchingSettings({ value, onChange }: { value: MatchingForm; onChange: (v: MatchingForm) => void }) {
  const set = (p: Partial<MatchingForm>) => onChange({ ...value, ...p });
  return (
    <Card>
      <CardHeader title="Matching beyond the key"
        description="When a record's key has no partner in the first system, these passes look for the same transaction under a different or missing key." />
      <CardBody className="flex flex-col gap-4">
        <CheckField label="Strict rule" hint="Same account, exact amount and currency, dates within the window, and exactly one candidate on each side.">
          <Checkbox checked={value.rule_pass} onChange={(e) => set({ rule_pass: e.target.checked })} />
        </CheckField>
        <CheckField label="Probabilistic matching" hint="Scores every field, using what the records that matched on their key look like. Uncertain pairs go to an investigator.">
          <Checkbox checked={value.probabilistic_pass} onChange={(e) => set({ probabilistic_pass: e.target.checked })} />
        </CheckField>
        <div className="grid gap-4 sm:grid-cols-3">
          <Field label="Date window (days)" hint="For the strict rule.">
            <Input type="number" min={0} max={31} step={1} value={value.match_date_window_days} onChange={(e) => set({ match_date_window_days: e.target.value })} />
          </Field>
          <Field label="Match automatically from" hint="Probability, 0.5 to 1.">
            <Input type="number" min={0.5} max={1} step="0.005" value={value.auto_match_threshold} onChange={(e) => set({ auto_match_threshold: e.target.value })} />
          </Field>
          <Field label="Suggest from" hint="Below the automatic level, a person decides.">
            <Input type="number" min={0.5} max={1} step="0.01" value={value.suggest_threshold} onChange={(e) => set({ suggest_threshold: e.target.value })} />
          </Field>
        </div>
        <p className="text-xs text-muted">Approved suggestions are remembered and applied on later runs of this workflow.</p>
      </CardBody>
    </Card>
  );
}
