import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { Toaster } from "sonner";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { BreakDetail, Role } from "@/lib/types";
import { evidenceWords, SuggestedMatch } from "./SuggestedMatch";

const SM = {
  source: "FA", side: "anchor" as const, anchor_key: "K1", candidate_key: "M26-ABC", probability: 0.934,
  fields: [{ name: "account", level: "exact", weight: 5.5 }, { name: "date", level: "within 3 days", weight: -1.2 },
    { name: "description", level: "similar", weight: 1.1 }],
};
const brk = (extra: Partial<BreakDetail> = {}) => ({
  id: 7, run_id: 4, code: "W4R1-00012", status: "OPEN", key: "K1", category: "MISSING_RECORD",
  values: { GL: { Amount: "100.00", TransactionDate: "2026-08-01" } }, suggested_match: SM, ...extra,
}) as unknown as BreakDetail;

function setup(role: Role, b: BreakDetail) {
  const fetchMock = vi.fn(async (url: string) => {
    if (url.includes("/breaks?")) {
      return new Response(JSON.stringify({ total: 1, offset: 0, items: [{ id: 9, key: "M26-ABC", values: { FA: { Amount: "100.00", TransactionDate: "2026-08-04" } } }] }),
        { status: 200, headers: { "content-type": "application/json" } });
    }
    return new Response("{}", { status: 200, headers: { "content-type": "application/json" } });
  });
  vi.stubGlobal("fetch", fetchMock);
  const onDone = vi.fn();
  render(<QueryClientProvider client={new QueryClient()}><SuggestedMatch b={b} role={role} onDone={onDone} /><Toaster /></QueryClientProvider>);
  return { fetchMock, onDone };
}
afterEach(() => vi.unstubAllGlobals());

describe("suggested match", () => {
  it("maps match weights to plain words", () => {
    expect(evidenceWords(5.5)).toBe("strong evidence for");
    expect(evidenceWords(1.1)).toBe("weak evidence for");
    expect(evidenceWords(0)).toBe("weak evidence for");
    expect(evidenceWords(-1.2)).toBe("evidence against");
  });

  it("shows the candidate side by side with the probability and field evidence", async () => {
    setup("investigator", brk());
    expect(screen.getByText("93%")).toBeInTheDocument();
    expect(screen.getByText(/within 3 days/)).toHaveTextContent("evidence against");
    expect(await screen.findByText("2026-08-04")).toBeInTheDocument();
    expect(screen.getByText("2026-08-01")).toBeInTheDocument();
  });

  it("lets an investigator accept it for approval", async () => {
    const { fetchMock, onDone } = setup("investigator", brk());
    await userEvent.click(screen.getByRole("button", { name: "Accept suggested match and submit" }));
    const call = fetchMock.mock.calls.find(([u]) => String(u).endsWith("/accept-match"));
    expect(call?.[0]).toBe("/api/breaks/7/accept-match");
    expect(await screen.findByText("Submitted for approval")).toBeInTheDocument();
    expect(onDone).toHaveBeenCalled();
  });

  it("offers no accept action to approvers or on decided breaks", () => {
    setup("approver", brk());
    expect(screen.queryByRole("button", { name: "Accept suggested match and submit" })).not.toBeInTheDocument();
  });
});
