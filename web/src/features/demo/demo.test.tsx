import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { DemoBanner, DemoSignIn, SampleFiles } from "./Demo";

const DEMO = { demo: true, demo_users: [{ username: "demo-investigator", password: "demo-investigator", role: "investigator" },
  { username: "demo-approver", password: "demo-approver", role: "approver" }] };
function mockConfig(cfg: object) {
  const fetchMock = vi.fn(async () => new Response(JSON.stringify(cfg), { status: 200, headers: { "content-type": "application/json" } }));
  vi.stubGlobal("fetch", fetchMock);
  return fetchMock;
}
const wrap = (ui: React.ReactNode) => render(<QueryClientProvider client={new QueryClient()}>{ui}</QueryClientProvider>);
afterEach(() => vi.unstubAllGlobals());

describe("demo affordances", () => {
  it("shows the banner only in demo mode", async () => {
    mockConfig(DEMO);
    wrap(<DemoBanner />);
    expect(await screen.findByText("Demo")).toBeInTheDocument();
  });

  it("hides the banner outside demo mode", async () => {
    const f = mockConfig({ demo: false, demo_users: [] });
    const { container } = wrap(<DemoBanner />);
    await vi.waitFor(() => expect(f).toHaveBeenCalled());
    expect(container).toBeEmptyDOMElement();
  });

  it("signs in with one click as either demo role", async () => {
    mockConfig(DEMO);
    const login = vi.fn().mockResolvedValue(undefined);
    wrap(<DemoSignIn login={login} />);
    await userEvent.click(await screen.findByRole("button", { name: "Try as investigator" }));
    expect(login).toHaveBeenCalledWith("demo-investigator", "demo-investigator");
    await userEvent.click(screen.getByRole("button", { name: "Try as approver" }));
    expect(login).toHaveBeenCalledWith("demo-approver", "demo-approver");
    expect(screen.queryByText(/generated and resets every night/)).not.toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Try the demo" })).toBeInTheDocument();
    const first = screen.getByText("Investigators explain breaks.");   // one line each, in this order
    const second = screen.getByText("Approvers authorise them.");
    expect(first).toHaveClass("block");
    expect(second).toHaveClass("block");
    expect(first.parentElement).toBe(second.parentElement);
    expect(first.compareDocumentPosition(second) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  });

  it("offers sample files only in demo mode", async () => {
    mockConfig(DEMO);
    wrap(<SampleFiles />);
    const gl = await screen.findByRole("link", { name: /GL \(XML\)/ });
    expect(gl).toHaveAttribute("href", "/api/demo/samples/gl_report_202608.xml");
    expect(screen.getByRole("link", { name: /FA \(CSV\)/ })).toHaveAttribute("href", "/api/demo/samples/fa_report_202608.csv");
    expect(screen.getByRole("link", { name: /Join map/ })).toHaveAttribute("href", "/api/demo/samples/join_map_202608.txt");
  });
});
