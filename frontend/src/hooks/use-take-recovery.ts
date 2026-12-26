"use client";

import { useCallback, useEffect, useEffectEvent, useState } from "react";
import { apiFetch, apiPost } from "@/lib/api";
import { auth } from "@/lib/firebase";
import { forgetTake, keepTake, recoverTakes, type Take } from "@/lib/take-store";

// local means IndexedDB committed the file. A draft can also exist only in memory.
type Draft = Take & { local: boolean };
type Receipt = { state: "saved"; fragment_id: string } | { state: "deleted" | "retry" | "missing" | "saving" };

// Keep first-offered order across Capture mounts. A durable take only needs a
// queue position here. Its file is read from IndexedDB by the active view.
const queue = new Map<string, Draft | undefined>();
const uploading = new Set<string>();
type Change = { type: "offer" | "uploading"; take: Draft }
  | { type: "finished"; take: Draft; fragmentId?: string };
const listeners = new Set<(change: Change) => void>();

function publish(change: Change) {
  const { take } = change;
  if (change.type === "uploading") {
    uploading.add(take.id);
  } else {
    uploading.delete(take.id);
    if (change.type === "finished") queue.delete(take.id);
    // Map.set replaces the value without moving an existing key to the end.
    else queue.set(take.id, take.local ? undefined : take);
  }
  listeners.forEach(receive => receive(change));
}

function makeDraft(owner: string, blob: Blob): Draft {
  // Allocate once. A retry must reuse both the UUID and the original bytes.
  const ext = blob.type.includes("mp4") ? "m4a" : blob.type.includes("ogg") ? "ogg" : "webm";
  const file = new File([blob], `recording.${ext}`, { type: blob.type });
  return { owner, id: crypto.randomUUID(), file, created: Date.now(), local: false };
}

async function check(take: Take) {
  if (auth.currentUser?.uid !== take.owner) return;
  return apiFetch<Receipt>("/ingest/" + take.id, {
    cache: "no-store", signal: AbortSignal.timeout?.(10000),
  }).catch(() => undefined);
}

export function useTakeRecovery(owner: string, onSaved: (id: string) => void, notify: (s: string) => void) {
  const [draft, setDraft] = useState<Draft>();
  const [restoring, setRestoring] = useState(true);
  const [saving, setSaving] = useState(false);
  const reportSaved = useEffectEvent((id: string) => {
    onSaved(id);
    notify("Saved to your library. You can listen while analysis runs.");
  });

  useEffect(() => {
    let active = true;
    let reading = true;
    const local = new Map<string, Draft>();
    const finishedDuringRead = new Set<string>();

    function showFirst() {
      if (reading) return;
      for (const [id, memory] of queue) {
        const item = local.get(id) ?? memory;
        if (item?.owner !== owner) continue;
        // Reserve the selection during retry. Never expose a different
        // recording to Retry or Discard while the first one is in flight.
        if (uploading.has(id)) setDraft(current => current?.id === id ? current : undefined);
        else setDraft(item);
        return;
      }
      setDraft(undefined);
    }

    function receive(change: Change) {
      const { take } = change;
      if (take.owner !== owner) return;
      if (change.type === "finished") {
        if (reading) finishedDuringRead.add(take.id);
        local.delete(take.id);
        if (change.fragmentId) reportSaved(change.fragmentId);
      } else if (take.local) {
        local.set(take.id, take);
      }
      showFirst();
    }

    // Subscribe before reading. A late confirmation also invalidates a
    // snapshot that IndexedDB started reading before the save completed.
    listeners.add(receive);
    recoverTakes(owner).then(takes => {
      if (!active) return;
      for (const take of takes) {
        if (finishedDuringRead.has(take.id)) continue;
        local.set(take.id, { ...take, local: true });
        if (!queue.has(take.id)) queue.set(take.id, undefined);
      }
    }).catch(() => {
      if (active) notify("Local recovery unavailable. Keep this tab open until saved.");
    }).finally(() => {
      if (!active) return;
      reading = false;
      finishedDuringRead.clear();
      showFirst();
      setRestoring(false);
    });
    return () => { active = false; listeners.delete(receive); };
  }, [owner, notify]);

  const finish = useCallback(async (take: Draft, id?: string) => {
    if (take.local) {
      try {
        await forgetTake(take);
      } catch {
        notify("Could not remove the local copy. Reopen Capture to try again.");
        if (!id) return;
      }
    }
    publish({ type: "finished", take, fragmentId: id });
  }, [notify]);

  // A reload or reconnect only reads the receipt. A missing take stays on
  // this device until the musician explicitly retries or discards it.
  useEffect(() => {
    if (!draft || saving) return;
    const selected = draft;
    let active = true;
    let timer: number | undefined;
    let retries = 0;
    async function reconcile() {
      window.clearTimeout(timer);
      const result = await check(selected);
      if (!active) return;
      if (result?.state === "saved") await finish(selected, result.fragment_id);
      else if (result?.state === "deleted") await finish(selected);
      else if (result?.state === "saving" && retries++ < 4) {
        timer = window.setTimeout(reconcile, 2500);
      }
    }
    void reconcile();
    window.addEventListener("online", reconcile);
    return () => {
      active = false;
      window.removeEventListener("online", reconcile);
      window.clearTimeout(timer);
    };
  }, [draft, finish, saving]);

  const save = useCallback(async (take: Draft) => {
    if (uploading.has(take.id)) return;
    publish({ type: "uploading", take });
    setSaving(true);
    notify("Saving recording…");
    try {
      if (!take.local) {
        try {
          await keepTake(take);
          take = { ...take, local: true };
        } catch {
          notify("Saving… Keep this tab open. Local recovery unavailable.");
        }
      }
      // The signed-in account can change while the local write is pending.
      if (auth.currentUser?.uid !== take.owner) {
        publish({ type: "offer", take });
        return;
      }
      const form = new FormData();
      form.append("file", take.file);
      form.append("take_id", take.id);
      const result = await apiPost<{ fragment_id: string }>(
        "/ingest", form, AbortSignal.timeout?.(90000),
      );
      await finish(take, result.fragment_id);
    } catch (e) {
      publish({ type: "offer", take });
      notify(e instanceof Error ? e.message : "Could not confirm save");
    } finally {
      setSaving(false);
    }
  }, [finish, notify]);

  // Navigation releases the mic without asking to upload. Only Retry save
  // should send these bytes to the server, even when the network is online.
  const interrupt = useCallback(async (blob: Blob) => {
    const take = makeDraft(owner, blob);
    try {
      await keepTake(take);
      take.local = true;
    } catch {
      // Keep the only copy in the tab until saved or discarded.
    }
    publish({ type: "offer", take });
  }, [owner]);

  const record = useCallback((blob: Blob) => save(makeDraft(owner, blob)), [owner, save]);

  async function retry() {
    if (draft) await save(draft);
  }

  async function discard() {
    if (draft && !uploading.has(draft.id)) await finish(draft);
  }

  return { draft, record, interrupt, restoring, saving, retry, discard };
}
