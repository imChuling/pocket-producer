import { afterEach, beforeEach, expect, it, vi } from "vitest";

const { apiPost, auth } = vi.hoisted(() => ({
  apiPost: vi.fn(), auth: { currentUser: { uid: "first" } },
}));
vi.mock("./api", () => ({ apiPost }));
vi.mock("./firebase", () => ({ auth }));

import { sendFeedbackQueued } from "./ranking-api";

function enqueue(id: number, owner = "first") {
  sendFeedbackQueued({
    request_id: String(id), project_id: "p", fragment_id: "f",
    event: "preview", rank_position: 1, model_id: "rules-v1",
  }, owner);
}

beforeEach(() => {
  vi.useFakeTimers();
  auth.currentUser.uid = "first";
  apiPost.mockReset().mockResolvedValue({});
});
afterEach(() => vi.useRealTimers());

it("does not retry a different musician's events or accept stale callbacks", async () => {
  apiPost.mockRejectedValueOnce(new Error("offline"));
  enqueue(0);
  await vi.advanceTimersByTimeAsync(0);
  auth.currentUser.uid = "second";
  await vi.advanceTimersByTimeAsync(5000);
  enqueue(1);
  enqueue(2, "second");
  await vi.advanceTimersByTimeAsync(0);
  expect(apiPost.mock.calls.map(([, e]) => e.request_id)).toEqual(["0", "2"]);
});

it("keeps the first waiting event when 200 more arrive during a send", async () => {
  for (let i = 0; i <= 200; i++) enqueue(i);
  await vi.advanceTimersByTimeAsync(0);
  expect(apiPost.mock.calls.map(([, e]) => Number(e.request_id)))
    .toEqual(Array.from({ length: 201 }, (_, i) => i));
});

it("honors retry delays even when more feedback arrives", async () => {
  apiPost.mockRejectedValueOnce(new Error("offline"));
  enqueue(0);
  await vi.advanceTimersByTimeAsync(1);
  enqueue(1);
  const attempts = apiPost.mock.calls.length;
  await vi.advanceTimersByTimeAsync(5000);
  expect(attempts).toBe(1);
  expect(apiPost.mock.calls.map(([, e]) => e.request_id)).toEqual(["0", "0", "1"]);
});
