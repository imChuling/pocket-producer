import { act, cleanup, renderHook } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { useFragments } from "./use-fragments";

const env = vi.hoisted(() => ({ fetch: vi.fn(), user: { uid: "u" } }));
vi.mock("@/lib/api", () => ({ apiFetch: env.fetch }));
vi.mock("./use-auth", () => ({ useAuth: () => ({ user: env.user }) }));
afterEach(() => { cleanup(); vi.useRealTimers(); env.fetch.mockReset(); });

it("ignores a late edit callback from a library page that was left", async () => {
  vi.useFakeTimers();
  env.fetch.mockImplementation(async (path: string) => ({
    fragments: [{ _id: path.includes("before=") ? "old" : "recent" }],
  }));
  const { result, rerender } = renderHook((cursor: string) => useFragments(cursor), { initialProps: "" });
  await act(async () => { await vi.advanceTimersByTimeAsync(1); });
  const oldRefresh = result.current.refresh;
  rerender("earlier");
  await act(async () => { await vi.advanceTimersByTimeAsync(1); });
  await act(async () => { await oldRefresh(); });
  expect(result.current.fragments[0]?._id).toBe("old");
  expect(env.fetch).toHaveBeenCalledTimes(2);
});
