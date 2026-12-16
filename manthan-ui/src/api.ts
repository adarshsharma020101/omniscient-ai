export type Me = {
  id: string; email: string; name: string; org_id: string; org_name: string; role: string; permissions: string[];
};

export class ApiError extends Error {
  constructor(public status: number, message: string) { super(message); }
}

function csrf(): string {
  const m = document.cookie.match(/(?:^|; )omni_csrf=([^;]*)/);
  return m ? decodeURIComponent(m[1]) : "";
}

let refreshing: Promise<boolean> | null = null;
async function tryRefresh(): Promise<boolean> {
  refreshing ??= fetch("/api/auth/refresh", {
    method: "POST", credentials: "include", headers: { "X-CSRF-Token": csrf() },
  }).then((r) => r.ok).finally(() => { refreshing = null; });
  return refreshing;
}

export async function api<T = any>(path: string, opts: { method?: string; body?: unknown } = {}, retry = true): Promise<T> {
  const method = opts.method ?? "GET";
  const headers: Record<string, string> = {};
  if (opts.body !== undefined) headers["Content-Type"] = "application/json";
  if (method !== "GET") headers["X-CSRF-Token"] = csrf();
  const res = await fetch("/api" + path, {
    method, headers, credentials: "include", body: opts.body !== undefined ? JSON.stringify(opts.body) : undefined,
  });
  if (res.status === 401 && retry && !path.startsWith("/auth/")) {
    if (await tryRefresh()) return api<T>(path, opts, false);
  }
  if (!res.ok) {
    let detail = res.statusText;
    try { const j = await res.json(); detail = typeof j.detail === "string" ? j.detail : JSON.stringify(j.detail); } catch { /* not json */ }
    throw new ApiError(res.status, detail);
  }
  return res.json();
}

export const money = (minor: number, cur: string) =>
  new Intl.NumberFormat("en-US", { style: "currency", currency: cur }).format(minor / 100);
