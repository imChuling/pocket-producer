import { act, cleanup, renderHook } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { useProjectDetail, useProjects } from "./use-projects";

const env = vi.hoisted(() => ({ fetch: vi.fn(), user: { uid: "a" } }));
vi.mock("@/lib/api", () => ({ apiFetch: env.fetch }));
vi.mock("./use-auth", () => ({ useAuth: () => ({ user: env.user }) }));
afterEach(() => { cleanup(); vi.useRealTimers(); env.fetch.mockReset(); });

it("refreshes through grouping, then stops when the project appears", async () => {
  vi.useFakeTimers();
  env.fetch.mockResolvedValueOnce({ projects: [], analysis_pending: true })
    .mockResolvedValue({ projects: [{ title: "Rain" }], analysis_pending: false });
  const { result } = renderHook(() => useProjects());
  await act(async () => { await vi.advanceTimersByTimeAsync(0); });
  await act(async () => { await vi.advanceTimersByTimeAsync(10000); });
  expect(result.current.projects[0]?.title).toBe("Rain");
  await act(async () => { await vi.advanceTimersByTimeAsync(30000); });
  expect(env.fetch).toHaveBeenCalledTimes(2);
});

it("drops stale detail responses and clears a deleted project on refresh", async () => {
  let finish!: (value: unknown) => void;
  env.fetch.mockReturnValueOnce(new Promise(resolve => { finish = resolve; }))
    .mockResolvedValueOnce({ title: "New", fragments: [] })
    .mockRejectedValueOnce(new Error("API 404: missing"));
  const { result, rerender } = renderHook((id) => useProjectDetail(id), { initialProps: "old" });
  await act(async () => { rerender("new"); });
  await act(async () => { finish({ title: "Old", fragments: [] }); });
  expect(result.current.project?.title).toBe("New");
  await act(async () => result.current.refresh());
  expect(result.current.project).toBeNull();
  expect(result.current.error).toBeNull();
});
