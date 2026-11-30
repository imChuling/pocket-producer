import { getIdToken } from "./firebase";

const API_BASE = "/api";

/** A 429. Never retried: an immediate retry only spends more of the allowance. */
class RateLimitError extends Error {}

async function authHeaders(): Promise<HeadersInit> {
  const token = await getIdToken();
  if (!token) throw new Error("Not authenticated. Please sign in again");
  return { Authorization: `Bearer ${token}` };
}

export async function apiFetch<T>(
  path: string,
  init?: RequestInit,
): Promise<T> {
  const headers = await authHeaders();
  // Only reads are retried: a POST that timed out at the proxy may still be
  // processed, and sending it again would duplicate the fragment or comment.
  const method = (init?.method ?? "GET").toUpperCase();
  const attempts = method === "GET" || method === "HEAD" ? 2 : 1;
  let lastError: Error | null = null;
  for (let attempt = 0; attempt < attempts; attempt++) {
    try {
      const res = await fetch(`${API_BASE}${path}`, {
        ...init,
        headers: { ...headers, ...init?.headers },
      });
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
        if (attempt < attempts - 1 && res.status >= 500) {
          await new Promise((r) => setTimeout(r, 1000));
          continue;
        }
        console.error(`API error: ${res.status} ${path}`, body);
        throw new Error(`API ${res.status}: ${body || res.statusText}`);
      }
      return res.json();
    } catch (e) {
      lastError = e instanceof Error ? e : new Error(String(e));
      if (attempt < attempts - 1 && !(e instanceof RateLimitError) && !lastError.message.startsWith("API ")) {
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
): Promise<T> {
  const headers = await authHeaders();
  const isFormData = body instanceof FormData;
  return apiFetch<T>(path, {
    method: "POST",
    headers: isFormData ? headers : { ...headers, "Content-Type": "application/json" },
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
