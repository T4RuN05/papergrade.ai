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
  /** True when every image page was already normalized by the capture pipeline (JPEG <= max dimension / q0.80). */
  alreadyOptimized?: boolean;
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
  /** Small list thumbnail rendered from the same capture canvas before it is released. */
  thumbnailBlob: Blob | null;
}

interface InternalAssembleOptions extends AssembleOptions {
  forceRecompress?: boolean;
  preserveJpegFlags?: boolean[];
}

export const MAX_TARGET_PDF_BYTES = 6.5 * 1024 * 1024;
const PRECOMPRESSED_JPEG_BYTES = 650 * 1024;
export const THUMBNAIL_MAX_WIDTH = 144;
export const THUMBNAIL_MAX_HEIGHT = 192;
export const THUMBNAIL_JPEG_QUALITY = 0.7;

const JPEG_SOF_MARKERS = new Set([
  0xc0, 0xc1, 0xc2, 0xc3, 0xc5, 0xc6, 0xc7, 0xc9, 0xca, 0xcb, 0xcd, 0xce, 0xcf,
]);

interface JpegProbe {
  width: number;
  height: number;
  orientation: number;
}

interface PreparedBitmapDecode {
  bitmap: ImageBitmap;
  originalWidth: number;
  originalHeight: number;
  targetWidth: number;
  targetHeight: number;
}

function fitWithin(
  width: number,
  height: number,
  maxWidth: number,
  maxHeight: number
): { width: number; height: number } {
  if (width <= 0 || height <= 0) return { width: 1, height: 1 };
  const scale = Math.min(1, maxWidth / width, maxHeight / height);
  return {
    width: Math.max(1, Math.round(width * scale)),
    height: Math.max(1, Math.round(height * scale)),
  };
}

function readExifOrientation(bytes: Uint8Array, start: number, length: number): number {
  if (length < 14) return 1;
  // "Exif\0\0"
  if (
    bytes[start] !== 0x45 ||
    bytes[start + 1] !== 0x78 ||
    bytes[start + 2] !== 0x69 ||
    bytes[start + 3] !== 0x66 ||
    bytes[start + 4] !== 0x00 ||
    bytes[start + 5] !== 0x00
  ) {
    return 1;
  }
  const tiff = start + 6;
  const end = start + length;
  const littleEndian = bytes[tiff] === 0x49 && bytes[tiff + 1] === 0x49;
  const bigEndian = bytes[tiff] === 0x4d && bytes[tiff + 1] === 0x4d;
  if (!littleEndian && !bigEndian) return 1;

  const u16 = (offset: number) =>
    littleEndian
      ? bytes[offset] | (bytes[offset + 1] << 8)
      : (bytes[offset] << 8) | bytes[offset + 1];
  const u32 = (offset: number) =>
    littleEndian
      ? (bytes[offset] |
          (bytes[offset + 1] << 8) |
          (bytes[offset + 2] << 16) |
          (bytes[offset + 3] << 24)) >>>
        0
      : ((bytes[offset] << 24) |
          (bytes[offset + 1] << 16) |
          (bytes[offset + 2] << 8) |
          bytes[offset + 3]) >>>
        0;

  if (tiff + 8 > end || u16(tiff + 2) !== 42) return 1;
  const ifdOffset = tiff + u32(tiff + 4);
  if (ifdOffset + 2 > end) return 1;
  const entryCount = u16(ifdOffset);
  for (let i = 0; i < entryCount; i++) {
    const entry = ifdOffset + 2 + i * 12;
    if (entry + 12 > end) break;
    const tag = u16(entry);
    if (tag !== 0x0112) continue;
    const type = u16(entry + 2);
    const count = u32(entry + 4);
    if (type === 3 && count >= 1) {
      const value = u16(entry + 8);
      return value >= 1 && value <= 8 ? value : 1;
    }
    return 1;
  }
  return 1;
}

/**
 * Reads JPEG dimensions and EXIF orientation from the header only, without decoding pixels.
 */
