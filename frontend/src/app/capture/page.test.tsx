import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import * as store from "@/lib/take-store";
import CapturePage from "./page";

const env = vi.hoisted(() => ({ user: { uid: "musician" }, fetch: vi.fn(), post: vi.fn() }));
vi.mock("@/lib/firebase", () => ({ auth: { get currentUser() { return env.user; } } }));
vi.mock("next/navigation", () => ({ useRouter: () => ({ replace: vi.fn() }) }));
vi.mock("@/hooks/use-auth", () => ({ useAuth: () => ({ user: env.user, loading: false }) }));
vi.mock("@/lib/api", () => ({ apiFetch: env.fetch, apiPost: env.post }));
vi.mock("@/components/audio-recorder", () => ({
  AudioRecorder: ({ onRecorded }: { onRecorded: (blob: Blob) => void }) =>
    <button onClick={() => onRecorded(new Blob(["take"], { type: "audio/webm" }))}>Record take</button>,
}));
vi.mock("@/components/audiotool-importer", () => ({ AudiotoolImporter: () => null }));
vi.mock("@/components/file-dropzone", () => ({ FileDropzone: () => null }));
vi.mock("@/components/match-mode-selector", () => ({ MatchModeSelector: () => null }));
vi.mock("@/components/guided-tour", () => ({ GuidedTour: () => null }));
vi.mock("@/components/fragment-card", () => ({
  FragmentCard: ({ fragment }: { fragment: { title: string } }) => <p>{fragment.title}</p>,
}));
afterEach(() => { cleanup(); vi.restoreAllMocks(); env.user = { uid: "musician" }; env.fetch.mockReset(); env.post.mockReset(); });

it("can retry the original take after a failed save without recording it again", async () => {
  env.fetch.mockResolvedValue({ fragments: [] });
  env.post.mockRejectedValueOnce(new Error("offline")).mockResolvedValueOnce({ fragment_id: "take" });
  render(<CapturePage />);
  fireEvent.click(screen.getByRole("button", { name: "Record take" }));
  const retry = await screen.findByRole("button", { name: "Retry save" });
  const file = env.post.mock.calls[0][1].get("file");
  const key = env.post.mock.calls[0][1].get("take_id");
  expect(key).toMatch(/^[a-f0-9-]{36}$/);
  fireEvent.click(retry);
  expect(await screen.findByText(/Saved to your library/i)).toBeInTheDocument();
  expect(env.post.mock.calls[1][1].get("file")).toBe(file);
  expect(env.post.mock.calls[1][1].get("take_id")).toBe(key);
  expect(screen.queryByRole("button", { name: "Retry save" })).toBeNull();
});

it("returns to the newest page after capturing from deep in the library", async () => {
  let saved = false;
  env.fetch.mockImplementation(async (path: string) => path.includes("before=older")
    ? { fragments: [{ _id: "2", title: "Old sketch" }] }
    : { fragments: [{ _id: saved ? "3" : "1", title: saved ? "New idea" : "First" }], next_cursor: "older" });
  env.post.mockImplementation(async () => { saved = true; return { fragment_id: "3" }; });
  render(<CapturePage />);
  fireEvent.click(await screen.findByRole("button", { name: "Older fragments" }));
  expect(await screen.findByText("Old sketch")).toBeInTheDocument();
  fireEvent.change(screen.getByRole("textbox"), { target: { value: "New idea" } });
  fireEvent.click(screen.getByRole("button", { name: "Send" }));
  expect(await screen.findByRole("link", { name: "Show latest capture" })).toHaveAttribute("href", "#fragment-3");
  expect(screen.getByText("New idea", { selector: "p" })).toBeInTheDocument();
  expect(screen.getByRole("link", { name: /projects/i })).toHaveAttribute("href", "/projects");
  expect(env.fetch).toHaveBeenCalledTimes(3);
});

it("resolves a dropped acknowledgment by receipt without uploading twice", async () => {
  env.fetch.mockImplementation(async (path: string) => path.startsWith("/ingest/")
    ? { state: "saved", fragment_id: "from-receipt" } : { fragments: [] });
  env.post.mockRejectedValueOnce(new Error("lost response"));
  render(<CapturePage />);
  fireEvent.click(screen.getByRole("button", { name: "Record take" }));
  expect(await screen.findByText(/Saved to your library/i)).toBeInTheDocument();
  expect(env.post).toHaveBeenCalledTimes(1);
  expect(screen.queryByRole("button", { name: "Retry save" })).toBeNull();
});

it("checks the restored take on reconnect and clears it without resubmission", async () => {
  const take = { owner: "musician", id: crypto.randomUUID(), file: new File(["a"], "a.webm"), created: 1 };
  const read = vi.spyOn(store, "recoverTakes").mockResolvedValue([take]);
  const remove = vi.spyOn(store, "forgetTake").mockResolvedValue(undefined);
  let online = false;
  env.fetch.mockImplementation(async (path: string) => path.startsWith("/ingest/")
    ? online ? { state: "saved", fragment_id: "ok" } : { state: "missing" }
    : { fragments: [] });
  render(<CapturePage />);
  expect(await screen.findByText("Download take")).toBeInTheDocument();
  expect(read).toHaveBeenCalledWith("musician");
  await waitFor(() => expect(env.fetch).toHaveBeenCalledWith("/ingest/" + take.id, expect.anything()));
  online = true;
  fireEvent(window, new Event("online"));
  expect(await screen.findByText(/Saved to your library/)).toBeInTheDocument();
  expect(remove).toHaveBeenCalledOnce();
  expect(env.post).not.toHaveBeenCalled();
});

it("never posts a recording under an account selected during local persistence", async () => {
  env.fetch.mockResolvedValue({ fragments: [] });
  const keep = vi.spyOn(store, "keepTake").mockImplementation(async take => {
    env.user = { uid: "other" };
    return take.id;
  });
  render(<CapturePage />);
  fireEvent.click(screen.getByRole("button", { name: "Record take" }));
  await waitFor(() => expect(keep).toHaveBeenCalledOnce());
  expect(keep.mock.calls[0][0].owner).toBe("musician");
  expect(env.post).not.toHaveBeenCalled();
});

it("lands on the library once its content is available after navigating from Projects", async () => {
  const scroll = vi.fn();
  const original = HTMLElement.prototype.scrollIntoView;
  const previous = location.href;
  try {
    history.replaceState(null, "", "/capture#library");
    HTMLElement.prototype.scrollIntoView = scroll;
    env.fetch.mockResolvedValue({ fragments: [{ _id: "f", title: "Piano", status: "ready" }] });
    render(<CapturePage />);
    expect(scroll).not.toHaveBeenCalled();
    await screen.findByText("Piano");
    await waitFor(() => expect(scroll).toHaveBeenCalledTimes(1));
    expect(scroll.mock.contexts[0]).toBe(document.getElementById("library"));
  } finally {
    HTMLElement.prototype.scrollIntoView = original;
    history.replaceState(null, "", previous);
  }
});
