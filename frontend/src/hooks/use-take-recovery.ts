"use client";

import { useCallback, useEffect, useState } from "react";
import { apiFetch, apiPost } from "@/lib/api";
import { auth } from "@/lib/firebase";
import { forgetTake, keepTake, recoverTakes, type Take } from "@/lib/take-store";

type Draft = Take & { local: boolean };
type Receipt = { state: "saved"; fragment_id: string } | { state: "deleted" | "retry" | "missing" | "saving" };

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
    recoverTakes(owner).then(takes => {
      if (active) setDrafts(takes.map(take => ({ ...take, local: true })));
    }).catch(() => {
      if (active) notify("Local recovery unavailable. Keep this tab open until saved.");
    }).finally(() => { if (active) setRestoring(false); });
    return () => { active = false; };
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
        try {
          await keepTake(take);
          take = { ...take, local: true };
        } catch {
          notify("Saving… Keep this tab open. Local recovery unavailable.");
        }
      }
      if (auth.currentUser?.uid !== take.owner) return;
      const form = new FormData();
      form.append("file", take.file);
      form.append("take_id", take.id);
      const result = await apiPost<{ fragment_id: string }>(
        "/ingest", form, AbortSignal.timeout?.(90000),
      );
      await finish(take, result.fragment_id);
    } catch (e) {
      const failed = take;
      setDrafts(list => [failed, ...list.filter(item => item.id !== failed.id)]);
      notify(e instanceof Error ? e.message : "Could not confirm save");
    } finally {
      setSaving(false);
    }
  }, [finish, notify]);

  const record = useCallback((blob: Blob) => {
    const ext = blob.type.includes("mp4") ? "m4a" : blob.type.includes("ogg") ? "ogg" : "webm";
    const file = new File([blob], `recording.${ext}`, { type: blob.type });
    return save({ owner, id: crypto.randomUUID(), file, created: Date.now(), local: false });
  }, [owner, save]);

  return { draft, record, restoring, saving, retry: () => save(draft), discard: () => finish(draft) };
}
