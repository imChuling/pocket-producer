import { afterEach, describe, expect, it, vi } from "vitest";

vi.mock("./firebase", () => ({ getIdToken: vi.fn(async () => "token") }));

import { apiFetch } from "./api";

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
});