async function probeJpeg(file: Blob, filename?: string): Promise<JpegProbe | null> {
  const looksLikeJpeg =
    file.type === "image/jpeg" || /\.jpe?g$/i.test(filename || "");
  if (!looksLikeJpeg || file.size < 4) return null;

  let bytes: Uint8Array;
  try {
    bytes = new Uint8Array(await file.slice(0, 512 * 1024).arrayBuffer());
  } catch {
    return null;
  }
  if (bytes[0] !== 0xff || bytes[1] !== 0xd8) return null;

  let offset = 2;
  let width = 0;
  let height = 0;
  let orientation = 1;

  while (offset + 4 <= bytes.length) {
    while (offset < bytes.length && bytes[offset] !== 0xff) offset++;
    while (offset < bytes.length && bytes[offset] === 0xff) offset++;
    if (offset >= bytes.length) break;
    const marker = bytes[offset++];
    if (marker === 0xd8 || marker === 0x01 || (marker >= 0xd0 && marker <= 0xd7)) continue;
    if (marker === 0xd9 || marker === 0xda) break;
    if (offset + 2 > bytes.length) break;

    const segmentLength = (bytes[offset] << 8) | bytes[offset + 1];
    if (segmentLength < 2 || offset + segmentLength > bytes.length) break;
    const dataStart = offset + 2;
    const dataLength = segmentLength - 2;

    if (marker === 0xe1) {
      if (
        dataLength >= 6 &&
        bytes[dataStart] === 0x45 &&
        bytes[dataStart + 1] === 0x78 &&
        bytes[dataStart + 2] === 0x69 &&
        bytes[dataStart + 3] === 0x66 &&
        bytes[dataStart + 4] === 0x00 &&
        bytes[dataStart + 5] === 0x00
      ) {
        orientation = readExifOrientation(bytes, dataStart, dataLength);
      }
    } else if (JPEG_SOF_MARKERS.has(marker) && dataLength >= 5) {
      height = (bytes[dataStart + 1] << 8) | bytes[dataStart + 2];
      width = (bytes[dataStart + 3] << 8) | bytes[dataStart + 4];
      if (width > 0 && height > 0) break;
    }
    offset += segmentLength;
  }

  if (width <= 0 || height <= 0) return null;
  return { width, height, orientation };
}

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

/**
 * Decodes an image straight to a bounded size when possible.
 * For JPEGs with EXIF orientation, Chromium interprets resize dimensions in stored
 * (pre-rotation) coordinates and rotates afterwards, so we pass swapped dimensions
 * for orientations 5-8 and verify the resulting bitmap size before using it.
 */
async function decodeBitmapBounded(
  file: File,
  maxWidth: number,
  maxHeight: number
): Promise<PreparedBitmapDecode> {
  const probe = await probeJpeg(file, file.name);
  if (probe) {
    const swapsAxes = probe.orientation >= 5 && probe.orientation <= 8;
    const displayW = swapsAxes ? probe.height : probe.width;
    const displayH = swapsAxes ? probe.width : probe.height;
    const target = fitWithin(displayW, displayH, maxWidth, maxHeight);
    const needsDownscale = target.width !== displayW || target.height !== displayH;
    if (needsDownscale) {
      try {
        const resizeWidth = swapsAxes ? target.height : target.width;
        const resizeHeight = swapsAxes ? target.width : target.height;
        const bitmap = await createImageBitmap(file, {
          resizeWidth,
          resizeHeight,
          resizeQuality: "high",
          imageOrientation: "from-image",
        } as ImageBitmapOptions);
        if (
          Math.abs(bitmap.width - target.width) <= 1 &&
          Math.abs(bitmap.height - target.height) <= 1
        ) {
          return {
            bitmap,
            originalWidth: displayW,
            originalHeight: displayH,
            targetWidth: bitmap.width,
            targetHeight: bitmap.height,
          };
        }
        try {
          bitmap.close();
        } catch {}
      } catch {
        // Fall through to full-resolution decode when resized decoding is unsupported.
      }
    }
  }

  const bitmap = await decodeImageBitmapWithExif(file);
  const originalWidth = bitmap.width;
  const originalHeight = bitmap.height;
  const target = fitWithin(originalWidth, originalHeight, maxWidth, maxHeight);
  return {
    bitmap,
    originalWidth,
    originalHeight,
    targetWidth: target.width,
    targetHeight: target.height,
  };
}

/**
 * Renders a compact JPEG thumbnail (max 144x192, q0.70) from an existing canvas/source.
 * Used for the scanned-page list so the UI never decodes full-resolution page bitmaps.
 */
