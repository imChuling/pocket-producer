import type { NexusSamplesPort } from "@/types/audiotool";

const DOWNLOAD_CONCURRENCY = 3;

/** Keep sample order for region placement and mixing, even if a download fails. */
export async function downloadSamples(
  samples: Pick<NexusSamplesPort, "download">,
  names: readonly string[],
  signal?: AbortSignal,
  onProgress?: (completed: number) => void,
) {
  const slots: { name: string; blob: Blob }[] = [];
  const pending = names.entries();
  let completed = 0;
  onProgress?.(completed);

  async function downloadNext() {
    for (const [index, name] of pending) {
      signal?.throwIfAborted();
      try {
        const blob = await samples.download(name, { format: "wav" }, signal);
        if (!(blob instanceof Error)) slots[index] = { name, blob };
      } catch {
        // A rejected sample leaves the same gap as an SDK error result.
      }
      signal?.throwIfAborted();
      onProgress?.(++completed);
    }
  }
  await Promise.all(Array.from({ length: DOWNLOAD_CONCURRENCY }, downloadNext));
  return slots.filter(Boolean);
}
