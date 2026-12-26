// The account and take ID also identify the server receipt. The file stays
// in IndexedDB until the save is confirmed, deleted or explicitly discarded.
export type Take = { owner: string; id: string; file: File; created: number };

async function transaction<T>(
  mode: IDBTransactionMode,
  run: (store: IDBObjectStore) => IDBRequest<T>,
): Promise<T> {
  const db = await new Promise<IDBDatabase>((resolve, reject) => {
    const request = indexedDB.open("pocket-producer-takes", 1);
    request.onupgradeneeded = () => {
      const store = request.result.createObjectStore("takes", { keyPath: ["owner", "id"] });
      store.createIndex("owner", "owner");
    };
    request.onerror = () => reject(request.error);
    request.onsuccess = () => resolve(request.result);
  });
  try {
    return await new Promise<T>((resolve, reject) => {
      const tx = db.transaction("takes", mode);
      const request = run(tx.objectStore("takes"));
      // A successful put can still roll back if its transaction aborts.
      tx.oncomplete = () => resolve(request.result);
      tx.onabort = () => reject(tx.error);
    });
  } finally {
    db.close();
  }
}

export const keepTake = (take: Take) => transaction("readwrite", s => s.put(take));
export const forgetTake = (take: Take) => transaction("readwrite", s => s.delete([take.owner, take.id]));
export async function recoverTakes(owner: string): Promise<Take[]> {
  const takes: Take[] = await transaction("readonly", s => s.index("owner").getAll(owner));
  return takes.sort((a, b) => a.created - b.created);
}