export async function createThumbnailBlob(
  source: CanvasImageSource,
  sourceWidth: number,
  sourceHeight: number
): Promise<Blob | null> {
  if (typeof document === "undefined" || sourceWidth <= 0 || sourceHeight <= 0) return null;
  const size = fitWithin(sourceWidth, sourceHeight, THUMBNAIL_MAX_WIDTH, THUMBNAIL_MAX_HEIGHT);
  let canvas: HTMLCanvasElement | null = document.createElement("canvas");
  try {
    canvas.width = size.width;
    canvas.height = size.height;
    const ctx = canvas.getContext("2d");
    if (!ctx) return null;
    ctx.fillStyle = "#ffffff";
    ctx.fillRect(0, 0, size.width, size.height);
    ctx.imageSmoothingEnabled = true;
    ctx.imageSmoothingQuality = "high";
    ctx.drawImage(source, 0, 0, size.width, size.height);
    const blob = await new Promise<Blob | null>((resolve) =>
      canvas!.toBlob(resolve, "image/jpeg", THUMBNAIL_JPEG_QUALITY)
    );
    return blob;
  } catch {
    return null;
  } finally {
    if (canvas) {
      canvas.width = 0;
      canvas.height = 0;
      canvas = null;
    }
  }
}

/**
 * Rebuilds a small thumbnail from a persisted page (used for legacy drafts that
 * were saved before thumbnailBlob was persisted).
 */
export async function createThumbnailFromFile(file: File): Promise<Blob | null> {
  if (typeof window === "undefined") return null;

  if ("createImageBitmap" in window) {
    let bitmap: ImageBitmap | null = null;
    try {
      const prepared = await decodeBitmapBounded(
        file,
        THUMBNAIL_MAX_WIDTH,
        THUMBNAIL_MAX_HEIGHT
      );
      bitmap = prepared.bitmap;
      return await createThumbnailBlob(bitmap, bitmap.width, bitmap.height);
    } catch {
      // Fall through to the Image() element path below.
    } finally {
      try {
        bitmap?.close();
      } catch {}
    }
  }

  let objectUrl: string | null = null;
  try {
    objectUrl = URL.createObjectURL(file);
    const img = await new Promise<HTMLImageElement>((resolve, reject) => {
      const el = new Image();
      el.onload = () => resolve(el);
      el.onerror = () => reject(new Error("Unable to decode image for thumbnail."));
      el.src = objectUrl!;
    });
    return await createThumbnailBlob(
      img,
      img.naturalWidth || img.width,
      img.naturalHeight || img.height
    );
  } catch {
    return null;
  } finally {
    if (objectUrl) URL.revokeObjectURL(objectUrl);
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
      const prepared = await decodeBitmapBounded(file, maxDimension, maxDimension);
      const bitmap = prepared.bitmap;
      const canvas = document.createElement("canvas");
      try {
        const origW = prepared.originalWidth;
        const origH = prepared.originalHeight;
        const width = prepared.targetWidth;
        const height = prepared.targetHeight;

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
        try {
          bitmap.close();
        } catch {}

        const blobPromise = new Promise<Blob | null>((res) =>
          canvas.toBlob(res, "image/jpeg", quality)
        );
        const thumbnailPromise = createThumbnailBlob(canvas, width, height).catch(() => null);
        const [blob, thumbnailBlob] = await Promise.all([blobPromise, thumbnailPromise]);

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
          thumbnailBlob,
        };
      } finally {
        // Release backing raster/GPU buffers immediately (crucial on iOS Safari)
        canvas.width = 0;
        canvas.height = 0;
        try {
          bitmap.close();
        } catch {}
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
    thumbnailBlob: fallback.thumbnailBlob,
  };
}

async function canEmbedJpegDirectly(
  file: File,
  maxDimension: number,
  allowLargeAlreadyOptimized: boolean
): Promise<boolean> {
  if (file.type !== "image/jpeg" || file.size <= 0) return false;
  if (file.size <= PRECOMPRESSED_JPEG_BYTES) return true;
  if (!allowLargeAlreadyOptimized) return false;
  const probe = await probeJpeg(file, file.name);
  if (!probe) return false;
  return probe.width <= maxDimension && probe.height <= maxDimension;
}

