import { describe, expect, it } from "vitest";
import { matchingError } from "./MatchingSettings";

const ok = { rule_pass: true, probabilistic_pass: true, match_date_window_days: "3", auto_match_threshold: "0.99", suggest_threshold: "0.8" };

describe("matching settings validation", () => {
  it("accepts the defaults", () => expect(matchingError(ok)).toBeNull());
  it("needs the suggestion threshold below the automatic one", () =>
    expect(matchingError({ ...ok, suggest_threshold: "0.995" })).toMatch(/lower than the automatic/));
  it("keeps thresholds between 0.5 and 1", () => {
    expect(matchingError({ ...ok, suggest_threshold: "0.3" })).toMatch(/between 0.5 and 1/);
    expect(matchingError({ ...ok, auto_match_threshold: "1.2" })).toMatch(/between 0.5 and 1/);
  });
  it("keeps the date window between 0 and 31 whole days", () => {
    expect(matchingError({ ...ok, match_date_window_days: "-1" })).toMatch(/0 and 31/);
    expect(matchingError({ ...ok, match_date_window_days: "2.5" })).toMatch(/0 and 31/);
  });
});
