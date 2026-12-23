import { describe, expect, it, vi } from "vitest";

import { describeSessionAudio, extractSessionAudio, needsSessionAudio } from "./session-audio";
import type { NexusDocumentPort } from "@/types/audiotool";

function fakeDocument(
  regions: {
    id: string;
    sampleRef: string | { entityId: string };
    positionTicks?: number;
    durationTicks?: number;
  }[],
  samples: { id: string; sampleName: string }[],
): NexusDocumentPort {
  const entities = [
    ...regions.map((r) => ({
      id: r.id,
      entityType: "audioRegion",
      fields: {
        sample: { value: r.sampleRef },
        ...(r.positionTicks !== undefined
          ? {
              region: {
                fields: {
                  positionTicks: { value: r.positionTicks },
                  durationTicks: { value: r.durationTicks ?? 0 },
                },
              },
            }
          : {}),
      },
    })),
    ...samples.map((s) => ({
      id: s.id,
      entityType: "sample",
      fields: { sampleName: { value: s.sampleName } },
    })),
  ];
  return {
    start: vi.fn(async () => {}),
    stop: vi.fn(async () => {}),
    queryEntities: {
      ofTypes: (...types: string[]) => ({
        get: () => entities.filter((e) => types.includes(e.entityType)),
      }),
    },
  };
}