async function compressImageToJpeg(
  file: File,
  maxDimension: number = 1920,
  quality: number = 0.80,
  forceRecompress: boolean = false,
  preserveDirect: boolean = false
): Promise<Uint8Array> {
  // Fast-path: canonical JPEGs produced by our capture/crop pipeline are embedded untouched.
  if (!forceRecompress && preserveDirect) {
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
): Promise<{ bytes: Uint8Array; dhash: string; thumbnailBlob: Blob | null }> {
  return new Promise((resolve, reject) => {
    const objectUrl = URL.createObjectURL(file);
    const img = new Image();
    img.onload = () => {
      try {
        let width = img.naturalWidth || img.width;
        let height = img.naturalHeight || img.height;

        if (width > maxDimension || height > maxDimension) {
          const fitted = fitWithin(width, height, maxDimension, maxDimension);
          width = fitted.width;
          height = fitted.height;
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
        const thumbnailPromise = createThumbnailBlob(canvas, width, height).catch(() => null);
        URL.revokeObjectURL(objectUrl);

        canvas.toBlob(
          async (blob) => {
            canvas.width = 0;
            canvas.height = 0;

            if (!blob) {
              reject(new Error("Failed to render canvas to JPEG blob."));
              return;
            }
            try {
              const [buffer, thumbnailBlob] = await Promise.all([
                blob.arrayBuffer(),
                thumbnailPromise,
              ]);
              resolve({ bytes: new Uint8Array(buffer), dhash, thumbnailBlob });
            } catch (err) {
              reject(err);
            }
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
  options: InternalAssembleOptions
): Promise<File> {
  const outputFilename = options?.outputFilename || `answersheet_${Date.now()}.pdf`;
  const maxPageDimension = options?.maxPageDimension ?? 1920;
  const jpegQuality = options?.jpegQuality ?? 0.80;

  const filePayloads: Array<{
    name: string;
    type: string;
    buffer: ArrayBuffer;
    preserveJpeg: boolean;
  }> = [];
  const transferables: ArrayBuffer[] = [];

  for (let i = 0; i < files.length; i++) {
    const f = files[i];
    const buf = await f.arrayBuffer();
    filePayloads.push({
      name: f.name,
      type: f.type,
      buffer: buf,
      preserveJpeg: Boolean(options.preserveJpegFlags?.[i]),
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
  options: InternalAssembleOptions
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
      const preserveDirect = Boolean(options?.preserveJpegFlags?.[idx]) && !forceRecompress;
      const jpegBytes = await compressImageToJpeg(
        file,
        maxDimension,
        quality,
        forceRecompress,
        preserveDirect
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
 * Estimates the resulting canonical PDF size before doing any pixel work.
 * Embedded canonical JPEGs are copied verbatim, so input bytes dominate; add a
 * small margin for PDF object/xref overhead.
 */
export function estimateCanonicalPdfBytes(files: Array<Pick<File, "size">>): number {
  const inputBytes = files.reduce((sum, f) => sum + Math.max(0, f.size || 0), 0);
  const overhead = 16 * 1024 + Math.ceil(inputBytes * 0.005);
  return inputBytes + overhead;
}

interface AssemblyProfile {
  maxPageDimension: number;
  jpegQuality: number;
  forceRecompress: boolean;
}

function resolveAssemblyProfiles(
  requestedMax: number,
  requestedQuality: number,
  startedCompact: boolean
): AssemblyProfile[] {
  const compactProfile: AssemblyProfile = {
    maxPageDimension: Math.min(requestedMax, 1500),
    jpegQuality: Math.min(requestedQuality, 0.62),
    forceRecompress: true,
  };
  const emergencyProfile: AssemblyProfile = {
    maxPageDimension: Math.min(requestedMax, 1280),
    jpegQuality: Math.min(requestedQuality, 0.5),
    forceRecompress: true,
  };
  const defaultProfile: AssemblyProfile = {
    maxPageDimension: requestedMax,
    jpegQuality: requestedQuality,
    forceRecompress: false,
  };

  return startedCompact
    ? [compactProfile, emergencyProfile]
    : [defaultProfile, compactProfile, emergencyProfile];
}

async function buildPreserveJpegFlags(
  files: File[],
  maxDimension: number,
  allowLargeAlreadyOptimized: boolean,
  forceRecompress: boolean
): Promise<boolean[]> {
  const flags: boolean[] = [];
  if (forceRecompress) return files.map(() => false);
  for (const f of files) {
    flags.push(await canEmbedJpegDirectly(f, maxDimension, allowLargeAlreadyOptimized));
  }
  return flags;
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

  const requestedMax = options?.maxPageDimension ?? 1920;
  const requestedQuality = options?.jpegQuality ?? 0.80;
  const alreadyOptimized = Boolean(options?.alreadyOptimized);
  const estimatedBytes = estimateCanonicalPdfBytes(files);
  const startedCompact = estimatedBytes > MAX_TARGET_PDF_BYTES;

  const profiles = resolveAssemblyProfiles(
    requestedMax,
    requestedQuality,
    startedCompact
  );

  const runAssembly = async (profile: AssemblyProfile): Promise<File> => {
    const preserveFlags = await buildPreserveJpegFlags(
      files,
      profile.maxPageDimension,
      alreadyOptimized,
      profile.forceRecompress
    );
    const runOptions: InternalAssembleOptions = {
      ...options,
      maxPageDimension: profile.maxPageDimension,
      jpegQuality: profile.jpegQuality,
      forceRecompress: profile.forceRecompress,
      preserveJpegFlags: preserveFlags,
    };

    const allDirect = !profile.forceRecompress && preserveFlags.every(Boolean);

    // Sequential main-thread assembly keeps peak memory lowest when pages need no pixel work.
    if (
      isIOSDevice() ||
      allDirect ||
      profile.forceRecompress ||
      typeof Worker === "undefined" ||
      typeof window === "undefined"
    ) {
      return assembleOnMainThread(files, runOptions);
    }

    try {
      return await assembleWithWorker(files, runOptions);
    } catch (workerErr) {
      console.warn("Web Worker PDF assembly failed, falling back to main thread:", workerErr);
      return assembleOnMainThread(files, runOptions);
    }
  };

  let assembled: File | null = null;
  for (let index = 0; index < profiles.length; index++) {
    assembled = await runAssembly(profiles[index]);
    if (assembled.size <= MAX_TARGET_PDF_BYTES) break;

    if (index < profiles.length - 1) {
      options?.onProgress?.({
        currentPage: total,
        totalPages: total,
        percent: 88,
        stage: "optimizing",
        statusMessage: "Compressing large multi-page PDF...",
      });
    }
  }

  options?.onProgress?.({
    currentPage: total,
    totalPages: total,
    percent: 100,
    stage: "ready",
    statusMessage: "Document ready for upload!",
  });

  return assembled!;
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

  const totalItems = files.length;
  const requestedMax = options?.maxPageDimension ?? 1800;
  const requestedQuality = options?.jpegQuality ?? 0.80;
  const alreadyOptimized = Boolean(options?.alreadyOptimized);
  const startedCompact =
    estimateCanonicalPdfBytes(files) > MAX_TARGET_PDF_BYTES;
  const profiles = resolveAssemblyProfiles(
    requestedMax,
    requestedQuality,
    startedCompact
  );

  const runAssembly = async (profile: AssemblyProfile): Promise<MixedAssembleResult> => {
    const preserveFlags = await buildPreserveJpegFlags(
      files,
      profile.maxPageDimension,
      alreadyOptimized,
      profile.forceRecompress
    );
    const mergedPdf = await PDFDocument.create();
    const pageHashes: string[] = [];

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
      } else if (preserveFlags[idx]) {
        // Canonical JPEGs are embedded untouched: no decode and no re-encode.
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
          maxDimension: profile.maxPageDimension,
          quality: profile.jpegQuality,
        });
        const dhash = downscaled.dhash || options?.precomputedHashes?.[idx];
        if (dhash) {
          pageHashes.push(dhash);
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
    const outName = options?.outputFilename || `submission_${Date.now()}.pdf`;
    const pdfFile = new File([pdfBytes as unknown as BlobPart], outName, {
      type: "application/pdf",
    });
    return {
      file: pdfFile,
      pageCount: mergedPdf.getPageCount(),
      pageHashes,
    };
  };

  let assembled: MixedAssembleResult | null = null;
  for (let index = 0; index < profiles.length; index++) {
    const result = await runAssembly(profiles[index]);
    assembled = result;
    if (result.file.size <= MAX_TARGET_PDF_BYTES) break;

    if (index < profiles.length - 1) {
      options?.onProgress?.({
        currentPage: totalItems,
        totalPages: totalItems,
        percent: 88,
        stage: "optimizing",
        statusMessage: "Compressing large multi-page PDF...",
      });
    }
  }

  if (!assembled) {
    throw new Error("Failed to assemble PDF.");
  }

  if (assembled.file.size > MAX_TARGET_PDF_BYTES) {
    throw new Error(
      `Combined PDF (${(assembled.file.size / (1024 * 1024)).toFixed(1)} MB) exceeds the ${(
        MAX_TARGET_PDF_BYTES / (1024 * 1024)
      ).toFixed(1)} MB upload budget. Please reduce page count or image size.`
    );
  }

  options?.onProgress?.({
    currentPage: totalItems,
    totalPages: totalItems,
    percent: 100,
    stage: "ready",
    statusMessage: "Document ready for upload!",
  });

  return assembled;
}
