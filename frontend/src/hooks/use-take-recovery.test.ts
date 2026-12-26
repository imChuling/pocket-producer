import { act, cleanup, renderHook, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import * as store from "@/lib/take-store";
import { apiPost } from "@/lib/api";
import { useTakeRecovery } from "./use-take-recovery";

const auth = vi.hoisted(() => ({ currentUser: { uid: "original" } }));
vi.mock("@/lib/firebase", () => ({ auth }));
vi.mock("@/lib/api", () => ({
  apiFetch: vi.fn().mockResolvedValue({ state: "missing" }),
  apiPost: vi.fn().mockResolvedValue({ fragment_id: "saved" }),
}));
afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  vi.clearAllMocks();
  auth.currentUser.uid = "original";
});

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

function denyStorage() {
  vi.spyOn(store, "recoverTakes").mockRejectedValue(new Error("blocked"));
  vi.spyOn(store, "keepTake").mockRejectedValue(new Error("quota"));
}

async function reopen(owner: string) {
  const view = openCapture(owner);
  await waitFor(() => expect(view.result.current.restoring).toBe(false));
  return view;
}

const take = () => new Blob(["take"], { type: "audio/webm" });

it("recovers a failed normal save in this tab for the original account only", async () => {
  denyStorage();
  vi.mocked(apiPost).mockRejectedValueOnce(new Error("offline"));
  const first = await reopen("original");
  await act(async () => first.result.current.record(take()));
  const failed = first.result.current.draft!;
  expect(failed.local).toBe(false);
  first.unmount();

  auth.currentUser.uid = "other";
  const other = await reopen("other");
  expect(other.result.current.draft).toBeUndefined();
  other.unmount();
  auth.currentUser.uid = "original";
  const back = await reopen("original");
  expect(back.result.current.draft?.file).toBe(failed.file);
  expect(apiPost).toHaveBeenCalledOnce();
  await act(async () => back.result.current.retry());
  const form = vi.mocked(apiPost).mock.calls[1][1] as FormData;
  expect(form.get("take_id")).toBe(failed.id);
  expect(form.get("file")).toBe(failed.file);
  expect(apiPost).toHaveBeenCalledTimes(2);
  back.unmount();
  expect((await reopen("original")).result.current.draft).toBeUndefined();
});

it.each(["failure", "success"])("handles a late %s after Capture reopens", async outcome => {
  denyStorage();
  auth.currentUser.uid = outcome;
  let settle!: () => void;
  vi.mocked(apiPost).mockImplementationOnce(() => new Promise((resolve, reject) => {
    settle = () => outcome === "failure" ? reject(new Error("offline")) : resolve({ fragment_id: "stored" });
  }));
  const first = await reopen(outcome);
  let saving!: Promise<void>;
  await act(async () => { saving = first.result.current.record(take()); });
  first.unmount();
  const back = await reopen(outcome);
  expect(back.result.current.draft).toBeUndefined();
  await act(async () => { settle(); await saving; });
  if (outcome === "failure") {
    expect(back.result.current.draft?.file.size).toBe(4);
    await act(async () => back.result.current.discard());
  }
  expect(back.result.current.draft).toBeUndefined();
  expect(apiPost).toHaveBeenCalledOnce();
  back.unmount();
  expect((await reopen(outcome)).result.current.draft).toBeUndefined();
});

it("retains a take if the account changes during a failed local write", async () => {
  auth.currentUser.uid = "before";
  denyStorage();
  vi.mocked(store.keepTake).mockImplementationOnce(async () => {
    auth.currentUser.uid = "after";
    throw new Error("quota");
  });
  const first = await reopen("before");
  await act(async () => first.result.current.record(take()));
  first.unmount();
  expect((await reopen("after")).result.current.draft).toBeUndefined();
  expect(apiPost).not.toHaveBeenCalled();
  auth.currentUser.uid = "before";
  const back = await reopen("before");
  expect(back.result.current.draft?.file.size).toBe(4);
  await act(async () => back.result.current.discard());
});

it("does not offer an in-flight retry again after navigation", async () => {
  auth.currentUser.uid = "retrying";
  denyStorage();
  let complete!: () => void;
  vi.mocked(apiPost).mockRejectedValueOnce(new Error("offline"))
    .mockImplementationOnce(() => new Promise(resolve => {
      complete = () => resolve({ fragment_id: "stored" });
    }));
  const first = await reopen("retrying");
  await act(async () => first.result.current.record(take()));
  let retry!: Promise<void>;
  await act(async () => { retry = first.result.current.retry(); });
  first.unmount();
  const back = await reopen("retrying");
  expect(back.result.current.draft).toBeUndefined();
  await act(async () => { complete(); await retry; });
  expect(back.result.current.draft).toBeUndefined();
  expect(apiPost).toHaveBeenCalledTimes(2);
});

it.each(["blocked", "restored"])("keeps the selected take across a failed retry and remount (%s storage)", async mode => {
  auth.currentUser.uid = mode;
  denyStorage();
  const drop = vi.spyOn(store, "forgetTake").mockResolvedValue(undefined);
  const first = await reopen(mode);
  let fail!: () => void;
  vi.mocked(apiPost).mockImplementationOnce(() => new Promise((_, reject) => {
    fail = () => reject(new Error("late"));
  })).mockRejectedValueOnce(new Error("second")).mockRejectedValueOnce(new Error("retry"));
  let pending!: Promise<void>;
  await act(async () => { pending = first.result.current.record(take()); });
  first.unmount();
  const next = await reopen(mode);
  await act(async () => next.result.current.record(new Blob(["second"])));
  const selected = next.result.current.draft!;
  await act(async () => { fail(); await pending; });
  expect(next.result.current.draft?.id).toBe(selected.id);
  if (mode === "restored") {
    vi.mocked(store.keepTake).mockResolvedValueOnce("ok");
    vi.mocked(store.recoverTakes).mockResolvedValue([selected]);
  }
  await act(async () => next.result.current.retry());
  expect(next.result.current.draft?.id).toBe(selected.id);
  next.unmount();
  const back = await reopen(mode);
  expect(back.result.current.draft).toMatchObject({ id: selected.id, local: mode === "restored" });
  expect(back.result.current.draft?.file).toBe(selected.file);
  await act(async () => back.result.current.discard());
  expect(drop).toHaveBeenCalledTimes(mode === "restored" ? 1 : 0);
  expect(back.result.current.draft?.file.size).toBe(4);
  await act(async () => back.result.current.discard());
  expect(back.result.current.draft).toBeUndefined();
  expect(apiPost).toHaveBeenCalledTimes(3);
});

