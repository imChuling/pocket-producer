import { StrictMode } from "react";
import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { Fragment } from "@/types";

const apiPost = vi.fn();
vi.mock("@/lib/api", () => ({
  apiFetch: vi.fn(),
  apiPost: (...args: unknown[]) => apiPost(...args),
}));

// Child components import the auth client at module load; keep tests off Firebase.
vi.mock("@/lib/firebase", () => ({ getIdToken: vi.fn(async () => "token") }));

import { FragmentCard } from "./index";

afterEach(() => {
  cleanup();
  apiPost.mockReset();
  vi.unstubAllGlobals();
});

const textFragment: Fragment = {
  _id: "f1",
  user_id: "u1",
  type: "text",
  title: "Rain line",
  text: "rain on the window",
  tags: [],
  emotions: [],
  themes: [],
  created_at: "2026-07-01T00:00:00Z",
  status: "ready",
} as Fragment;

it("plays a saved recording during analysis in Strict Mode and carries its id to Audiotool", async () => {
  const play = vi.fn();
  vi.stubGlobal("Audio", class { play = play; pause = vi.fn(); });
  vi.stubGlobal("URL", class extends URL {
    static createObjectURL() { return "blob:audio"; }
    static revokeObjectURL() {}
  });
  vi.stubGlobal("fetch", vi.fn(async () => new Response(new Blob(["sound"]))));
  render(<StrictMode><FragmentCard fragment={{
    ...textFragment, type: "audio", audio_url: "/audio/f1", status: "processing",
  }} /></StrictMode>);
  await userEvent.click(screen.getByRole("button", { name: "Play" }));
  await waitFor(() => expect(play).toHaveBeenCalledOnce());
  expect(screen.getByRole("link", { name: /audiotool/i })).toHaveAttribute("href", "/audiotool?fragment_id=f1");
});

it("seeks a paused take using the native touch and keyboard slider", async () => {
  const player = { currentTime: 0, duration: 8, play: vi.fn(), pause: vi.fn(), onloadedmetadata: vi.fn() };
  vi.stubGlobal("Audio", class { constructor() { return player; } });
  vi.stubGlobal("URL", class extends URL {
    static createObjectURL() { return "blob:take"; }
    static revokeObjectURL() {}
  });
  vi.stubGlobal("fetch", vi.fn(async () => new Response(new Blob(["take"]))));
  render(<FragmentCard fragment={{ ...textFragment, type: "audio", audio_url: "/take" }} />);
  await userEvent.click(screen.getByRole("button", { name: "Play" }));
  act(() => player.onloadedmetadata());
  await userEvent.click(screen.getByRole("button", { name: "Pause" }));
  const slider = screen.getByRole("slider", { name: /seek/i });
  fireEvent.change(slider, { target: { value: "3.5" } });
  expect(player.currentTime).toBe(3.5);
  expect(screen.getByRole("button", { name: "Play" })).toBeInTheDocument();
});

it("gives the next audition or recording exclusive use of playback", async () => {
  const play = vi.fn();
  const pause = vi.fn();
  vi.stubGlobal("Audio", class { play = play; pause = pause; });
  vi.stubGlobal("URL", class extends URL {
    static createObjectURL() { return "blob:audio"; }
    static revokeObjectURL() {}
  });
  vi.stubGlobal("fetch", vi.fn(async () => new Response(new Blob(["sound"]))));
  render(<>{["a", "b"].map(id => (
    <FragmentCard key={id} fragment={{ ...textFragment, _id: id, type: "audio", audio_url: id }} />
  ))}</>);
  const [a, b] = screen.getAllByRole("button", { name: "Play" });
  await userEvent.click(a);
  await userEvent.click(b);
  expect(play).toHaveBeenCalledTimes(2);
  expect(pause).toHaveBeenCalledOnce();
  expect(screen.getAllByRole("button", { name: "Pause" })).toHaveLength(1);
  act(() => { window.dispatchEvent(new Event("pp:stop-auditions")); });
  expect(pause).toHaveBeenCalledTimes(2);
  expect(screen.queryByRole("button", { name: "Pause" })).toBeNull();
});

describe("FragmentCard delete", () => {
  it("keeps the recording and sends no request if deletion is cancelled", async () => {
    const confirm = vi.fn(() => false);
    vi.stubGlobal("confirm", confirm);
    const onDeleted = vi.fn();
    render(<FragmentCard fragment={{ ...textFragment, type: "audio", audio_url: "/take" }} onDeleted={onDeleted} />);
    const button = screen.getByRole("button", { name: /delete fragment/i });

    await userEvent.click(button);

    expect(confirm).toHaveBeenCalledOnce();
    expect(confirm).toHaveBeenCalledWith(expect.stringMatching(/permanently delete.*Rain line.*Library/i));
    expect(confirm).toHaveBeenCalledWith(expect.stringMatching(/original recording will be deleted/i));
    expect(confirm).toHaveBeenCalledWith(expect.stringContaining("cannot be undone"));
    expect(apiPost).not.toHaveBeenCalled();
    expect(onDeleted).not.toHaveBeenCalled();
    expect(button).toBeVisible();
  });

  it("deletes only the confirmed fragment, including when activated by keyboard", async () => {
    const confirm = vi.fn(() => true);
    vi.stubGlobal("confirm", confirm);
    apiPost.mockResolvedValueOnce({});
    const onDeleted = vi.fn();
    render(<FragmentCard fragment={textFragment} onDeleted={onDeleted} />);

    screen.getByRole("button", { name: /delete fragment/i }).focus();
    await userEvent.keyboard("{Enter}");

    expect(confirm).toHaveBeenCalledOnce();
    expect(apiPost).toHaveBeenCalledExactlyOnceWith("/fragments/f1/delete", {});
    expect(onDeleted).toHaveBeenCalledOnce();
  });

  it("says so when a delete fails", async () => {
    vi.stubGlobal("confirm", () => true);
    apiPost.mockRejectedValueOnce(new Error("network"));
    const onDeleted = vi.fn();
    render(<FragmentCard fragment={textFragment} onDeleted={onDeleted} />);

    await userEvent.click(screen.getByRole("button", { name: /delete fragment/i }));

    expect(await screen.findByRole("alert")).toHaveTextContent(/could not delete/i);
    expect(onDeleted).not.toHaveBeenCalled();
  });
});

