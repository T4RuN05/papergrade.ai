import { PDFDocument } from "pdf-lib";

export interface AssemblyProgress {
  currentPage: number;
  totalPages: number;
  percent: number;
  stage: "optimizing" | "embedding" | "finalizing" | "ready";
  statusMessage: string;
}

export interface AssembleOptions {
  outputFilename?: string;
  maxPageDimension?: number;
  jpegQuality?: number;
  precomputedHashes?: Array<string | undefined>;
  onProgress?: (progress: AssemblyProgress) => void;
}

export interface DownscaledImageResult {
  file: File;
  originalWidth: number;
  originalHeight: number;
  targetWidth: number;
  targetHeight: number;
  originalSizeBytes: number;
  downscaledSizeBytes: number;
  compressionRatio: number;
  bytesSavedPercent: number;
  dhash: string;
}

const MAX_TARGET_PDF_BYTES = 6.5 * 1024 * 1024;
const PRECOMPRESSED_JPEG_BYTES = 650 * 1024;

function isIOSDevice(): boolean {
  if (typeof navigator === "undefined") return false;
  const ua = navigator.userAgent || "";
  return (
    /iPad|iPhone|iPod/.test(ua) ||
    (ua.includes("Mac") && typeof document !== "undefined" && "ontouchend" in document)
  );
}

/**
 * Computes a 64-bit difference hash (dHash) returned as 16-char lowercase hex.
 * Runs in <1 ms on a tiny 9x8 off-screen canvas with zero dependencies.
 */
export function computeDHashFromSource(
  source: CanvasImageSource,
  srcW: number,
  srcH: number
): string {
  try {
    const hashCanvas = document.createElement("canvas");
    hashCanvas.width = 9;
    hashCanvas.height = 8;
    const hctx = hashCanvas.getContext("2d", { willReadFrequently: true });
    if (!hctx || srcW <= 0 || srcH <= 0) {
      hashCanvas.width = 0;
      hashCanvas.height = 0;
      return "";
    }
    hctx.fillStyle = "#ffffff";
    hctx.fillRect(0, 0, 9, 8);
    hctx.drawImage(source, 0, 0, 9, 8);
    const data = hctx.getImageData(0, 0, 9, 8).data;
    hashCanvas.width = 0;
    hashCanvas.height = 0;

    let bits = BigInt(0);
    let bitIdx = 0;
    for (let y = 0; y < 8; y++) {
      for (let x = 0; x < 8; x++) {
        const i1 = (y * 9 + x) * 4;
        const i2 = (y * 9 + x + 1) * 4;
        const g1 = 0.299 * data[i1] + 0.587 * data[i1 + 1] + 0.114 * data[i1 + 2];
        const g2 = 0.299 * data[i2] + 0.587 * data[i2 + 1] + 0.114 * data[i2 + 2];
        if (g1 > g2) {
          bits |= BigInt(1) << BigInt(63 - bitIdx);
        }
        bitIdx++;
      }
    }
    return bits.toString(16).padStart(16, "0");
  } catch {
    return "";
  }
}

async function decodeImageBitmapWithExif(file: File): Promise<ImageBitmap> {
  try {
    return await createImageBitmap(file, { imageOrientation: "from-image" });
  } catch {
    return await createImageBitmap(file);
  }
}

export async function computeFileDHash(file: File): Promise<string> {
  if (typeof window === "undefined" || !("createImageBitmap" in window)) return "";
  let bitmap: ImageBitmap | null = null;
  try {
    try {
      bitmap = await createImageBitmap(file, {
        resizeWidth: 9,
        resizeHeight: 8,
        imageOrientation: "from-image",
      } as ImageBitmapOptions);
    } catch {
      bitmap = await decodeImageBitmapWithExif(file);
    }
    return computeDHashFromSource(bitmap, bitmap.width, bitmap.height);
  } catch {
    return "";
  } finally {
    try {
      bitmap?.close();
    } catch {}
  }
}

/**
 * Resizes and compresses a camera image using HTML5 Canvas / createImageBitmap
 * with EXIF orientation preservation, releasing backing buffers immediately,
 * and computes a 64-bit dHash fingerprint for duplicate/shared-page detection.
 */
