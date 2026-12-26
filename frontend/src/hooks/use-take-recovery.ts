"use client";

import { useCallback, useEffect, useState } from "react";
import { apiFetch, apiPost } from "@/lib/api";
import { auth } from "@/lib/firebase";
import { forgetTake, keepTake, recoverTakes, type Take } from "@/lib/take-store";

// local means IndexedDB committed the file. A draft can also exist only in memory.
type Draft = Take & { local: boolean };
type Receipt = { state: "saved"; fragment_id: string } | { state: "deleted" | "retry" | "missing" | "saving" };

// These outlive the Capture component, but only in this tab. A late stop can
// reach a new mount through listeners even after its IndexedDB read finished.
const tabOnly = new Map<string, Draft>();
const listeners = new Set<(draft: Draft) => void>();

// Capture can reopen before the original save settles. Notify the current
// owner's view and keep a tab-only copy if IndexedDB could not store the file.
function offerDraft(take: Draft) {
  if (!take.local) tabOnly.set(take.id, take);
  listeners.forEach(receive => receive(take));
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
  const [drafts, setDrafts] = useState<Draft[]>([]);
  const [restoring, setRestoring] = useState(true);
  const [saving, setSaving] = useState(false);
  const draft = drafts[0];

  useEffect(() => {
    let active = true;
    function receive(take: Draft) {
      if (take.owner !== owner) return;
      setDrafts(list => {
        const existing = list.find(item => item.id === take.id);
        if (!existing) return [...list, take];
        // A retry may have persisted a previously memory-only draft.
        if (!existing.local && take.local) return list.map(item => item === existing ? take : item);
        return list;
      });
    }
    // Subscribe before reading. The same take may arrive through both paths.
    listeners.add(receive);
    recoverTakes(owner).then(takes => {
      if (active) takes.forEach(take => receive({ ...take, local: true }));
    }).catch(() => {
      if (active) notify("Local recovery unavailable. Keep this tab open until saved.");
    }).finally(() => {
      if (!active) return;
      tabOnly.forEach(receive);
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
    tabOnly.delete(take.id);
    setDrafts(list => list.filter(item => item.id !== take.id));
    if (id) {
      onSaved(id);
      notify("Saved to your library. You can listen while analysis runs.");
    }
  }, [notify, onSaved]);

  // A reload or reconnect only reads the receipt. A missing take stays on
  // this device until the musician explicitly retries or discards it.
  useEffect(() => {
    if (!draft || saving) return;
    let active = true;
    let timer: number | undefined;
    let retries = 0;
    async function reconcile() {
      window.clearTimeout(timer);
      const result = await check(draft);
      if (!active) return;
      if (result?.state === "saved") await finish(draft, result.fragment_id);
      else if (result?.state === "deleted") await finish(draft);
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
    setSaving(true);
    notify("Saving recording…");
    try {
      if (!take.local) {
        // The pending save holds the file. Reopening Capture must not offer
        // another retry unless this attempt also fails.
        tabOnly.delete(take.id);
        try {
          await keepTake(take);
          take = { ...take, local: true };
        } catch {
          notify("Saving… Keep this tab open. Local recovery unavailable.");
        }
      }
      // The signed-in account can change while the local write is pending.
      if (auth.currentUser?.uid !== take.owner) {
        offerDraft(take);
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
      offerDraft(take);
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
      // offerDraft retains this take in the tab.
    }
    offerDraft(take);
  }, [owner]);

  const record = useCallback((blob: Blob) => save(makeDraft(owner, blob)), [owner, save]);

  return { draft, record, interrupt, restoring, saving, retry: () => save(draft), discard: () => finish(draft) };
}
