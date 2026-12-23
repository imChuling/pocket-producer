import { act, cleanup, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { BackendStatus, isPublicPath } from "./backend-status";

const pathname = vi.hoisted(() => ({ current: "/capture" }));
vi.mock("next/navigation", () => ({ usePathname: () => pathname.current }));

function readyResponse(body: object, status = 200) {
  return { status, json: async () => body };
}

describe("BackendStatus", () => {
  beforeEach(() => {
    vi.useFakeTimers();
    pathname.current = "/capture";
  });

  afterEach(() => {
    cleanup();
    vi.unstubAllGlobals();
    vi.useRealTimers();
  });

  it("aborts a hung check and recovers on the next poll", async () => {
    const fetchMock = vi.fn()
      .mockImplementationOnce((_url, { signal }) => new Promise((_resolve, reject) => {
        signal.addEventListener("abort", () => reject(signal.reason));
      }))
      .mockResolvedValue(readyResponse({ mongo: "ok", clap: "ready" }));
    vi.stubGlobal("fetch", fetchMock);
    render(<BackendStatus />);
    await act(() => vi.advanceTimersByTimeAsync(15_000));
    expect(fetchMock.mock.calls[0][1].signal.aborted).toBe(false);
    await act(() => vi.advanceTimersByTimeAsync(10_000));
    expect(fetchMock.mock.calls[0][1].signal.aborted).toBe(true);
    expect(fetchMock).toHaveBeenCalledTimes(2);
    expect(screen.queryByRole("status")).toBeNull();
  });

  it("keeps Rules visible when audio warmup fails", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => readyResponse({ mongo: "ok", clap: "failed" })));
    render(<BackendStatus />);
    await act(() => vi.advanceTimersByTimeAsync(3_000));
    expect(screen.getByRole("status").textContent).toMatch(/Rules/);
  });

  it("shows nothing when the backend is already up", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => readyResponse({ mongo: "ok", clap: "ready" })));
    render(<BackendStatus />);
    await act(async () => {
      await vi.advanceTimersByTimeAsync(10_000);
    });
    expect(screen.queryByRole("status")).toBeNull();
  });

  it("explains the wait while the backend starts, then while the model loads, then disappears", async () => {
    const answers = [
      readyResponse({ mongo: "error: TimeoutError", clap: "loading" }, 503),
      readyResponse({ mongo: "ok", clap: "loading" }),
      readyResponse({ mongo: "ok", clap: "ready" }),
    ];
    vi.stubGlobal("fetch", vi.fn(async () => answers.shift() ?? readyResponse({ mongo: "ok", clap: "ready" })));
    render(<BackendStatus />);

    await act(async () => {
      await vi.advanceTimersByTimeAsync(0);
    });
    expect(screen.getByRole("status").textContent).toMatch(/starting/i);

    await act(async () => {
      await vi.advanceTimersByTimeAsync(5_000);
    });
    expect(screen.getByRole("status").textContent).toMatch(/loading the audio model/);

    await act(async () => {
      await vi.advanceTimersByTimeAsync(5_000);
    });
    expect(screen.queryByRole("status")).toBeNull();
  });

  it("treats a network failure as the backend still starting", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => {
      throw new Error("offline");
    }));
    render(<BackendStatus />);
    await act(async () => {
      await vi.advanceTimersByTimeAsync(0);
    });
    expect(screen.getByRole("status").textContent).toMatch(/starting/i);
  });

  it.each(["/", "/privacy"])(
    "never probes the backend from the public page %s",
    async (path) => {
      pathname.current = path;
      const fetchMock = vi.fn(async () => readyResponse({ mongo: "ok", clap: "ready" }));
      vi.stubGlobal("fetch", fetchMock);
      render(<BackendStatus />);
      await act(async () => {
        await vi.advanceTimersByTimeAsync(30_000);
      });
      expect(fetchMock).not.toHaveBeenCalled();
      expect(screen.queryByRole("status")).toBeNull();
    },
  );

  it("treats only the landing and privacy pages as public", () => {
    expect(isPublicPath("/login")).toBe(false);
    expect(isPublicPath("/capture")).toBe(false);
    expect(isPublicPath("/privacy/x")).toBe(false);
    expect(isPublicPath(null)).toBe(false);
  });
});