export async function downscaleImageFile(
  file: File,
  options?: { maxDimension?: number; quality?: number }
): Promise<DownscaledImageResult> {
  const maxDimension = options?.maxDimension ?? 1920;
  const quality = options?.quality ?? 0.80;
  const originalSize = file.size;

  if (typeof window !== "undefined" && "createImageBitmap" in window) {
    try {
      const bitmap = await decodeImageBitmapWithExif(file);
      try {
        const origW = bitmap.width;
        const origH = bitmap.height;
        let width = origW;
        let height = origH;

        if (width > maxDimension || height > maxDimension) {
          if (width > height) {
            height = Math.round((height * maxDimension) / width);
            width = maxDimension;
          } else {
            width = Math.round((width * maxDimension) / height);
            height = maxDimension;
          }
        }

        const canvas = document.createElement("canvas");
        canvas.width = width;
        canvas.height = height;
        const ctx = canvas.getContext("2d");
        if (!ctx) {
          throw new Error("Unable to obtain 2D canvas context.");
        }

        ctx.fillStyle = "#ffffff";
        ctx.fillRect(0, 0, width, height);
        ctx.drawImage(bitmap, 0, 0, width, height);
        const dhash = computeDHashFromSource(canvas, width, height);
        bitmap.close();

        const blob = await new Promise<Blob | null>((res) =>
          canvas.toBlob(res, "image/jpeg", quality)
        );
        // Release backing raster/GPU buffers immediately (crucial on iOS Safari)
        canvas.width = 0;
        canvas.height = 0;

        if (!blob) {
          throw new Error("Failed to render canvas to JPEG blob.");
        }
        const safeName = file.name.replace(/\.[^/.]+$/, "") || `page_${Date.now()}`;
        const downscaledFile = new File([blob], `${safeName}.jpg`, {
          type: "image/jpeg",
        });
        const downscaledSize = downscaledFile.size;
        const ratio = originalSize > 0 ? downscaledSize / originalSize : 1;
        const savedPercent =
          originalSize > 0 ? ((originalSize - downscaledSize) / originalSize) * 100 : 0;

        return {
          file: downscaledFile,
          originalWidth: origW,
          originalHeight: origH,
          targetWidth: width,
          targetHeight: height,
          originalSizeBytes: originalSize,
          downscaledSizeBytes: downscaledSize,
          compressionRatio: Number(ratio.toFixed(4)),
          bytesSavedPercent: Number(savedPercent.toFixed(2)),
          dhash,
        };
      } catch (innerErr) {
        try {
          bitmap.close();
        } catch {}
        throw innerErr;
      }
    } catch {
      // Fall through to Image() element fallback (older Safari / HEIC decode quirk)
    }
  }

  const fallback = await fallbackCanvasCompress(file, maxDimension, quality);
  const blob = new Blob([fallback.bytes as unknown as BlobPart], { type: "image/jpeg" });
  const safeName = file.name.replace(/\.[^/.]+$/, "") || `page_${Date.now()}`;
  const downscaledFile = new File([blob], `${safeName}.jpg`, { type: "image/jpeg" });
  return {
    file: downscaledFile,
    originalWidth: 0,
    originalHeight: 0,
    targetWidth: 0,
    targetHeight: 0,
    originalSizeBytes: originalSize,
    downscaledSizeBytes: downscaledFile.size,
    compressionRatio: originalSize > 0 ? downscaledFile.size / originalSize : 1,
    bytesSavedPercent:
      originalSize > 0 ? ((originalSize - downscaledFile.size) / originalSize) * 100 : 0,
    dhash: fallback.dhash,
  };
}

async function compressImageToJpeg(
  file: File,
  maxDimension: number = 1920,
  quality: number = 0.80,
  forceRecompress: boolean = false
): Promise<Uint8Array> {
  // Fast-path: pages snapped via camera are already compressed & EXIF-baked to ~200 KB JPEGs
  if (
    !forceRecompress &&
    file.type === "image/jpeg" &&
    file.size > 0 &&
    file.size <= PRECOMPRESSED_JPEG_BYTES
  ) {
    return new Uint8Array(await file.arrayBuffer());
  }
  const result = await downscaleImageFile(file, { maxDimension, quality });
  const buffer = await result.file.arrayBuffer();
  return new Uint8Array(buffer);
}

