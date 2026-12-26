import { StrictMode } from "react";
import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { AudioRecorder } from "./audio-recorder";

class FakeRecorder {
  static instances: FakeRecorder[] = [];
  static isTypeSupported() {
    return true;
  }
  state = "inactive";
  ondataavailable: ((e: { data: Blob }) => void) | null = null;
  onerror: (() => void) | null = null;
  onstop: (() => void) | null = null;
  constructor() {
    FakeRecorder.instances.push(this);
  }
  start() {
    this.state = "recording";
  }
  stop() {
    this.state = "inactive";
    this.ondataavailable?.({ data: new Blob(["take"]) });
    this.onstop?.();
  }
}

class FakeAudioContext {
  state = "running";
  createMediaStreamSource() {
    return { connect() {} };
  }
  createAnalyser() {
    return { fftSize: 0, frequencyBinCount: 0, getByteFrequencyData() {} };
  }
  close() {
    return Promise.resolve();
  }
}

describe("AudioRecorder", () => {
  let grant: (stream: unknown) => void;
  let getUserMedia: ReturnType<typeof vi.fn>;

  beforeEach(() => {
    // jsdom has no canvas. Chrome covers the actual recording animation.
    vi.spyOn(HTMLCanvasElement.prototype, "getContext").mockReturnValue(null);
    FakeRecorder.instances = [];
    getUserMedia = vi.fn(
      () =>
        new Promise((resolve) => {
          grant = resolve;
        }),
    );
    vi.stubGlobal("MediaRecorder", FakeRecorder);
    vi.stubGlobal("AudioContext", FakeAudioContext);
    Object.defineProperty(navigator, "mediaDevices", {
      configurable: true,
      value: { getUserMedia },
    });
  });

  afterEach(() => {
    cleanup();
    vi.restoreAllMocks();
    vi.unstubAllGlobals();
  });

  it("records in Strict Mode and releases the microphone even if the stream ends", async () => {
    const save = vi.fn();
    const stop = vi.fn();
    render(<StrictMode><AudioRecorder onRecorded={save} onInterrupted={vi.fn()} /></StrictMode>);
    fireEvent.click(screen.getByRole("button", { name: "Start recording" }));
    expect(screen.getByRole("button", { name: "Start recording" })).toBeDisabled();
    await act(async () => grant({ getTracks: () => [{ stop }] }));
    expect(screen.getByRole("button", { name: "Stop recording" })).toBeEnabled();
    act(() => FakeRecorder.instances[0].stop());
    expect(screen.getByRole("button", { name: "Start recording" })).toBeEnabled();
    expect(save).toHaveBeenCalledOnce();
    expect(stop).toHaveBeenCalledOnce();
  });

  it.each(["navigate", "stop then navigate", "device error"])(
    "keeps the final chunk locally exactly once after %s", async scenario => {
      const save = vi.fn();
      const interrupted = vi.fn();
      const stopTrack = vi.fn();
      const view = render(<AudioRecorder onRecorded={save} onInterrupted={interrupted} />);
      fireEvent.click(screen.getByRole("button", { name: "Start recording" }));
      await act(async () => grant({ getTracks: () => [{ stop: stopTrack }] }));
      const recorder = FakeRecorder.instances[0];
      recorder.stop = vi.fn(() => { recorder.state = "inactive"; });
      recorder.ondataavailable?.({ data: new Blob(["head"]) });
      if (scenario === "stop then navigate") fireEvent.click(screen.getByRole("button", { name: "Stop recording" }));
      if (scenario === "device error") act(() => recorder.onerror?.());
      else view.unmount();
      expect(stopTrack).toHaveBeenCalledOnce();
      expect(recorder.stop).toHaveBeenCalledOnce();
      expect(interrupted).not.toHaveBeenCalled();
      recorder.ondataavailable?.({ data: new Blob(["tail"]) });
      recorder.onstop?.();
      recorder.onstop?.();
      expect(interrupted).toHaveBeenCalledOnce();
      expect(interrupted.mock.calls[0][0].size).toBe(8);
      expect(save).not.toHaveBeenCalled();
    },
  );

  it("does not start a second take before the previous stop event or save an empty take", async () => {
    const save = vi.fn();
    render(<AudioRecorder onRecorded={save} onInterrupted={vi.fn()} />);
    const button = screen.getByRole("button", { name: "Start recording" });
    fireEvent.click(button);
    await act(async () => grant({ getTracks: () => [{ stop: vi.fn() }] }));
    const first = FakeRecorder.instances[0];
    first.stop = () => { first.state = "inactive"; };
    fireEvent.click(button);
    fireEvent.click(button);
    expect(getUserMedia).toHaveBeenCalledOnce();
    act(() => first.onstop?.());
    expect(save).not.toHaveBeenCalled();
    expect(screen.getByRole("alert")).toHaveTextContent(/empty/i);
  });

  it("opens one recorder when the button is clicked again during the permission prompt", async () => {
    const onRecorded = vi.fn();
    render(<AudioRecorder onRecorded={onRecorded} onInterrupted={vi.fn()} />);
    const button = screen.getByRole("button", { name: "Start recording" });

    fireEvent.click(button);
    fireEvent.click(button);
    fireEvent.click(button);
    expect(getUserMedia).toHaveBeenCalledTimes(1);

    await act(async () => {
      grant({ getTracks: () => [{ stop() {} }] });
    });
    expect(FakeRecorder.instances).toHaveLength(1);

    fireEvent.click(screen.getByRole("button", { name: "Stop recording" }));
    expect(onRecorded).toHaveBeenCalledTimes(1);
  });
});
