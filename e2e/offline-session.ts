// Only loaded by musician_flow.py inside its temporary Next.js workspace.
import { wav } from "@/lib/pair-mix";
import { createOfflineDocument } from "@audiotool/nexus";

export function createRedirectAuthorize(_config: unknown): NexusAuthorize {
  const recorded = new Map<string, Blob>();
  return async () => ({
    status: "authenticated",
    userName: "Offline musician",
    listProjects: async () => [{ name: "projects/offline", displayName: "Rehearsal" }],
    open: async () => {
      const doc = await createOfflineDocument({ wasm: {
        executeRuntime: async () => {
          const path = "/wasm_exec.js";
          await import(/* webpackIgnore: true */ path);
        },
        loadModule: async () => WebAssembly.compileStreaming(fetch("/document_validator.wasm")),
      }});
      await doc.modify(t => {
        const groove = t.create("groove", {});
        t.create("config", { defaultGroove: groove.location, tempoBpm: 120 });
      });
      Object.assign(window, { sessionDocument: doc });
      return {
        queryEntities: doc.queryEntities,
        modify: doc.modify.bind(doc),
        start: async () => {},
        stop: async () => {},
      };
    },
    samples: {
      // Like the Nexus WAV endpoint, decode the uploaded WebM before returning it.
      download: async name => {
        const file = recorded.get(name);
        if (!file) return new Error("No pre-existing samples");
        const context = new AudioContext();
        try {
          const clip = await context.decodeAudioData(await file.arrayBuffer());
          const a = clip.getChannelData(0);
          const b = clip.numberOfChannels > 1 ? clip.getChannelData(1) : a;
          const empty = new Float32Array(a.length);
          return new Blob([wav([[a, b], [empty, empty]], context.sampleRate, 0)], { type: "audio/wav" });
        } finally {
          await context.close();
        }
      },
      upload: async ({ file }) => {
        if (!file.size) throw new Error("Missing sample");
        Object.assign(window, { uploadBytes: file.size });
        const name = "samples/test-" + crypto.randomUUID();
        recorded.set(name, file);
        return {
          name,
          uploaded: new Promise<void | Error>(resolve => { Object.assign(window, { ack: resolve }); }),
        };
      },
    },
  });
}
