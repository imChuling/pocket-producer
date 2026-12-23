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

  it("retries a write once when the backend turned it away with 503", async () => {
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(new Response("Concurrent project update. Please retry.", { status: 503 }))
      .mockResolvedValueOnce(new Response(JSON.stringify({ project_id: "p" }), { status: 200 }));
    vi.stubGlobal("fetch", fetchMock);

    await expect(apiPost("/projects/audiotool-session", { fragment_id: "f" })).resolves.toEqual({ project_id: "p" });
    expect(fetchMock).toHaveBeenCalledTimes(2);
  });
});

describe("slow reads during scale-out", () => {
  afterEach(() => { vi.useRealTimers(); });

  it("uses the warm response, cancels the straggler and limits extra reads", async () => {
    vi.useFakeTimers();
    const fetchMock = vi.fn()
      .mockImplementationOnce(() => new Promise(() => {}))
      .mockResolvedValueOnce(Response.json({}))
      .mockResolvedValueOnce(Response.json({ projects: ["fresh"] }))
      .mockImplementationOnce(() => new Promise(resolve => {
        setTimeout(() => resolve(Response.json({})), 4000);
      }));
    vi.stubGlobal("fetch", fetchMock);
    const slow = apiFetch("/projects");
    // Simultaneous fast sibling confirms there is a responsive instance.
    await apiFetch("/notifications");
    await vi.advanceTimersByTimeAsync(2000);
    await expect(slow).resolves.toEqual({ projects: ["fresh"] });
    expect(fetchMock.mock.calls[0][1].signal.aborted).toBe(true);
    expect(fetchMock.mock.calls[2][0]).toBe("/api/projects?_retry=1");
    expect(fetchMock.mock.calls[2][1].cache).toBe("no-store");
    const next = apiFetch("/fragments?limit=10");
    await vi.advanceTimersByTimeAsync(4200);
    await next;
    expect(fetchMock).toHaveBeenCalledTimes(4);
  });

  it("does not race slow writes, an aborted caller or a fully cold service", async () => {
    vi.useFakeTimers();
    await vi.advanceTimersByTimeAsync(90000);
    const fetchMock = vi.fn(() => new Promise(resolve => {
      setTimeout(() => resolve(Response.json({})), 4000);
    }));
    vi.stubGlobal("fetch", fetchMock);
    const cold = apiFetch("/projects");
    await vi.advanceTimersByTimeAsync(4200);
    await cold;
    const write = apiPost("/projects", { title: "Drums" });
    await vi.advanceTimersByTimeAsync(4200);
    await write;
    const controller = new AbortController();
    controller.abort();
    await expect(apiFetch("/projects", { signal: controller.signal })).rejects.toMatchObject({ name: "AbortError" });
    expect(fetchMock).toHaveBeenCalledTimes(2);
  });
});

it("keeps the first read if the faster replica fails, without a third attempt", async () => {
  vi.useFakeTimers();
  try {
    await vi.advanceTimersByTimeAsync(90000);
    const fetchMock = vi.fn()
      .mockResolvedValueOnce(Response.json({}))
      .mockImplementationOnce(() => new Promise(resolve => {
        setTimeout(() => resolve(Response.json({ title: "correct" })), 3500);
      }))
      .mockResolvedValueOnce(new Response("unavailable", { status: 503 }));
    vi.stubGlobal("fetch", fetchMock);
    await apiFetch("/fragments");
    const result = apiFetch("/projects");
    await vi.advanceTimersByTimeAsync(3600);
    await expect(result).resolves.toEqual({ title: "correct" });
    expect(fetchMock).toHaveBeenCalledTimes(3);
  } finally {
    vi.useRealTimers();
  }
});
