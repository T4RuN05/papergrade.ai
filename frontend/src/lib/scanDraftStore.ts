/**
 * Per-page IndexedDB store for persisting student camera-captured pages
 * across iOS Jetsam tab evictions and mobile browser reloads.
 *
 * Stores raw ArrayBuffer bytes inline in IndexedDB (`page_bytes`), never Blob/File
 * objects, avoiding WebKit's external BlobRegistry eviction bug where restored
 * File handles keep `.size > 0` while becoming unreadable on crop/submit.
 */

export interface DraftPageInput {
  id: string;
  name: string;
  size: number;
  dhash: string;
  file: File;
  originalFile?: File;
  thumbnailBlob?: Blob;
  cropRotation?: number;
  cropRect?: { x: number; y: number; w: number; h: number };
}

export interface RestoredDraftPage {
  id: string;
  name: string;
  size: number;
  dhash: string;
  file: File;
  originalFile?: File;
  thumbnailBlob?: Blob;
  cropRotation?: number;
  cropRect?: { x: number; y: number; w: number; h: number };
}

interface ManifestPageEntry {
  id: string;
  name: string;
  size: number;
  dhash: string;
  mimeType: string;
  originalMimeType?: string;
  hasDistinctOriginal: boolean;
  hasThumbnail: boolean;
  thumbnailMimeType?: string;
  cropRotation?: number;
  cropRect?: { x: number; y: number; w: number; h: number };
}

interface StoredDraftManifest {
  savedAt: number;
  pages: ManifestPageEntry[];
}

interface StoredPageBytes {
  draftKey: string;
  pageId: string;
  bytes: ArrayBuffer;
  originalBytes?: ArrayBuffer;
  thumbnailBytes?: ArrayBuffer;
}

const LEGACY_DB_NAME = "papergrade_scan_drafts_v1";
const DB_NAME = "papergrade_scan_drafts_v2";
const DB_VERSION = 1;
const MANIFEST_STORE = "drafts";
const BYTES_STORE = "page_bytes";
const DEFAULT_DRAFT_TTL_MS = 24 * 60 * 60 * 1000;

let legacyDeleted = false;
const persistedPageRefs = new Map<
  string,
  { file: File; originalFile?: File; thumbnailBlob?: Blob }
>();
let writeChain: Promise<void> = Promise.resolve();

function makePageKey(draftKey: string, pageId: string): string {
  return `${draftKey}::${pageId}`;
}

export function makeDraftKey(studentId: string | undefined, examId: string): string {
  return `${studentId || "student"}::${examId}`;
}

function enqueueWrite(task: () => Promise<void>): Promise<void> {
  const next = writeChain.then(task, task);
  writeChain = next.catch(() => {});
  return next;
}