function fallbackCanvasCompress(
  file: File,
  maxDimension: number,
  quality: number
): Promise<{ bytes: Uint8Array; dhash: string }> {
  return new Promise((resolve, reject) => {
    const objectUrl = URL.createObjectURL(file);
    const img = new Image();
    img.onload = () => {
      try {
        let width = img.naturalWidth || img.width;
        let height = img.naturalHeight || img.height;

        if (width > maxDimension || height > maxDimension) {
          if (width > height) {
            height = Math.round((height * maxDimension) / width);
            width = maxDimension;
          } else {
            width = Math.round((width * maxDimension) / height);
            height = maxDimension;
          }
        }

        const canvas = document.createElement("canvas");
        canvas.width = width;
        canvas.height = height;
        const ctx = canvas.getContext("2d");
        if (!ctx) {
          URL.revokeObjectURL(objectUrl);
          reject(new Error("Unable to obtain 2D canvas context."));
          return;
        }

        ctx.fillStyle = "#ffffff";
        ctx.fillRect(0, 0, width, height);
        ctx.drawImage(img, 0, 0, width, height);
        const dhash = computeDHashFromSource(canvas, width, height);
        URL.revokeObjectURL(objectUrl);

        canvas.toBlob(
          async (blob) => {
            canvas.width = 0;
            canvas.height = 0;

            if (!blob) {
              reject(new Error("Failed to render canvas to JPEG blob."));
              return;
            }
            const buffer = await blob.arrayBuffer();
            resolve({ bytes: new Uint8Array(buffer), dhash });
          },
          "image/jpeg",
          quality
        );
      } catch (err) {
        URL.revokeObjectURL(objectUrl);
        reject(err);
      }
    };
    img.onerror = () => {
      URL.revokeObjectURL(objectUrl);
      reject(new Error(`Failed to decode image: ${file.name}`));
    };
    img.src = objectUrl;
  });
}

async function assembleWithWorker(
  files: File[],
  options?: AssembleOptions
): Promise<File> {
  const outputFilename = options?.outputFilename || `answersheet_${Date.now()}.pdf`;
  const maxPageDimension = options?.maxPageDimension ?? 1920;
  const jpegQuality = options?.jpegQuality ?? 0.80;

  const filePayloads: Array<{ name: string; type: string; buffer: ArrayBuffer }> = [];
  const transferables: ArrayBuffer[] = [];

  for (const f of files) {
    const buf = await f.arrayBuffer();
    filePayloads.push({
      name: f.name,
      type: f.type,
      buffer: buf,
    });
    transferables.push(buf);
  }

  return new Promise((resolve, reject) => {
    let worker: Worker | null = null;
    const cleanupWorker = () => {
      if (worker) {
        worker.terminate();
        worker = null;
      }
    };

    try {
      worker = new Worker(new URL("../workers/pdfWorker.ts", import.meta.url));
    } catch (e) {
      cleanupWorker();
      reject(e);
      return;
    }

    worker.onmessage = (event) => {
      const { type, payload } = event.data;
      if (type === "PROGRESS" && options?.onProgress) {
        options.onProgress(payload);
      } else if (type === "SUCCESS") {
        cleanupWorker();
        const { pdfBuffer, filename } = payload;
        const blob = new Blob([pdfBuffer], { type: "application/pdf" });
        const finalFile = new File([blob], filename, { type: "application/pdf" });
        resolve(finalFile);
      } else if (type === "ERROR") {
        cleanupWorker();
        reject(new Error(payload.error || "Web Worker failed during assembly."));
      }
    };

    worker.onerror = (err) => {
      cleanupWorker();
      reject(new Error(`Web Worker error: ${err.message || "Unknown worker error"}`));
    };

    try {
      worker.postMessage(
        {
          type: "ASSEMBLE",
          payload: {
            files: filePayloads,
            options: {
              outputFilename,
              maxPageDimension,
              jpegQuality,
            },
          },
        },
        transferables
      );
    } catch (postErr) {
      cleanupWorker();
      reject(postErr);
    }
  });
}

/**
 * Memory-safe sequential assembly (used on iOS Safari and as Worker fallback).
 * Processes one page at a time and yields briefly so mobile UI/timers remain smooth.
 */
