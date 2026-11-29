import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import { TooltipProvider } from "@/components/ui/tooltip";
import type { MatchingStats } from "@/lib/types";
import { MatchingPanel } from "./MatchingPanel";

const base = { records: 22019, exact: 19973, empty_keys: 220, learned: 0, rule: 0, probabilistic: 0, suggested: 0,
  stale_links: 0, excluded_twins: 0, ambiguous: 0, unmatched_anchor: 2, unmatched_source: 2 };
const stats = (fa: Partial<typeof base>): MatchingStats => ({
  anchor: "GL", matched: 0, suggested: 0,
  config: { rule_pass: true, probabilistic_pass: true, match_date_window_days: 3, auto_match_threshold: 0.99, suggest_threshold: 0.8 },
  sources: { MA: { ...base, records: 22039, exact: 21956 }, FA: { ...base, ...fa } },
});
const show = (s: MatchingStats) => render(<TooltipProvider><MatchingPanel runId={4} stats={s} /></TooltipProvider>);

describe("matching panel", () => {
  it("renders nothing when no fallback pass matched or suggested anything", () => {
    const { container } = show(stats({}));
    expect(container).toBeEmptyDOMElement();
  });

  it("shows each source's leftovers in pass order, with counts", () => {
    show(stats({ learned: 3, rule: 1606, probabilistic: 331, suggested: 18, unmatched_source: 65, excluded_twins: 61 }));
    const fa = screen.getByRole("img", { name: /FA/ });
    const segs = within(fa).getAllByTestId("segment").map((s) => s.getAttribute("data-kind"));
    expect(segs).toEqual(["learned", "rule", "probabilistic", "suggested", "unmatched"]);
    expect(screen.getByText(/19,973/)).toBeInTheDocument(); // matched on key, stated as text
    const legend = screen.getByRole("list", { name: "Legend" });
    expect(within(legend).getAllByRole("listitem").map((li) => li.textContent?.trim().split(/\s{2,}|\d/)[0])).toEqual(
      ["Learned from approvals", "Strict rule", "Probabilistic", "Suggested", "Still unmatched"]);
    // unmatched = 65 leftover - 18 suggested + 61 duplicate postings kept as breaks
    const unmatched = within(fa).getAllByTestId("segment").find((x) => x.dataset.kind === "unmatched");
    expect(unmatched).toHaveAttribute("aria-label", "Still unmatched: 108");
  });

  it("switches to a table view and offers the CSV", async () => {
    show(stats({ rule: 10, probabilistic: 2, unmatched_source: 3 }));
    await userEvent.click(screen.getByRole("button", { name: "Show as table" }));
    const table = screen.getByRole("table");
    expect(within(table).getByRole("row", { name: /FA/ })).toHaveTextContent("10");
    expect(screen.getByRole("button", { name: "Download matches (CSV)" })).toBeInTheDocument();
  });
});
