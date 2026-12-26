import { act, cleanup, renderHook, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import * as store from "@/lib/take-store";
import { apiPost } from "@/lib/api";
import { useTakeRecovery } from "./use-take-recovery";

vi.mock("@/lib/firebase", () => ({ auth: { currentUser: { uid: "original" } } }));
vi.mock("@/lib/api", () => ({
  apiFetch: vi.fn().mockResolvedValue({ state: "missing" }),
  apiPost: vi.fn().mockResolvedValue({ fragment_id: "saved" }),
}));
afterEach(() => { cleanup(); vi.restoreAllMocks(); vi.clearAllMocks(); });

const saved = vi.fn();
const notify = vi.fn();
const openCapture = (owner: string) => renderHook(() => useTakeRecovery(owner, saved, notify));

it("delivers a late stop only to the original owner even if Capture has already reopened", async () => {
  vi.spyOn(store, "recoverTakes").mockResolvedValue([]);
  const keep = vi.spyOn(store, "keepTake").mockResolvedValue("stored");
  const forget = vi.spyOn(store, "forgetTake").mockResolvedValue(undefined);
  const first = openCapture("original");
  const interrupt = first.result.current.interrupt;
  first.unmount();
  const other = openCapture("other");
  const reopened = openCapture("original");
  await waitFor(() => expect(reopened.result.current.restoring).toBe(false));
  await act(async () => interrupt(new Blob(["take"], { type: "audio/mp4" })));
  const take = keep.mock.calls[0][0];
  expect(take.owner).toBe("original");
  expect(take.file.name).toBe("recording.m4a");
  expect(other.result.current.draft).toBeUndefined();
  expect(reopened.result.current.draft).toMatchObject({ id: take.id, local: true });
  expect(apiPost).not.toHaveBeenCalled();
  await act(async () => reopened.result.current.retry());
  expect(apiPost).toHaveBeenCalledOnce();
  expect(keep).toHaveBeenCalledOnce();
  expect(forget).toHaveBeenCalledOnce();
  expect(reopened.result.current.draft).toBeUndefined();
});

it("keeps an interrupted take in the tab if local storage fails, until discarded", async () => {
  vi.spyOn(store, "recoverTakes").mockRejectedValue(new Error("unavailable"));
  vi.spyOn(store, "keepTake").mockRejectedValue(new Error("quota"));
  const first = openCapture("original");
  const interrupt = first.result.current.interrupt;
  first.unmount();
  await interrupt(new Blob(["take"], { type: "audio/webm" }));
  const reopened = openCapture("original");
  await waitFor(() => expect(reopened.result.current.draft?.local).toBe(false));
  await act(async () => reopened.result.current.discard());
  reopened.unmount();
  const again = openCapture("original");
  await waitFor(() => expect(again.result.current.restoring).toBe(false));
  expect(again.result.current.draft).toBeUndefined();
  expect(apiPost).not.toHaveBeenCalled();
});