describe("extractSessionAudio", () => {
  it("passes cancellation through to an active Nexus download", async () => {
    const doc = fakeDocument(
      [{ id: "r", sampleRef: "s", positionTicks: 0 }],
      [{ id: "s", sampleName: "samples/piano" }],
    );
    const controller = new AbortController();
    const download = vi.fn(async () => new Blob(["audio"]));
    const request = extractSessionAudio(doc, { download }, {
      backendUrl: "/embed", authToken: "tok", modelId: "fusion-5sig-v1", signal: controller.signal,
    });
    controller.abort();
    await expect(request).rejects.toMatchObject({ name: "AbortError" });
    expect(download).toHaveBeenCalledWith("samples/piano", { format: "wav" }, controller.signal);
  });

  it("avoids a download during warmup but allows a retry after the hint expires", async () => {
    const { noteAudioWarmup } = await import("../model-warmup");
    const doc = fakeDocument(
      [{ id: "r", sampleRef: "s", positionTicks: 0 }],
      [{ id: "s", sampleName: "samples/piano" }],
    );
    const download = vi.fn(async () => new Blob(["audio"]));
    const options = { backendUrl: "/embed", authToken: "tok", modelId: "fusion-5sig-v1" };
    vi.useFakeTimers();
    vi.stubGlobal("fetch", vi.fn(async () => Response.json({ embeddings: [[1]] })));
    try {
      noteAudioWarmup(true);
      const cold = await extractSessionAudio(doc, { download }, options);
      expect(cold.backendError).toMatch(/warming/);
      expect(download).not.toHaveBeenCalled();
      vi.advanceTimersByTime(15_000);
      await extractSessionAudio(doc, { download }, options);
      expect(download).toHaveBeenCalledOnce();
    } finally {
      noteAudioWarmup(false);
      vi.useRealTimers();
      vi.unstubAllGlobals();
    }
  });

  it("caches beat-only analysis without starving Fusion of vectors", async () => {
    const doc = fakeDocument(
      [{ id: "r", sampleRef: "s", positionTicks: 0 }],
      [{ id: "s", sampleName: "samples/piano" }],
    );
    const download = vi.fn(async () => new Blob(["wav"]));
    const options = { backendUrl: "/embed", authToken: "tok", bpm: 120, cache: new Map() };
    const fetchSpy = vi.fn<(url: string, init: { body: FormData }) => Promise<Response>>()
      .mockResolvedValueOnce(Response.json({ embeddings: [], encoded: 1, session_beats: { bpm: 120 } }))
      .mockResolvedValueOnce(Response.json({ embeddings: [[1]] }));
    vi.stubGlobal("fetch", fetchSpy);
    try {
      for (let i = 0; i < 2; i++) {
        const beats = await extractSessionAudio(doc, { download }, { ...options, modelId: "beat-fit-v1" });
        expect(beats.sessionBeats?.bpm).toBe(120);
      }
      const full = await extractSessionAudio(doc, { download }, { ...options, modelId: "fusion-5sig-v1" });
      expect(full.embeddings).toEqual([[1]]);
      expect(download).toHaveBeenCalledTimes(2);
      expect(fetchSpy.mock.calls[0][1].body.get("beats_only")).toBe("true");
      expect(fetchSpy.mock.calls[1][1].body.has("beats_only")).toBe(false);
    } finally {
      vi.unstubAllGlobals();
    }
  });

  it("reuses a complete Fusion grid for Beat Fit on the same placements", async () => {
    const doc = fakeDocument(
      [{ id: "r", sampleRef: "s", positionTicks: 0 }],
      [{ id: "s", sampleName: "samples/piano" }],
    );
    const download = vi.fn(async () => new Blob(["wav"]));
    const options = { backendUrl: "/embed", authToken: "tok", bpm: 120, cache: new Map() };
    vi.stubGlobal("fetch", vi.fn(async () =>
      Response.json({ embeddings: [[1]], chroma: [[1]], session_beats: { bpm: 120 } })));
    try {
      await extractSessionAudio(doc, { download }, { ...options, modelId: "fusion-5sig-v1" });
      const beats = await extractSessionAudio(doc, { download }, { ...options, modelId: "beat-fit-v1" });
      expect(download).toHaveBeenCalledOnce();
      expect(beats.sessionBeats?.bpm).toBe(120);
      expect(beats.embeddings).toEqual([]);
      expect(beats.chroma).toEqual([]);
    } finally {
      vi.unstubAllGlobals();
    }
  });

  it("bounds concurrent downloads and keeps placements aligned across a failed sample", async () => {
    const samples = ["a", "b", "c", "d"].map(id => ({ id, sampleName: "samples/" + id }));
    const doc = fakeDocument(samples.map(({ id }, i) => ({
      id: "r" + id, sampleRef: id, positionTicks: i * 3840,
    })), samples);
    let active = 0, peak = 0;
    const download = vi.fn(async (name: string) => {
      peak = Math.max(peak, ++active);
      await Promise.resolve();
      if (name === "samples/a") await Promise.resolve();
      active--;
      if (name === "samples/b") throw new Error("offline");
      return new Blob([name]);
    });
    const fetchSpy = vi.fn<(url: string, init: { body: FormData }) => Promise<Response>>()
      .mockResolvedValue(Response.json({ embeddings: [], encoded: 3, session_beats: { bpm: 120 } }));
    vi.stubGlobal("fetch", fetchSpy);
    try {
      const result = await extractSessionAudio(doc, { download }, {
        backendUrl: "/embed", authToken: "tok", bpm: 120, modelId: "beat-fit-v1",
      });
      expect(peak).toBe(3);
      expect(describeSessionAudio(result)).toContain("3/4");
      const form = fetchSpy.mock.calls[0][1].body;
      expect(form.getAll("files").map(file => (file as File).name))
        .toEqual(["samples_a.wav", "samples_c.wav", "samples_d.wav"]);
      expect(JSON.parse(String(form.get("placements"))).map(([p]: [{ start_beats: number }]) => p.start_beats))
        .toEqual([0, 2, 3]);
    } finally {
      vi.unstubAllGlobals();
    }
  });

  it("returns empty when document has no queryEntities", async () => {
    const doc = { start: vi.fn(), stop: vi.fn() } as unknown as NexusDocumentPort;
    const result = await extractSessionAudio(doc, { download: vi.fn() }, {
      backendUrl: "/embed",
      authToken: "tok",
    });
    expect(result.embeddings).toEqual([]);
    expect(result.sampleCount).toBe(0);
  });

  it("returns empty when there are no audio regions", async () => {
    const doc = fakeDocument([], []);
    const result = await extractSessionAudio(doc, { download: vi.fn() }, {
      backendUrl: "/embed",
      authToken: "tok",
    });
    expect(result.embeddings).toEqual([]);
  });

  it("resolves object-shaped entity references from the live SDK", async () => {
    const doc = fakeDocument(
      [{ id: "r1", sampleRef: { entityId: "s1" } }],
      [{ id: "s1", sampleName: "samples/uuid-1" }],
    );
    const download = vi.fn(async () => new Blob(["wav"]));
    const fetchMock = vi.fn(async () => ({
      ok: true,
      json: async () => ({ embeddings: [[0.1, 0.2]] }),
    }));
    vi.stubGlobal("fetch", fetchMock);
    try {
      const result = await extractSessionAudio(doc, { download }, {
        backendUrl: "/embed",
        authToken: "tok",
      });
      expect(download).toHaveBeenCalledWith("samples/uuid-1", { format: "wav" }, undefined);
      expect(result.embeddings).toEqual([[0.1, 0.2]]);
    } finally {
      vi.unstubAllGlobals();
    }
  });

  it("deduplicates samples referenced by multiple regions", async () => {
    const doc = fakeDocument(
      [
        { id: "r1", sampleRef: "s1" },
        { id: "r2", sampleRef: "s1" },
        { id: "r3", sampleRef: "s2" },
      ],
      [
        { id: "s1", sampleName: "samples/aaa" },
        { id: "s2", sampleName: "samples/bbb" },
      ],
    );
    const download = vi.fn(async () => new Blob(["wav"]));
    const fetchSpy = vi.fn(async () => ({
      ok: true,
      json: async () => ({ embeddings: [[1, 2], [3, 4]] }),
    }));
    vi.stubGlobal("fetch", fetchSpy);

    const result = await extractSessionAudio(doc, { download }, {
      backendUrl: "/embed",
      authToken: "tok",
    });

    expect(download).toHaveBeenCalledTimes(2);
    expect(download).toHaveBeenCalledWith("samples/aaa", { format: "wav" }, undefined);
    expect(download).toHaveBeenCalledWith("samples/bbb", { format: "wav" }, undefined);
    expect(result.embeddings).toEqual([[1, 2], [3, 4]]);
    expect(result.sampleCount).toBe(2);

    vi.unstubAllGlobals();
  });

  it("re-uses a complete result for the same sample set", async () => {
    const doc = fakeDocument(
      [{ id: "r1", sampleRef: "s1" }],
      [{ id: "s1", sampleName: "samples/aaa" }],
    );
    const download = vi.fn(async () => new Blob(["wav"]));
    const fetchSpy = vi.fn(async () => ({
      ok: true,
      json: async () => ({ embeddings: [[1, 2]], chroma: [[0.5]] }),
    }));
    vi.stubGlobal("fetch", fetchSpy);
    const cache = new Map();

    const first = await extractSessionAudio(doc, { download }, {
      backendUrl: "/embed",
      authToken: "tok",
      cache,
    });
    const second = await extractSessionAudio(doc, { download }, {
      backendUrl: "/embed",
      authToken: "tok",
      cache,
    });

    expect(download).toHaveBeenCalledTimes(1);
    expect(fetchSpy).toHaveBeenCalledTimes(1);
    expect(second.embeddings).toEqual(first.embeddings);
    expect(second.chroma).toEqual(first.chroma);

    vi.unstubAllGlobals();
  });

  it("does not cache a partial encode", async () => {
    const doc = fakeDocument(
      [{ id: "r1", sampleRef: "s1" }],
      [{ id: "s1", sampleName: "samples/aaa" }],
    );
    const download = vi.fn(async () => new Blob(["wav"]));
    const fetchSpy = vi.fn(async () => ({
      ok: true,
      json: async () => ({ embeddings: [[1, 2]], timed_out: true }),
    }));
    vi.stubGlobal("fetch", fetchSpy);
    const cache = new Map();

    await extractSessionAudio(doc, { download }, { backendUrl: "/embed", authToken: "tok", cache });
    await extractSessionAudio(doc, { download }, { backendUrl: "/embed", authToken: "tok", cache });

    expect(fetchSpy).toHaveBeenCalledTimes(2);
    expect(cache.size).toBe(0);

    vi.unstubAllGlobals();
  });

  it("carries chroma, encode failures and timeout from the backend", async () => {
    const doc = fakeDocument(
      [{ id: "r1", sampleRef: "s1" }],
      [{ id: "s1", sampleName: "samples/aaa" }],
    );
    const download = vi.fn(async () => new Blob(["wav"]));
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => ({
        ok: true,
        json: async () => ({
          embeddings: [[1, 2]],
          chroma: [[0, 0, 0, 0, 0, 0, 0, 0, 0, 1, 0, 0]],
          failed: [{ file: "b.wav", reason: "LibsndfileError" }],
          timed_out: true,
        }),
      })),
    );
    try {
      const result = await extractSessionAudio(doc, { download }, {
        backendUrl: "/embed",
        authToken: "tok",
      });
      expect(result.chroma).toHaveLength(1);
      expect(result.encodeFailures).toEqual([{ file: "b.wav", reason: "LibsndfileError" }]);
      expect(result.timedOut).toBe(true);
      expect(describeSessionAudio(result)).toMatch(/1 could not be encoded, encoding timed out/);
    } finally {
      vi.unstubAllGlobals();
    }
  });

  it("surfaces a backend refusal as the reason for falling back", async () => {
    const doc = fakeDocument(
      [{ id: "r1", sampleRef: "s1" }],
      [{ id: "s1", sampleName: "samples/aaa" }],
    );
    const download = vi.fn(async () => new Blob(["wav"]));
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => ({
        ok: false,
        status: 503,
        json: async () => ({ detail: "CLAP encoding is not enabled on this server" }),
      })),
    );
    try {
      const result = await extractSessionAudio(doc, { download }, {
        backendUrl: "/embed",
        authToken: "tok",
      });
      expect(result.embeddings).toEqual([]);
      expect(result.backendError).toBe("CLAP encoding is not enabled on this server");
      expect(describeSessionAudio(result)).toMatch(/not enabled/);
    } finally {
      vi.unstubAllGlobals();
    }
  });

  it("counts download failures without crashing", async () => {
    const doc = fakeDocument(
      [{ id: "r1", sampleRef: "s1" }],
      [{ id: "s1", sampleName: "samples/aaa" }],
    );
    const download = vi.fn(async () => new Error("network"));

    const result = await extractSessionAudio(doc, { download }, {
      backendUrl: "/embed",
      authToken: "tok",
    });

    expect(result.failedCount).toBe(1);
    expect(result.sampleCount).toBe(0);
    expect(result.embeddings).toEqual([]);
  });

  it("sends the project tempo and every region's position in beats", async () => {
    const doc = fakeDocument(
      [
        { id: "r1", sampleRef: "s1", positionTicks: 0, durationTicks: 4 * 3840 },
        { id: "r2", sampleRef: "s1", positionTicks: 8 * 3840, durationTicks: 2 * 3840 },
        { id: "r3", sampleRef: "s2", positionTicks: 3840 },
      ],
      [
        { id: "s1", sampleName: "samples/a" },
        { id: "s2", sampleName: "samples/b" },
      ],
    );
    const beats = { bpm: 120, beat_times: [0, 0.5], beat_chroma: [new Array(12).fill(0)], onsets: new Array(8).fill(0) };
    let sent: FormData | null = null;
    const fetchMock = vi.fn(async (_url: string, init: { body: FormData }) => {
      sent = init.body;
      return {
        ok: true,
        json: async () => ({ embeddings: [[1], [2]], chroma: [[], []], session_beats: beats }),
      };
    });
    vi.stubGlobal("fetch", fetchMock);
    const result = await extractSessionAudio(doc, { download: vi.fn(async () => new Blob(["wav"])) }, {
      backendUrl: "/embed",
      authToken: "tok",
      bpm: 120,
    });
    const form = sent as unknown as FormData;
    expect(form.get("bpm")).toBe("120");
    expect(JSON.parse(String(form.get("placements")))).toEqual([
      [
        { start_beats: 0, duration_beats: 4 },
        { start_beats: 8, duration_beats: 2 },
      ],
      [{ start_beats: 1, duration_beats: null }],
    ]);
    expect(result.sessionBeats).toEqual(beats);
    vi.unstubAllGlobals();
  });

  it("selects Beat Fit samples on the opening grid before the eight-file cap", async () => {
    // At 70 BPM the opening grid ends at beat 11, just before ten seconds.
    const samples = Array.from({ length: 10 }, (_, i) => ({ id: `s${i}`, sampleName: `samples/${i}` }));
    const regions = samples.map((sample, i) => ({
      id: `r${i}`, sampleRef: sample.id, positionTicks: (11 + i) * 3840,
    }));
    regions.push({ id: "opening", sampleRef: "s9", positionTicks: 10.5 * 3840 });
    const doc = fakeDocument(regions, samples);
    const download = vi.fn<(name: string) => Promise<Blob>>().mockResolvedValue(new Blob(["wav"]));
    const fetchSpy = vi.fn<(url: string, init: { body: FormData }) => Promise<Response>>()
      .mockImplementation(async () => Response.json({ embeddings: [[1]] }));
    vi.stubGlobal("fetch", fetchSpy);
    try {
      const options = { backendUrl: "/embed", authToken: "tok", bpm: 70, cache: new Map() };
      await extractSessionAudio(doc, { download }, { ...options, modelId: "fusion-5sig-v1" });
      expect(download.mock.calls.map(([name]) => name)).toEqual(samples.slice(0, 8).map(s => s.sampleName));
      download.mockClear();
      await extractSessionAudio(doc, { download }, { ...options, modelId: "beat-fit-v1" });
      expect(download.mock.calls.map(([name]) => name)).toEqual(["samples/9"]);
      const form = fetchSpy.mock.calls[1][1].body;
      expect(JSON.parse(String(form.get("placements")))).toEqual([
        [{ start_beats: 10.5, duration_beats: null }],
      ]);
    } finally {
      vi.unstubAllGlobals();
    }
  });

  it.each([null, 361])("skips Beat Fit uploads without a supported tempo (%s)", async bpm => {
    const doc = fakeDocument(
      [{ id: "first", sampleRef: "s", positionTicks: 0 }],
      [{ id: "s", sampleName: "samples/first" }],
    );
    const download = vi.fn(async () => new Error("unexpected download"));
    const result = await extractSessionAudio(doc, { download }, {
      backendUrl: "/embed", authToken: "tok", bpm, modelId: "beat-fit-v1",
    });
    expect(download).not.toHaveBeenCalled();
    expect(describeSessionAudio(result)).toMatch(/tempo/i);
  });

  it("describes an empty opening when the session has only later regions", async () => {
    const doc = fakeDocument(
      [{ id: "later", sampleRef: "s", positionTicks: 21 * 3840 }],
      [{ id: "s", sampleName: "samples/later" }],
    );
    const download = vi.fn(async () => new Error("unexpected download"));
    const result = await extractSessionAudio(doc, { download }, {
      backendUrl: "/embed", authToken: "tok", bpm: 120, modelId: "beat-fit-v1",
    });
    expect(download).not.toHaveBeenCalled();
    expect(describeSessionAudio(result)).toMatch(/opening/i);
  });

  it("re-analyses when two samples swap positions", async () => {
    const samples = [
      { id: "s1", sampleName: "samples/a" },
      { id: "s2", sampleName: "samples/b" },
    ];
    const before = fakeDocument(
      [
        { id: "r1", sampleRef: "s1", positionTicks: 0, durationTicks: 3840 },
        { id: "r2", sampleRef: "s2", positionTicks: 4 * 3840, durationTicks: 3840 },
      ],
      samples,
    );
    const swapped = fakeDocument(
      [
        { id: "r1", sampleRef: "s2", positionTicks: 0, durationTicks: 3840 },
        { id: "r2", sampleRef: "s1", positionTicks: 4 * 3840, durationTicks: 3840 },
      ],
      samples,
    );
    const fetchSpy = vi.fn(async () => ({
      ok: true,
      json: async () => ({ embeddings: [[1], [2]], chroma: [[], []], session_beats: null }),
    }));
    vi.stubGlobal("fetch", fetchSpy);
    const cache = new Map();
    const options = { backendUrl: "/embed", authToken: "tok", bpm: 120, cache };
    const download = vi.fn(async () => new Blob(["wav"]));

    await extractSessionAudio(before, { download }, options);
    await extractSessionAudio(swapped, { download }, options);
    expect(fetchSpy).toHaveBeenCalledTimes(2);

    await extractSessionAudio(swapped, { download }, options);
    expect(fetchSpy).toHaveBeenCalledTimes(2);
    vi.unstubAllGlobals();
  });

  it("sends no beat data without a project tempo", async () => {
    const doc = fakeDocument(
      [{ id: "r1", sampleRef: "s1", positionTicks: 0, durationTicks: 3840 }],
      [{ id: "s1", sampleName: "samples/a" }],
    );
    let sent: FormData | null = null;
    vi.stubGlobal("fetch", vi.fn(async (_url: string, init: { body: FormData }) => {
      sent = init.body;
      return { ok: true, json: async () => ({ embeddings: [[1]], chroma: [[]] }) };
    }));
    const result = await extractSessionAudio(doc, { download: vi.fn(async () => new Blob(["wav"])) }, {
      backendUrl: "/embed",
      authToken: "tok",
      bpm: null,
    });
    const form = sent as unknown as FormData;
    expect(form.get("bpm")).toBeNull();
    expect(form.get("placements")).toBeNull();
    expect(result.sessionBeats).toBeNull();
    vi.unstubAllGlobals();
  });
});

describe("needsSessionAudio", () => {
  it("sends no session audio for rankers that do not read it", () => {
    for (const id of ["rules-v1", "recency-v1", "text-only-v1", "audio-cosine-v1"]) {
      expect(needsSessionAudio(id)).toBe(false);
    }
  });

  it("sends session audio for rankers that compare against it, and for unknown ids", () => {
    for (const id of [
      "fusion-5sig-v1",
      "beat-fit-v1",
      "harmonic-fit-v1",
      "mean-session-v1",
      "role-gap-v1",
      "some-future-ranker",
    ]) {
      expect(needsSessionAudio(id)).toBe(true);
    }
  });
});
