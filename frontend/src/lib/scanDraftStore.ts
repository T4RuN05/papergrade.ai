/**
 * Lightweight IndexedDB store for persisting student camera-captured pages
 * across OS camera switches / mobile browser tab reloads.
 */

export interface PersistedScanPage {
  id: string;
  name: string;
  size: number;
  dhash: string;
  mimeType?: string;
  /** Prefer blob/originalBlob/thumbnailBlob (structured-cloned by IndexedDB without ArrayBuffer copies). */
  blob?: Blob;
  thumbnailBlob?: Blob;
  originalMimeType?: string;
  originalBlob?: Blob;
  /** Legacy ArrayBuffer fields kept for restoring drafts saved by older builds. */
  bytes?: ArrayBuffer;
  originalBytes?: ArrayBuffer;
  cropRotation?: number;
  cropRect?: { x: number; y: number; w: number; h: number };
}

const DB_NAME = "papergrade_scan_drafts_v1";
const STORE_NAME = "drafts";

function openDb(): Promise<IDBDatabase | null> {
  if (typeof window === "undefined" || !("indexedDB" in window)) {
    return Promise.resolve(null);
  }
  return new Promise((resolve) => {
    try {
      const req = window.indexedDB.open(DB_NAME, 1);
      req.onupgradeneeded = () => {
        const db = req.result;
        if (!db.objectStoreNames.contains(STORE_NAME)) {
          db.createObjectStore(STORE_NAME);
        }
      };
      req.onsuccess = () => resolve(req.result);
      req.onerror = () => resolve(null);
      req.onblocked = () => resolve(null);
    } catch {
      resolve(null);
    }
  });
}

export function makeDraftKey(studentId: string | undefined, examId: string): string {
  return `${studentId || "student"}::${examId}`;
}

interface StoredDraftRecord {
  savedAt: number;
  pages: PersistedScanPage[];
}

const DEFAULT_DRAFT_TTL_MS = 24 * 60 * 60 * 1000;

export async function pruneExpiredDrafts(maxAgeMs: number = DEFAULT_DRAFT_TTL_MS): Promise<void> {
  const db = await openDb();
  if (!db) return;
  const cutoff = Date.now() - maxAgeMs;
  try {
    await new Promise<void>((resolve) => {
      const tx = db.transaction(STORE_NAME, "readwrite");
      const store = tx.objectStore(STORE_NAME);
      const req = store.openCursor();
      req.onsuccess = () => {
        const cursor = req.result;
        if (!cursor) return;
        const val = cursor.value as StoredDraftRecord | PersistedScanPage[] | undefined;
        if (val && !Array.isArray(val) && typeof val.savedAt === "number" && val.savedAt < cutoff) {
          cursor.delete();
        }
        cursor.continue();
      };
      tx.oncomplete = () => resolve();
      tx.onerror = () => resolve();
      tx.onabort = () => resolve();
    });
  } finally {
    db.close();
  }
}

export async function saveDraftPages(key: string, pages: PersistedScanPage[]): Promise<void> {
  const db = await openDb();
  if (!db) return;
  try {
    await new Promise<void>((resolve) => {
      const tx = db.transaction(STORE_NAME, "readwrite");
      const store = tx.objectStore(STORE_NAME);
      if (pages.length === 0) {
        store.delete(key);
      } else {
        const record: StoredDraftRecord = { savedAt: Date.now(), pages };
        store.put(record, key);
      }
      tx.oncomplete = () => resolve();
      tx.onerror = () => resolve();
      tx.onabort = () => resolve();
    });
  } finally {
    db.close();
  }
}

export async function loadDraftPages(key: string): Promise<PersistedScanPage[]> {
  void pruneExpiredDrafts().catch(() => {});
  const db = await openDb();
  if (!db) return [];
  try {
    return await new Promise<PersistedScanPage[]>((resolve) => {
      const tx = db.transaction(STORE_NAME, "readonly");
      const store = tx.objectStore(STORE_NAME);
      const req = store.get(key);
      req.onsuccess = () => {
        const val = req.result as StoredDraftRecord | PersistedScanPage[] | undefined;
        if (Array.isArray(val)) {
          resolve(val);
        } else if (val && Array.isArray(val.pages)) {
          if (typeof val.savedAt === "number" && Date.now() - val.savedAt > DEFAULT_DRAFT_TTL_MS) {
            resolve([]);
          } else {
            resolve(val.pages);
          }
        } else {
          resolve([]);
        }
      };
      req.onerror = () => resolve([]);
    });
  } finally {
    db.close();
  }
}

export async function clearDraftPages(key: string): Promise<void> {
  const db = await openDb();
  if (!db) return;
  try {
    await new Promise<void>((resolve) => {
      const tx = db.transaction(STORE_NAME, "readwrite");
      tx.objectStore(STORE_NAME).delete(key);
      tx.oncomplete = () => resolve();
      tx.onerror = () => resolve();
      tx.onabort = () => resolve();
    });
  } finally {
    db.close();
  }
}
