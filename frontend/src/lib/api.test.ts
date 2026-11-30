import { afterEach, describe, expect, it, vi } from "vitest";

vi.mock("./firebase", () => ({ getIdToken: vi.fn(async () => "token") }));

import { apiFetch, apiPost } from "./api";

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("apiFetch", () => {
  it("does not retry a 429", async () => {
    const fetchMock = vi.fn(async () =>
      new Response(JSON.stringify({ detail: "Daily trial limit reached" }), { status: 429 }),
    );
    vi.stubGlobal("fetch", fetchMock);

    await expect(apiFetch("/fragments")).rejects.toThrow("Daily trial limit reached");
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });

  it("retries a read once after a server error", async () => {
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(new Response("busy", { status: 502 }))
      .mockResolvedValueOnce(new Response(JSON.stringify({ ok: true }), { status: 200 }));
    vi.stubGlobal("fetch", fetchMock);

    await expect(apiFetch("/fragments")).resolves.toEqual({ ok: true });
    expect(fetchMock).toHaveBeenCalledTimes(2);
  });

  it("never sends a write twice, so a slow upload is not duplicated", async () => {
    const fetchMock = vi.fn(async () => new Response("gateway timeout", { status: 504 }));
    vi.stubGlobal("fetch", fetchMock);

    await expect(apiPost("/fragments/f1/comments", { text: "nice" })).rejects.toThrow("API 504");
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });
});
