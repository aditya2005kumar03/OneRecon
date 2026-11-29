import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { api, ApiError, auth, LOGOUT_EVENT } from "./api";

function respond(status: number, body: unknown) {
  return vi.fn().mockResolvedValue(
    new Response(typeof body === "string" ? body : JSON.stringify(body), {
      status,
      headers: { "content-type": typeof body === "string" ? "text/plain" : "application/json" },
    }),
  );
}

describe("api client", () => {
  beforeEach(() => auth.set("tok-1", { id: 1, username: "inv", role: "investigator" } as never));
  afterEach(() => { vi.unstubAllGlobals(); auth.clear(); });

  it("sends the bearer token and parses JSON", async () => {
    const f = respond(200, { ok: true });
    vi.stubGlobal("fetch", f);
    expect(await api.get("/api/x")).toEqual({ ok: true });
    expect(f.mock.calls[0][1].headers.Authorization).toBe("Bearer tok-1");
  });

  it("clears the session and announces logout on 401", async () => {
    vi.stubGlobal("fetch", respond(401, { detail: "Session expired" }));
    const seen = vi.fn();
    window.addEventListener(LOGOUT_EVENT, seen);
    await expect(api.get("/api/runs/1")).rejects.toMatchObject({ status: 401 });
    expect(auth.token).toBeNull();
    expect(seen).toHaveBeenCalledOnce();
    window.removeEventListener(LOGOUT_EVENT, seen);
  });

  it("does not log out on a failed login", async () => {
    vi.stubGlobal("fetch", respond(401, { detail: "Invalid username or password" }));
    await expect(api.post("/api/auth/login", {})).rejects.toThrow("Invalid username or password");
    expect(auth.token).toBe("tok-1");
  });

  it("turns backend detail into the error message", async () => {
    vi.stubGlobal("fetch", respond(400, { detail: "Workflow name is mandatory" }));
    const err = await api.post("/api/workflows", {}).catch((e) => e);
    expect(err).toBeInstanceOf(ApiError);
    expect(err).toMatchObject({ status: 400, message: "Workflow name is mandatory" });
  });

  it("explains a network failure", async () => {
    vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new TypeError("fetch failed")));
    await expect(api.get("/api/x")).rejects.toMatchObject({
      status: 0, message: "Can't reach the OneRecon server. Check that it's running.",
    });
  });

  it("builds download URLs with the token", () => {
    expect(api.downloadUrl("/api/runs/3/report/pdf")).toBe("/api/runs/3/report/pdf?token=tok-1");
    expect(api.downloadUrl("/api/audit/export?workflow_id=2")).toBe("/api/audit/export?workflow_id=2&token=tok-1");
  });
});
