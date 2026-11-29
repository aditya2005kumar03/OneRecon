// Thin client over the OneRecon REST API (same contract the classic UI uses).
import type { User } from "./types";

const TOKEN_KEY = "onerecon.token";
const USER_KEY = "onerecon.user";
export const LOGOUT_EVENT = "onerecon:logout";
const BASE: string = import.meta.env.VITE_API_BASE ?? "";

let memToken: string | null = null;
let memUser: User | null = null;
const store = (): Storage | null => {
  try { return window.sessionStorage; } catch { return null; }
};

export const auth = {
  get token(): string | null {
    try { return store()?.getItem(TOKEN_KEY) ?? memToken; } catch { return memToken; }
  },
  get user(): User | null {
    try {
      const raw = store()?.getItem(USER_KEY);
      return raw ? (JSON.parse(raw) as User) : memUser;
    } catch { return memUser; }
  },
  set(token: string, user: User) {
    memToken = token; memUser = user;
    try { store()?.setItem(TOKEN_KEY, token); store()?.setItem(USER_KEY, JSON.stringify(user)); } catch { /* private mode */ }
  },
  clear() {
    memToken = null; memUser = null;
    try { store()?.removeItem(TOKEN_KEY); store()?.removeItem(USER_KEY); } catch { /* private mode */ }
  },
};

export class ApiError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
    this.name = "ApiError";
  }
}

function detailOf(data: unknown, status: number): string {
  if (data && typeof data === "object" && "detail" in data) {
    const d = (data as { detail: unknown }).detail;
    return typeof d === "string" ? d : JSON.stringify(d);
  }
  if (typeof data === "string" && data.trim()) return data;
  return `The server returned an error (HTTP ${status}).`;
}

async function request<T>(method: string, path: string, body?: unknown, isForm = false): Promise<T> {
  const headers: Record<string, string> = {};
  if (auth.token) headers.Authorization = `Bearer ${auth.token}`;
  if (body !== undefined && !isForm) headers["Content-Type"] = "application/json";
  let res: Response;
  try {
    res = await fetch(BASE + path, {
      method,
      headers,
      body: body === undefined ? undefined : isForm ? (body as FormData) : JSON.stringify(body),
    });
  } catch {
    throw new ApiError(0, "Can't reach the OneRecon server. Check that it's running.");
  }
  const ct = res.headers.get("content-type") ?? "";
  const data: unknown = ct.includes("application/json") ? await res.json() : await res.text();
  if (res.status === 401 && !path.endsWith("/auth/login")) {
    auth.clear();
    window.dispatchEvent(new Event(LOGOUT_EVENT));
  }
  if (!res.ok) throw new ApiError(res.status, detailOf(data, res.status));
  return data as T;
}

export const api = {
  get: <T>(p: string) => request<T>("GET", p),
  post: <T>(p: string, b?: unknown) => request<T>("POST", p, b ?? {}),
  put: <T>(p: string, b?: unknown) => request<T>("PUT", p, b),
  patch: <T>(p: string, b?: unknown) => request<T>("PATCH", p, b),
  del: <T>(p: string) => request<T>("DELETE", p),
  upload: <T>(p: string, file: File, extra: Record<string, string> = {}) => {
    const fd = new FormData();
    fd.append("file", file);
    Object.entries(extra).forEach(([k, v]) => fd.append(k, v));
    return request<T>("POST", p, fd, true);
  },
  /** Downloads open in a new tab, so the token rides along as a query parameter (the backend accepts it). */
  downloadUrl: (p: string) => `${BASE}${p}${p.includes("?") ? "&" : "?"}token=${encodeURIComponent(auth.token ?? "")}`,
  download: (p: string) => { window.open(api.downloadUrl(p), "_blank", "noopener"); },
};

export function qs(params: Record<string, string | number | boolean | null | undefined>): string {
  const p = new URLSearchParams();
  Object.entries(params).forEach(([k, v]) => { if (v !== "" && v !== null && v !== undefined) p.set(k, String(v)); });
  const s = p.toString();
  return s ? `?${s}` : "";
}

export function errorMessage(e: unknown): string {
  return e instanceof Error ? e.message : String(e);
}