describe("FragmentCard analysis status", () => {
  it("shows a stopped analysis as failed instead of processing forever", () => {
    render(
      <FragmentCard
        fragment={{
          ...textFragment,
          status: "processing",
          pipeline_step: "Analyzing emotions and themes...",
          analysis_stalled: true,
        }}
      />,
    );

    expect(screen.getByText("Processing failed")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /reanalyze fragment/i })).toBeEnabled();
  });

  it("keeps a running analysis in progress", () => {
    render(
      <FragmentCard
        fragment={{
          ...textFragment,
          status: "processing",
          pipeline_step: "Analyzing emotions and themes...",
          analysis_stalled: false,
        }}
      />,
    );

    expect(screen.queryByText("Processing failed")).not.toBeInTheDocument();
  });
});

it("shows measured intervals separately from structure and does not assume a key", async () => {
  render(<FragmentCard fragment={{
    ...textFragment, type: "audio", text: "", audio_url: "/clip",
    audio_features: { pitch_evidence: {
      pitch_classes: ["E", "A"], intervals: [7, 5, -5], repetition: false, preview_sec: 3.24,
    } },
  }} />);
  await userEvent.click(screen.getByText("Pitch analysis"));
  expect(screen.getByText(/E, A/)).toBeVisible();
  expect(screen.getByText(/\+7, \+5, −5 semitones/)).toBeVisible();
  expect(screen.getByText(/Key undetermined/)).toBeVisible();
});

it("explains competing attack and tracker rates without a confident BPM badge", async () => {
  render(<FragmentCard fragment={{
    ...textFragment, type: "audio", text: "", audio_url: "/clip",
    audio_features: { rhythm: {
      confidence: "ambiguous", pulse_bpm: 119.4, tracker_bpm: 39.8,
    } },
  }} />);
  expect(screen.queryByText("39.8 BPM")).not.toBeInTheDocument();
  await userEvent.click(screen.getByText(/Tempo uncertain/));
  expect(screen.getByText(/119.4 attacks per minute/)).toBeVisible();
  expect(screen.getByText(/39.8 BPM/)).toBeVisible();
});

it("explains varying timing without assigning a tempo to a free performance", async () => {
  render(<FragmentCard fragment={{
    ...textFragment, type: "audio", text: "", audio_url: "/clip",
    audio_features: { rhythm: {
      confidence: "low", reason: "timing_varies", tracker_bpm: 110, pulse_bpm: null,
    } },
  }} />);
  await userEvent.click(screen.getByText("Tempo uncertain"));
  expect(screen.getByText(/Timing varies/)).toBeVisible();
  expect(screen.queryByText("110 BPM")).not.toBeInTheDocument();
});

it("distinguishes a partial beat grid from a tempo for the whole recording", async () => {
  render(<FragmentCard fragment={{
    ...textFragment, type: "audio", text: "", audio_url: "/clip",
    audio_features: { rhythm: {
      confidence: "low", reason: "partial_grid", tracker_bpm: 86, pulse_bpm: null,
    } },
  }} />);
  await userEvent.click(screen.getByText("Tempo uncertain"));
  expect(screen.getByText(/only part of this take/)).toBeVisible();
  expect(screen.queryByText("86 BPM")).not.toBeInTheDocument();
});

it("only requests experimental fits on demand and requires confirmation", async () => {
  const { apiFetch } = await import("@/lib/api");
  const audio = { ...textFragment, type: "audio" as const, audio_url: "/audio/f1" };
  const { rerender } = render(<FragmentCard fragment={audio} />);
  expect(screen.queryByText("Find what fits")).toBeNull();
  const update = vi.fn();
  rerender(<FragmentCard fragment={{ ...audio, model_first: true }} onUpdated={update} />);
  vi.mocked(apiFetch).mockResolvedValueOnce({ fits: [
    { id: "f2", title: "Piano", can_pair: true }, { id: "f3", title: "Bass", can_pair: false },
  ] });
  expect(apiFetch).not.toHaveBeenCalled();
  await userEvent.click(screen.getByText("Find what fits"));
  expect(apiFetch).toHaveBeenCalledWith("/fragments/f1/fits");
  expect(apiPost).not.toHaveBeenCalled();
  expect(screen.getAllByText("Create project")).toHaveLength(1);
  apiPost.mockResolvedValueOnce({ project_id: "pair" });
  await userEvent.click(screen.getByText("Create project"));
  expect(apiPost).toHaveBeenCalledWith("/fragments/f1/fits/project", { partner_id: "f2" });
  expect(update).toHaveBeenCalledOnce();
  expect(screen.getByText("Open project").getAttribute("href")).toBe("/projects/pair");
});
