import { getIdToken } from "./firebase";

const API_BASE = "/api";

/** A 429. Never retried: an immediate retry only spends more of the allowance. */
class RateLimitError extends Error {}

async function authHeaders(): Promise<HeadersInit> {
  const token = await getIdToken();
  if (!token) throw new Error("Not authenticated. Please sign in again");
  return { Authorization: `Bearer ${token}` };
}

// A sibling request may finish quickly while a read lands on a cold replica.
// Only spend the usual second attempt early for small, idempotent UI reads.
let lastResponsiveRead = -Infinity;
let lastExtraRead = -Infinity;

async function fetchList(path: string, options: RequestInit, spendRetry: () => void) {
  const first = new AbortController();
  const second = new AbortController();
  const primary = fetch(API_BASE + path, { ...options, signal: first.signal, cache: "no-store" });
  let timer: ReturnType<typeof setTimeout> | undefined;
  try {
    const early = await Promise.race([
      primary,
      new Promise<null>(resolve => { timer = setTimeout(() => resolve(null), 1800); }),
    ]);
    if (early) {
      if (early.ok) lastResponsiveRead = Date.now();
      return early;
    }
    const now = Date.now();
    if (now - lastResponsiveRead > 30_000 || now - lastExtraRead < 15_000) return primary;
    lastExtraRead = now;
    spendRetry();
    // Separate URLs avoid browser cache locks on identical in-flight GETs.
    const retryPath = path + (path.includes("?") ? "&" : "?") + "_retry=1";
    const backup = fetch(API_BASE + retryPath, {
      ...options, signal: second.signal, cache: "no-store",
    });
    const result = (p: Promise<Response>, controller: AbortController) =>
      p.then(response => ({ response, controller }), () => ({ response: null, controller }));
    const winner = await Promise.race([result(primary, first), result(backup, second)]);
    const other = winner.controller === first ? second : first;
    // One replica's failure must not discard a healthy in-flight response.
    if (!winner.response || winner.response.status >= 500) {
      return other === first ? primary : backup;
    }
    other.abort();
    return winner.response;
  } finally {
    clearTimeout(timer);
  }
}

export async function apiFetch<T>(
  path: string,
  init?: RequestInit,
): Promise<T> {
  const headers = await authHeaders();
  // Reads are retried once on any server or network error. A write is retried
  // only on 503, which the backend sends when it turned the request away (for
  // example a concurrent project update); after a proxy timeout the write may
  // still be processed, and sending it again would duplicate it.
  const method = (init?.method ?? "GET").toUpperCase();
  const isRead = method === "GET" || method === "HEAD";
  let lastError: Error | null = null;
  let retrySpent = false;
  const listRead = method === "GET" && !init?.signal &&
    /^\/(?:projects(?:\/[a-f\d]{24})?|fragments|notifications)(?:\?|$)/i.test(path);
  for (let attempt = 0; attempt < 2; attempt++) {
    try {
      init?.signal?.throwIfAborted();
      const options = { ...init, headers: { ...headers, ...init?.headers } };
      const res = listRead && attempt === 0
        ? await fetchList(path, options, () => { retrySpent = true; })
        : await fetch(API_BASE + path, options);
      if (!res.ok) {
        const body = await res.text().catch(() => "");
        if (res.status === 429) {
          // The daily trial allowance returns an explanatory detail. Plain
          // rate limiting does not.
          let detail = "";
          try {
            detail = (JSON.parse(body) as { detail?: string }).detail ?? "";
          } catch {
            // Body is not JSON: use the generic message.
          }
          throw new RateLimitError(detail || "Too many requests. Please wait a moment and try again.");
        }
        if (!retrySpent && attempt === 0 && (isRead ? res.status >= 500 : res.status === 503)) {
          await new Promise((r) => setTimeout(r, 1000));
          continue;
        }
        console.error(`API error: ${res.status} ${path}`, body);
        throw new Error(`API ${res.status}: ${body || res.statusText}`);
      }
      return res.json();
    } catch (e) {
      if (retrySpent || init?.signal?.aborted) throw e;
      lastError = e instanceof Error ? e : new Error(String(e));
      if (attempt === 0 && isRead && !(e instanceof RateLimitError) && !lastError.message.startsWith("API ")) {
        await new Promise((r) => setTimeout(r, 1000));
        continue;
      }
      throw lastError;
    }
  }
  throw lastError!;
}

export async function apiPost<T>(
  path: string,
  body: FormData | Record<string, unknown>,
  signal?: AbortSignal,
): Promise<T> {
  const isFormData = body instanceof FormData;
  return apiFetch<T>(path, {
    method: "POST",
    signal,
    headers: isFormData ? undefined : { "Content-Type": "application/json" },
    body: isFormData ? body : JSON.stringify(body),
  });
}

/** Record an Audiotool insertion in the Projects view (best-effort). */
export function linkAudiotoolInsert(body: {
  audiotool_project_id: string;
  display_name: string;
  fragment_id: string;
  insertion_id?: string;
}): Promise<{ project_id: string; title: string }> {
  return apiPost("/projects/audiotool-session", body);
}

/** Undo the project-side record of an Audiotool insertion (best-effort). */
export function unlinkAudiotoolInsert(body: {
  audiotool_project_id: string;
  fragment_id: string;
  insertion_id?: string;
}): Promise<{ unlinked: boolean }> {
  return apiPost("/projects/audiotool-session/unlink", body);
}