it("keeps the first memory draft ahead of a later persistent draft", async () => {
  auth.currentUser.uid = "mixed";
  denyStorage();
  const drop = vi.spyOn(store, "forgetTake").mockResolvedValue(undefined);
  const first = await reopen("mixed");
  await act(async () => first.result.current.interrupt(take()));
  const selected = first.result.current.draft!;
  vi.mocked(store.keepTake).mockResolvedValueOnce("ok");
  await act(async () => first.result.current.interrupt(new Blob(["later"])));
  const later = vi.mocked(store.keepTake).mock.calls[1][0];
  vi.mocked(store.recoverTakes).mockResolvedValue([later]);
  first.unmount();
  const back = await reopen("mixed");
  expect(back.result.current.draft?.id).toBe(selected.id);
  await act(async () => back.result.current.discard());
  expect(back.result.current.draft?.id).toBe(later.id);
  await act(async () => back.result.current.discard());
  expect(drop).toHaveBeenCalledOnce();
});

it.each(["during", "after"])("delivers confirmation %s a new Capture view's storage read", async timing => {
  auth.currentUser.uid = timing;
  vi.spyOn(store, "recoverTakes").mockResolvedValue([]);
  const keep = vi.spyOn(store, "keepTake").mockResolvedValue("ok");
  const remove = vi.spyOn(store, "forgetTake").mockResolvedValue(undefined);
  let confirm!: () => void;
  vi.mocked(apiPost).mockImplementationOnce(() => new Promise(resolve => {
    confirm = () => resolve({ fragment_id: "arrived" });
  }));
  const first = await reopen(timing);
  let pending!: Promise<void>;
  await act(async () => { pending = first.result.current.record(take()); });
  const stored = keep.mock.calls[0][0];
  first.unmount();
  let read!: () => void;
  vi.mocked(store.recoverTakes).mockImplementationOnce(() => new Promise(resolve => {
    read = () => resolve([stored]);
  }));
  const currentSaved = vi.fn();
  const current = renderHook(() => useTakeRecovery(timing, currentSaved, notify));
  const otherSaved = vi.fn();
  const other = renderHook(() => useTakeRecovery("different", otherSaved, notify));
  if (timing === "after") await act(async () => read());
  await act(async () => { confirm(); await pending; });
  if (timing === "during") await act(async () => read());
  expect(current.result.current.draft).toBeUndefined();
  expect(currentSaved).toHaveBeenCalledExactlyOnceWith("arrived");
  expect(otherSaved).not.toHaveBeenCalled();
  expect(other.result.current.draft).toBeUndefined();
  expect(saved).not.toHaveBeenCalled();
  expect(remove).toHaveBeenCalledOnce();
  expect(apiPost).toHaveBeenCalledOnce();
});

it("reserves the selected draft during retry, then restores it ahead of the other draft", async () => {
  auth.currentUser.uid = "reserved";
  denyStorage();
  const first = await reopen("reserved");
  await act(async () => first.result.current.interrupt(take()));
  const selected = first.result.current.draft!;
  await act(async () => first.result.current.interrupt(new Blob(["later"])));
  let reject!: () => void;
  vi.mocked(apiPost).mockImplementationOnce(() => new Promise((_, fail) => {
    reject = () => fail(new Error("offline"));
  }));
  let retry!: Promise<void>;
  await act(async () => { retry = first.result.current.retry(); });
  first.unmount();
  const back = await reopen("reserved");
  expect(back.result.current.draft).toBeUndefined();
  await act(async () => { reject(); await retry; });
  expect(back.result.current.draft?.id).toBe(selected.id);
  await act(async () => back.result.current.discard());
  expect(back.result.current.draft?.file.size).toBe(5);
  await act(async () => back.result.current.discard());
  expect(apiPost).toHaveBeenCalledOnce();
});

it("a late success refreshes the current view without clearing another unsaved recording", async () => {
  auth.currentUser.uid = "overlap";
  denyStorage();
  let confirm!: () => void;
  vi.mocked(apiPost).mockImplementationOnce(() => new Promise(resolve => {
    confirm = () => resolve({ fragment_id: "first" });
  }));
  const first = await reopen("overlap");
  let pending!: Promise<void>;
  await act(async () => { pending = first.result.current.record(take()); });
  first.unmount();
  const back = await reopen("overlap");
  await act(async () => back.result.current.interrupt(new Blob(["later"])));
  const later = back.result.current.draft!;
  await act(async () => { confirm(); await pending; });
  expect(saved).toHaveBeenCalledExactlyOnceWith("first");
  expect(back.result.current.draft?.file).toBe(later.file);
  back.unmount();
  const again = await reopen("overlap");
  expect(again.result.current.draft?.id).toBe(later.id);
  await act(async () => again.result.current.discard());
  expect(apiPost).toHaveBeenCalledOnce();
});