function openDb(): Promise<IDBDatabase | null> {
  if (typeof window === "undefined" || !("indexedDB" in window)) {
    return Promise.resolve(null);
  }
  if (!legacyDeleted) {
    legacyDeleted = true;
    try {
      window.indexedDB.deleteDatabase(LEGACY_DB_NAME);
    } catch {
      // Ignore cleanup failures
    }
  }
  return new Promise((resolve) => {
    try {
      const req = window.indexedDB.open(DB_NAME, DB_VERSION);
      req.onupgradeneeded = () => {
        const db = req.result;
        if (!db.objectStoreNames.contains(MANIFEST_STORE)) {
          db.createObjectStore(MANIFEST_STORE);
        }
        if (!db.objectStoreNames.contains(BYTES_STORE)) {
          db.createObjectStore(BYTES_STORE);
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

function clearRefsForDraft(draftKey: string): void {
  const prefix = `${draftKey}::`;
  for (const key of Array.from(persistedPageRefs.keys())) {
    if (key.startsWith(prefix)) {
      persistedPageRefs.delete(key);
    }
  }
}

async function _clearDraft(draftKey: string): Promise<void> {
  const db = await openDb();
  if (!db) {
    clearRefsForDraft(draftKey);
    return;
  }
  try {
    await new Promise<void>((resolve) => {
      const tx = db.transaction([MANIFEST_STORE, BYTES_STORE], "readwrite");
      tx.objectStore(MANIFEST_STORE).delete(draftKey);
      const range = IDBKeyRange.bound(`${draftKey}::`, `${draftKey}::\uffff`);
      tx.objectStore(BYTES_STORE).delete(range);
      tx.oncomplete = () => resolve();
      tx.onerror = () => resolve();
      tx.onabort = () => resolve();
    });
  } finally {
    db.close();
    clearRefsForDraft(draftKey);
  }
}

export async function pruneExpiredDrafts(
  maxAgeMs: number = DEFAULT_DRAFT_TTL_MS
): Promise<void> {
  const db = await openDb();
  if (!db) return;
  const cutoff = Date.now() - maxAgeMs;
  const expiredKeys: string[] = [];
  try {
    await new Promise<void>((resolve) => {
      const tx = db.transaction(MANIFEST_STORE, "readonly");
      const req = tx.objectStore(MANIFEST_STORE).openCursor();
      req.onsuccess = () => {
        const cursor = req.result;
        if (!cursor) return;
        const val = cursor.value as StoredDraftManifest | undefined;
        if (val && typeof val.savedAt === "number" && val.savedAt < cutoff) {
          expiredKeys.push(String(cursor.key));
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

  for (const key of expiredKeys) {
    await clearDraftPages(key);
  }
}

export async function saveDraftPages(
  draftKey: string,
  pages: DraftPageInput[]
): Promise<void> {
  return enqueueWrite(async () => {
    if (pages.length === 0) {
      await _clearDraft(draftKey);
      return;
    }

    const db = await openDb();
    if (!db) return;

    const currentPageKeys = new Set<string>();
    const manifestEntries: ManifestPageEntry[] = [];

    try {
      for (const page of pages) {
        const pageKey = makePageKey(draftKey, page.id);
        const distinctOriginal =
          page.originalFile && page.originalFile !== page.file
            ? page.originalFile
            : undefined;
        const cached = persistedPageRefs.get(pageKey);
        const isUnchanged =
          cached !== undefined &&
          cached.file === page.file &&
          cached.originalFile === distinctOriginal &&
          cached.thumbnailBlob === page.thumbnailBlob;

        let wroteBytes = isUnchanged;
        let hasDistinctOriginal = Boolean(distinctOriginal);
        let hasThumbnail = Boolean(page.thumbnailBlob && page.thumbnailBlob.size > 0);

        if (!isUnchanged) {
          let bytes: ArrayBuffer;
          try {
            bytes = await page.file.arrayBuffer();
          } catch {
            continue;
          }
          if (bytes.byteLength < 4) {
            continue;
          }

          let originalBytes: ArrayBuffer | undefined;
          if (distinctOriginal) {
            try {
              const origBuf = await distinctOriginal.arrayBuffer();
              if (origBuf.byteLength >= 4) {
                originalBytes = origBuf;
              } else {
                hasDistinctOriginal = false;
              }
            } catch {
              hasDistinctOriginal = false;
            }
          }

          let thumbnailBytes: ArrayBuffer | undefined;
          if (page.thumbnailBlob && page.thumbnailBlob.size > 0) {
            try {
              const thumbBuf = await page.thumbnailBlob.arrayBuffer();
              if (thumbBuf.byteLength >= 4) {
                thumbnailBytes = thumbBuf;
              } else {
                hasThumbnail = false;
              }
            } catch {
              hasThumbnail = false;
            }
          }

          const record: StoredPageBytes = {
            draftKey,
            pageId: page.id,
            bytes,
            originalBytes,
            thumbnailBytes,
          };

          wroteBytes = await new Promise<boolean>((resolve) => {
            try {
              const tx = db.transaction(BYTES_STORE, "readwrite");
              tx.objectStore(BYTES_STORE).put(record, pageKey);
              tx.oncomplete = () => resolve(true);
              tx.onerror = () => resolve(false);
              tx.onabort = () => resolve(false);
            } catch {
              resolve(false);
            }
          });

          if (wroteBytes) {
            persistedPageRefs.set(pageKey, {
              file: page.file,
              originalFile: distinctOriginal,
              thumbnailBlob: page.thumbnailBlob,
            });
          }
        }

        if (!wroteBytes) continue;

        currentPageKeys.add(pageKey);
        manifestEntries.push({
          id: page.id,
          name: page.name || page.file.name || "scan.jpg",
          size: page.size || page.file.size,
          dhash: page.dhash || "",
          mimeType: page.file.type || "image/jpeg",
          originalMimeType: hasDistinctOriginal
            ? distinctOriginal?.type || "image/jpeg"
            : undefined,
          hasDistinctOriginal,
          hasThumbnail,
          thumbnailMimeType: hasThumbnail
            ? page.thumbnailBlob?.type || "image/jpeg"
            : undefined,
          cropRotation: page.cropRotation,
          cropRect: page.cropRect,
        });
      }

      const prefix = `${draftKey}::`;
      const staleKeys: string[] = [];
      for (const key of Array.from(persistedPageRefs.keys())) {
        if (key.startsWith(prefix) && !currentPageKeys.has(key)) {
          staleKeys.push(key);
        }
      }

      await new Promise<void>((resolve) => {
        try {
          const tx = db.transaction([MANIFEST_STORE, BYTES_STORE], "readwrite");
          const bytesStore = tx.objectStore(BYTES_STORE);
          for (const staleKey of staleKeys) {
            bytesStore.delete(staleKey);
          }
          const manifestStore = tx.objectStore(MANIFEST_STORE);
          if (manifestEntries.length === 0) {
            manifestStore.delete(draftKey);
          } else {
            const manifest: StoredDraftManifest = {
              savedAt: Date.now(),
              pages: manifestEntries,
            };
            manifestStore.put(manifest, draftKey);
          }
          tx.oncomplete = () => resolve();
          tx.onerror = () => resolve();
          tx.onabort = () => resolve();
        } catch {
          resolve();
        }
      });

      for (const staleKey of staleKeys) {
        persistedPageRefs.delete(staleKey);
      }
    } finally {
      db.close();
    }
  });
}

export async function loadDraftPages(draftKey: string): Promise<RestoredDraftPage[]> {
  void pruneExpiredDrafts().catch(() => {});
  const db = await openDb();
  if (!db) return [];

  try {
    const manifest = await new Promise<StoredDraftManifest | null>((resolve) => {
      try {
        const tx = db.transaction(MANIFEST_STORE, "readonly");
        const req = tx.objectStore(MANIFEST_STORE).get(draftKey);
        req.onsuccess = () => {
          const val = req.result as StoredDraftManifest | undefined;
          resolve(val && Array.isArray(val.pages) ? val : null);
        };
        req.onerror = () => resolve(null);
      } catch {
        resolve(null);
      }
    });

    if (!manifest || manifest.pages.length === 0) {
      return [];
    }
    if (
      typeof manifest.savedAt === "number" &&
      Date.now() - manifest.savedAt > DEFAULT_DRAFT_TTL_MS
    ) {
      return [];
    }

    const restored: RestoredDraftPage[] = [];
    for (const entry of manifest.pages) {
      const pageKey = makePageKey(draftKey, entry.id);
      const record = await new Promise<StoredPageBytes | null>((resolve) => {
        try {
          const tx = db.transaction(BYTES_STORE, "readonly");
          const req = tx.objectStore(BYTES_STORE).get(pageKey);
          req.onsuccess = () => resolve((req.result as StoredPageBytes | undefined) || null);
          req.onerror = () => resolve(null);
        } catch {
          resolve(null);
        }
      });

      if (!record || !(record.bytes instanceof ArrayBuffer) || record.bytes.byteLength < 4) {
        continue;
      }

      const file = new File([record.bytes], entry.name || "scan.jpg", {
        type: entry.mimeType || "image/jpeg",
      });
      const originalFile =
        entry.hasDistinctOriginal &&
        record.originalBytes instanceof ArrayBuffer &&
        record.originalBytes.byteLength >= 4
          ? new File([record.originalBytes], entry.name || "scan_orig.jpg", {
              type: entry.originalMimeType || "image/jpeg",
            })
          : undefined;
      const thumbnailBlob =
        entry.hasThumbnail &&
        record.thumbnailBytes instanceof ArrayBuffer &&
        record.thumbnailBytes.byteLength >= 4
          ? new Blob([record.thumbnailBytes], {
              type: entry.thumbnailMimeType || "image/jpeg",
            })
          : undefined;

      persistedPageRefs.set(pageKey, { file, originalFile, thumbnailBlob });

      restored.push({
        id: entry.id,
        name: file.name,
        size: file.size,
        dhash: entry.dhash || "",
        file,
        originalFile,
        thumbnailBlob,
        cropRotation: entry.cropRotation,
        cropRect: entry.cropRect,
      });
    }

    return restored;
  } finally {
    db.close();
  }
}

export async function clearDraftPages(draftKey: string): Promise<void> {
  return enqueueWrite(() => _clearDraft(draftKey));
}
