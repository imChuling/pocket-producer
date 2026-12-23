// Upload a fragment's audio as an Audiotool sample and insert it into the
// open project, reversibly.
//
// Insert order is strict:
// - Upload the sample and wait for the server to acknowledge the bytes. Only
//   then is the document modified, so a failed upload never leaves a broken
//   sample entity in the user's project.
// - Insert in one Nexus transaction, so a failure leaves no partial timeline
//   state.
// - The receipt records the inserted region and its routing so undo can
//   preserve later copies.

import { secondsToTicks } from "@audiotool/nexus/utils";

export type InsertReceipt = {
  regionId: string;
  createdEntityIds: string[];
  fragmentId: string;
  insertedAtSeconds: number;
};

type EntityLike = { id: string; entityType?: string };

type TransactionLike = {
  entities: {
    get: () => EntityLike[];
    has: (id: string) => boolean;
    pointingTo: { entities: (...ids: string[]) => { get: () => EntityLike[] } };
  };
  insertSample: (
    sample: { name: string; durationSeconds: number; bpm?: number },
    options?: {
      sample?: { bpm?: number | "project" };
      region?: { positionTicks?: number };
      displayName?: string;
    },
  ) => EntityLike;
  remove: (id: string) => void;
  removeWithDependencies: (id: string) => void;
};

type DocumentLike = {
  modify: <T>(fn: (t: TransactionLike) => T) => Promise<T>;
};

type SampleUploadLike = {
  name: string;
  uploaded: Promise<void | Error>;
};

type SamplesLike = {
  upload: (options: {
    file: Blob;
    displayName: string;
    bpm?: number;
  }) => Promise<SampleUploadLike | Error>;
};

export type InsertDeps = {
  samples: SamplesLike;
  document: DocumentLike;
};

export type InsertableFragment = {
  fragmentId: string;
  title: string;
  durationSeconds: number;
  bpm: number | null;
};

const DEFAULT_BPM = 120;

export async function insertFragment(
  deps: InsertDeps,
  fragment: InsertableFragment,
  options: {
    audioBlob: Blob;
    playheadSeconds: number;
    projectBpm: number | null;
    isCurrent?: () => boolean;
  },
): Promise<InsertReceipt> {
  const upload = await deps.samples.upload({
    file: options.audioBlob,
    displayName: fragment.title,
    ...(fragment.bpm !== null ? { bpm: fragment.bpm } : {}),
  });
  if (upload instanceof Error) throw upload;

  const uploaded = await upload.uploaded;
  if (uploaded instanceof Error) throw uploaded;

  if (options.isCurrent && !options.isCurrent()) {
    throw new Error("The project changed during upload. Nothing was inserted.");
  }

  const bpm = options.projectBpm ?? fragment.bpm ?? DEFAULT_BPM;
  const positionTicks = Math.max(
    0,
    Math.round(secondsToTicks(options.playheadSeconds, bpm)),
  );

  return deps.document.modify((t) => {
    const idsBefore = new Set(t.entities.get().map((entity) => entity.id));
    const region = t.insertSample(
      {
        name: upload.name,
        durationSeconds: fragment.durationSeconds,
        ...(fragment.bpm !== null ? { bpm: fragment.bpm } : {}),
      },
      {
        sample: { bpm },
        region: { positionTicks },
        displayName: fragment.title,
      },
    );
    const createdEntityIds = t.entities
      .get()
      .map((entity) => entity.id)
      .filter((id) => !idsBefore.has(id));
    return {
      regionId: region.id,
      createdEntityIds,
      fragmentId: fragment.fragmentId,
      insertedAtSeconds: options.playheadSeconds,
    };
  });
}

export async function undoInsert(
  document: DocumentLike,
  receipt: InsertReceipt,
): Promise<void> {
  await document.modify((t) => {
    if (t.entities.has(receipt.regionId)) t.remove(receipt.regionId);

    const remaining = receipt.createdEntityIds.filter((id) => t.entities.has(id));
    if (!remaining.length) return;
    const owned = new Set(remaining);
    const shared = t.entities.pointingTo.entities(...remaining).get()
      .some((entity) => !owned.has(entity.id));
    // A later region can reuse this insert's track and sample. When anything
    // else points at them, keep their complete playback routing, including
    // cables that have no incoming references.
    if (shared) return;
    for (const id of remaining.reverse()) {
      if (t.entities.has(id)) t.removeWithDependencies(id);
    }
  });
}
