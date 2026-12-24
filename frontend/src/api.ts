let csrfToken = "";

export function getCsrf() { return csrfToken; }
export function setCsrf(token: string) { csrfToken = token; sessionStorage.setItem("csrf", token); }

export async function api<T>(path: string, options: RequestInit = {}): Promise<T> {
  const headers: Record<string, string> = { "content-type": "application/json" };
  if (options.method && options.method !== "GET") headers["x-csrf-token"] = csrfToken;
  const res = await fetch(path, { ...options, headers, credentials: "same-origin" });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.title || data.code || `HTTP ${res.status}`);
  return data as T;
}
