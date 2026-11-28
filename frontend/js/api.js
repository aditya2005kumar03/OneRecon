// Thin service layer over the OneRecon REST API.
const TOKEN_KEY = "onerecon.token";
const USER_KEY = "onerecon.user";

function store() {
  try { return window.sessionStorage; } catch { return null; }
}
let memToken = null, memUser = null;

export const auth = {
  get token() { try { return store()?.getItem(TOKEN_KEY) || memToken; } catch { return memToken; } },
  get user() { try { const u = store()?.getItem(USER_KEY); return u ? JSON.parse(u) : memUser; } catch { return memUser; } },
  set(token, user) {
    memToken = token; memUser = user;
    try { store()?.setItem(TOKEN_KEY, token); store()?.setItem(USER_KEY, JSON.stringify(user)); } catch {}
  },
  clear() { memToken = null; memUser = null; try { store()?.removeItem(TOKEN_KEY); store()?.removeItem(USER_KEY); } catch {} },
};

export class ApiError extends Error {
  constructor(status, message) { super(message); this.status = status; }
}

async function request(method, path, body, isForm = false) {
  const headers = {};
  if (auth.token) headers.Authorization = `Bearer ${auth.token}`;
  if (body !== undefined && !isForm) headers["Content-Type"] = "application/json";
  let res;
  try {
    res = await fetch(path, { method, headers, body: body === undefined ? undefined : (isForm ? body : JSON.stringify(body)) });
  } catch (e) {
    throw new ApiError(0, "Cannot reach the OneRecon server");
  }
  if (res.status === 401 && !path.endsWith("/auth/login")) {
    auth.clear();
    window.dispatchEvent(new Event("onerecon:logout"));
  }
  const ct = res.headers.get("content-type") || "";
  const data = ct.includes("application/json") ? await res.json() : await res.text();
  if (!res.ok) {
    const msg = typeof data === "object" ? (data.detail ? (typeof data.detail === "string" ? data.detail : JSON.stringify(data.detail)) : JSON.stringify(data)) : data;
    throw new ApiError(res.status, msg || `HTTP ${res.status}`);
  }
  return data;
}

export const api = {
  get: (p) => request("GET", p),
  post: (p, b) => request("POST", p, b ?? {}),
  put: (p, b) => request("PUT", p, b),
  patch: (p, b) => request("PATCH", p, b),
  del: (p) => request("DELETE", p),
  upload: (p, file, extra = {}) => {
    const fd = new FormData();
    fd.append("file", file);
    Object.entries(extra).forEach(([k, v]) => fd.append(k, v));
    return request("POST", p, fd, true);
  },
  download: (p) => {
    const sep = p.includes("?") ? "&" : "?";
    window.open(`${p}${sep}token=${encodeURIComponent(auth.token || "")}`, "_blank");
  },
};
