import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { BreakDetail, Role } from "@/lib/types";
import { BreakActions } from "./BreakActions";

const CATS = ["Timing / cut-off", "Keying error", "Other"];
function brk(status: BreakDetail["status"], extra: Partial<BreakDetail> = {}): BreakDetail {
  return {
    id: 7, code: "W3R2-00494", status, level: "transaction", ai_root_cause: "MA value is 1,764x GL", suggested_category: "Keying error",
    learned_suggestion: {}, resolution_categories: CATS, audit: [], tickets: [], ...extra,
  } as unknown as BreakDetail;
}
function setup(role: Role, b: BreakDetail) {
  const fetchMock = vi.fn().mockResolvedValue(new Response("{}", { status: 200, headers: { "content-type": "application/json" } }));
  vi.stubGlobal("fetch", fetchMock);
  const onDone = vi.fn();
  render(<QueryClientProvider client={new QueryClient()}><BreakActions b={b} role={role} onDone={onDone} /></QueryClientProvider>);
  return { fetchMock, onDone };
}
afterEach(() => vi.unstubAllGlobals());

describe("maker-checker actions", () => {
  it("lets an investigator submit an open break, keeping or overriding the AI cause", () => {
    setup("investigator", brk("OPEN"));
    expect(screen.getByRole("button", { name: "Keep AI cause and submit" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Override and submit" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Approve" })).not.toBeInTheDocument();
  });

  it("pre-selects the AI's suggested category", () => {
    setup("investigator", brk("REJECTED"));
    expect(screen.getByLabelText("Resolution category")).toHaveValue("Keying error");
  });

  it("asks for a cause before overriding, without calling the API", async () => {
    const { fetchMock } = setup("investigator", brk("OPEN"));
    await userEvent.click(screen.getByRole("button", { name: "Override and submit" }));
    expect(screen.getByRole("alert")).toHaveTextContent("Write the cause");
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("submits the AI cause with the chosen category", async () => {
    const { fetchMock, onDone } = setup("investigator", brk("OPEN"));
    await userEvent.click(screen.getByRole("button", { name: "Keep AI cause and submit" }));
    expect(fetchMock).toHaveBeenCalledOnce();
    const [url, init] = fetchMock.mock.calls[0];
    expect(url).toBe("/api/breaks/7/submit");
    expect(JSON.parse(init.body)).toMatchObject({ action: "accept_ai", category: "Keying error" });
    expect(onDone).toHaveBeenCalled();
  });

  it("lets an approver approve or reject a submitted break", () => {
    setup("approver", brk("SUBMITTED", { resolution_cause: "Keying error in MA", submitted_by: "investigator1" }));
    expect(screen.getByRole("button", { name: "Approve" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Reject" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Keep AI cause and submit" })).not.toBeInTheDocument();
  });

  it("requires a comment to reject", async () => {
    const { fetchMock } = setup("approver", brk("SUBMITTED"));
    await userEvent.click(screen.getByRole("button", { name: "Reject" }));
    expect(screen.getByRole("alert")).toHaveTextContent("Add a comment to reject");
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("shows no decision buttons to an approver before the break is submitted", () => {
    setup("approver", brk("OPEN"));
    expect(screen.queryByRole("button", { name: "Approve" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Keep AI cause and submit" })).not.toBeInTheDocument();
    expect(screen.getByText(/investigator must submit/i)).toBeInTheDocument();
  });

  it("offers no actions on an approved break", () => {
    setup("investigator", brk("APPROVED", { decided_by: "approver1" }));
    expect(screen.queryAllByRole("button").map((b) => b.textContent)).not.toContain("Keep AI cause and submit");
    expect(screen.queryByRole("button", { name: /ticket/i })).not.toBeInTheDocument();
  });
});

describe("accepted match suggestions", () => {
  it("shows the approver which link they are approving", () => {
    setup("approver", brk("SUBMITTED", { resolution_cause: "Same transaction", submitted_by: "investigator1",
      proposed_link: { source: "FA", source_key: "M26-ABC", anchor_key: "K1" } } as Partial<BreakDetail>));
    expect(screen.getByText(/Links M26-ABC in FA to K1/)).toBeInTheDocument();
  });
});
