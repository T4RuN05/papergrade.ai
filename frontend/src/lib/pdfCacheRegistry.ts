/**
 * Tiny registry so submission flows can release any cached PDF.js documents /
 * page canvases that were loaded by the artifact viewer, without eagerly
 * bundling or loading pdf.js just to clear an empty cache.
 */

export interface ClearablePdfCache {
  clear: () => void;
}

const REGISTRY_KEY = "__papergrade_clearable_pdf_caches__";

type RegistryHost = typeof globalThis & {
  [REGISTRY_KEY]?: Set<ClearablePdfCache>;
};

function getRegistry(create: boolean): Set<ClearablePdfCache> | undefined {
  const host = globalThis as RegistryHost;
  if (!host[REGISTRY_KEY] && create) {
    host[REGISTRY_KEY] = new Set<ClearablePdfCache>();
  }
  return host[REGISTRY_KEY];
}

export function registerPdfCache(cache: ClearablePdfCache): () => void {
  const registry = getRegistry(true)!;
  registry.add(cache);
  return () => {
    registry.delete(cache);
  };
}

export function clearRegisteredPdfCaches(): void {
  const registry = getRegistry(false);
  if (!registry) return;
  registry.forEach((cache) => {
    try {
      cache.clear();
    } catch {
      // Cache cleanup is best-effort and must never block submission.
    }
  });
}