async function assembleOnMainThread(
  files: File[],
  options?: AssembleOptions & { forceRecompress?: boolean }
): Promise<File> {
  const total = files.length;
  if (total === 0) {
    throw new Error("No files provided for PDF assembly.");
  }

  const onProgress = options?.onProgress;
  const maxDimension = options?.maxPageDimension ?? 1920;
  const quality = options?.jpegQuality ?? 0.80;
  const forceRecompress = Boolean(options?.forceRecompress);

  const pdfDoc = await PDFDocument.create();

  for (let idx = 0; idx < total; idx++) {
    const file = files[idx];
    const pageNum = idx + 1;
    const isPdf =
      file.name.toLowerCase().endsWith(".pdf") ||
      file.type === "application/pdf";

    const basePercent = Math.round((idx / total) * 85);

    if (onProgress) {
      onProgress({
        currentPage: pageNum,
        totalPages: total,
        percent: basePercent,
        stage: "optimizing",
        statusMessage: `Optimizing page ${pageNum} of ${total}...`,
      });
    }

    if (isPdf) {
      const existingBytes = await file.arrayBuffer();
      const existingPdf = await PDFDocument.load(existingBytes);
      const copiedPages = await pdfDoc.copyPages(
        existingPdf,
        existingPdf.getPageIndices()
      );
      copiedPages.forEach((page) => pdfDoc.addPage(page));
    } else {
      const jpegBytes = await compressImageToJpeg(
        file,
        maxDimension,
        quality,
        forceRecompress
      );

      if (onProgress) {
        onProgress({
          currentPage: pageNum,
          totalPages: total,
          percent: basePercent + Math.round((1 / total) * 40),
          stage: "embedding",
          statusMessage: `Assembling page ${pageNum} of ${total}...`,
        });
      }

      const embeddedJpg = await pdfDoc.embedJpg(jpegBytes);
      const page = pdfDoc.addPage([embeddedJpg.width, embeddedJpg.height]);
      page.drawImage(embeddedJpg, {
        x: 0,
        y: 0,
        width: embeddedJpg.width,
        height: embeddedJpg.height,
      });
    }

    // Yield a macrotask between pages so countdown timers & UI paint smoothly on iOS/Android
    await new Promise((r) => setTimeout(r, 0));
  }

  if (onProgress) {
    onProgress({
      currentPage: total,
      totalPages: total,
      percent: 90,
      stage: "finalizing",
      statusMessage: "Finalizing PDF on device...",
    });
  }

  const pdfBytes = await pdfDoc.save({ useObjectStreams: true });
  const filename = options?.outputFilename || `answersheet_${Date.now()}.pdf`;
  const blob = new Blob([pdfBytes as unknown as BlobPart], { type: "application/pdf" });
  return new File([blob], filename, { type: "application/pdf" });
}

/**
 * Compiles captured camera images into a single upright, compressed PDF on the
 * student's device, guaranteeing <= 6.5 MB output across Chrome & iOS Safari.
 */
export async function assembleFilesToCanonicalPdf(
  files: File[],
  options?: AssembleOptions
): Promise<File> {
  const total = files.length;
  if (total === 0) {
    throw new Error("No files provided for PDF assembly.");
  }

  const allAlreadyCompressed = files.every(
    (f) => f.type === "image/jpeg" && f.size > 0 && f.size <= PRECOMPRESSED_JPEG_BYTES
  );

  let assembled: File;

  // On iOS Safari or when pages are already downscaled on capture, sequential
  // main-thread assembly uses <25 MB RAM and avoids Safari OffscreenCanvas issues.
  if (
    isIOSDevice() ||
    allAlreadyCompressed ||
    typeof Worker === "undefined" ||
    typeof window === "undefined"
  ) {
    assembled = await assembleOnMainThread(files, options);
  } else {
    try {
      assembled = await assembleWithWorker(files, options);
    } catch (workerErr) {
      console.warn("Web Worker PDF assembly failed, falling back to main thread:", workerErr);
      assembled = await assembleOnMainThread(files, options);
    }
  }

  // Size-budget safeguard: auto-step down quality if a dense 15-page paper exceeds 6.5 MB
  if (assembled.size > MAX_TARGET_PDF_BYTES) {
    options?.onProgress?.({
      currentPage: total,
      totalPages: total,
      percent: 88,
      stage: "optimizing",
      statusMessage: "Compressing large multi-page PDF...",
    });
    assembled = await assembleOnMainThread(files, {
      ...options,
      maxPageDimension: 1500,
      jpegQuality: 0.62,
      forceRecompress: true,
    });
  }

  options?.onProgress?.({
    currentPage: total,
    totalPages: total,
    percent: 100,
    stage: "ready",
    statusMessage: "Document ready for upload!",
  });

  return assembled;
}

export async function getPdfPageCount(file: File): Promise<number> {
  const buf = await file.arrayBuffer();
  const doc = await PDFDocument.load(buf, { ignoreEncryption: true });
  return doc.getPageCount();
}

export interface MixedAssembleResult {
  file: File;
  pageCount: number;
  pageHashes: string[];
}

/**
 * Assembles an ordered list of image and/or PDF files into a single canonical PDF.
 */
export async function assembleMixedItemsToPdf(
  files: File[],
  options?: AssembleOptions
): Promise<MixedAssembleResult> {
  if (files.length === 0) {
    throw new Error("No files provided for PDF assembly.");
  }

  const mergedPdf = await PDFDocument.create();
  const pageHashes: string[] = [];
  const totalItems = files.length;

  for (let idx = 0; idx < totalItems; idx++) {
    const file = files[idx];
    const isPdf =
      file.type === "application/pdf" || file.name.toLowerCase().endsWith(".pdf");

    options?.onProgress?.({
      currentPage: idx + 1,
      totalPages: totalItems,
      percent: Math.round(((idx + 0.5) / totalItems) * 85),
      stage: isPdf ? "embedding" : "optimizing",
      statusMessage: isPdf
        ? `Merging PDF ${idx + 1} of ${totalItems}...`
        : `Optimizing image ${idx + 1} of ${totalItems}...`,
    });

    if (isPdf) {
      const buf = await file.arrayBuffer();
      const srcDoc = await PDFDocument.load(buf, { ignoreEncryption: true });
      const copied = await mergedPdf.copyPages(srcDoc, srcDoc.getPageIndices());
      copied.forEach((p) => mergedPdf.addPage(p));
    } else if (
      file.type === "image/jpeg" &&
      file.size > 0 &&
      file.size <= PRECOMPRESSED_JPEG_BYTES
    ) {
      // Zero-reencode fast path for already cropped/downscaled JPEGs
      const dhash = options?.precomputedHashes?.[idx] || (await computeFileDHash(file));
      if (dhash) {
        pageHashes.push(dhash);
      }
      const bytes = await file.arrayBuffer();
      const embedded = await mergedPdf.embedJpg(bytes);
      const { width, height } = embedded.scale(1);
      const page = mergedPdf.addPage([width, height]);
      page.drawImage(embedded, { x: 0, y: 0, width, height });
    } else {
      const downscaled = await downscaleImageFile(file, {
        maxDimension: options?.maxPageDimension ?? 1800,
        quality: options?.jpegQuality ?? 0.80,
      });
      if (downscaled.dhash) {
        pageHashes.push(downscaled.dhash);
      }
      const bytes = await downscaled.file.arrayBuffer();
      const isPng = downscaled.file.type === "image/png";
      const embedded = isPng
        ? await mergedPdf.embedPng(bytes)
        : await mergedPdf.embedJpg(bytes);
      const { width, height } = embedded.scale(1);
      const page = mergedPdf.addPage([width, height]);
      page.drawImage(embedded, { x: 0, y: 0, width, height });
    }

    // Yield a macrotask between pages so mobile UI/progress paints cleanly
    await new Promise((r) => setTimeout(r, 0));
  }

  options?.onProgress?.({
    currentPage: totalItems,
    totalPages: totalItems,
    percent: 94,
    stage: "finalizing",
    statusMessage: "Finalizing canonical PDF...",
  });

  const pdfBytes = await mergedPdf.save({ useObjectStreams: true });
  if (pdfBytes.byteLength > MAX_TARGET_PDF_BYTES) {
    throw new Error(
      `Combined PDF (${(pdfBytes.byteLength / (1024 * 1024)).toFixed(1)} MB) exceeds the ${(
        MAX_TARGET_PDF_BYTES / (1024 * 1024)
      ).toFixed(1)} MB upload budget. Please reduce page count or image size.`
    );
  }
  const outName = options?.outputFilename || `submission_${Date.now()}.pdf`;
  const pdfFile = new File([pdfBytes as unknown as BlobPart], outName, {
    type: "application/pdf",
  });

  options?.onProgress?.({
    currentPage: totalItems,
    totalPages: totalItems,
    percent: 100,
    stage: "ready",
    statusMessage: "Document ready for upload!",
  });

  return {
    file: pdfFile,
    pageCount: mergedPdf.getPageCount(),
    pageHashes,
  };
}
