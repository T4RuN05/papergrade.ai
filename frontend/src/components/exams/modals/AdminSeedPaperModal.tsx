"use client";

import React, { useState, useEffect, useMemo, useRef, useCallback } from "react";
import {
  Upload,
  FileText,
  Image as ImageIcon,
  ArrowUp,
  ArrowDown,
  Trash2,
  GripVertical,
  Search,
  Crop,
  AlertTriangle,
  CheckCircle2,
  Loader2,
  Camera,
  ShieldCheck,
} from "lucide-react";
import { ModalCard } from "@/components/ui";
import { InAppCameraModal, type SafeCameraCaptureMeta } from "@/components/student/InAppCameraModal";
import { SafeCropDrawerModal, type CropRect } from "@/components/student/SafeCropDrawerModal";
import { api } from "@/lib/api";
import {
  assembleMixedItemsToPdf,
  createThumbnailFromFile,
  downscaleImageFile,
  getPdfPageCount,
  type AssemblyProgress,
} from "@/lib/pdfAssembler";
import { clearRegisteredPdfCaches } from "@/lib/pdfCacheRegistry";
import { useToast } from "@/lib/ToastContext";

const MAX_SEED_PAGES = 25;

interface SeedCandidate {
  student_id: string;
  roll_number: string;
  full_name: string;
  batch_id: string;
  batch_name: string;
  has_submission: boolean;
  existing_submission_id?: string | null;
  existing_status?: string | null;
}

interface SeedFileItem {
  id: string;
  file: File;
  originalFile?: File;
  cropRotation?: number;
  cropRect?: CropRect;
  dhash?: string;
  kind: "image" | "pdf";
  thumbnailBlob?: Blob;
  /** Object URL for thumbnailBlob (never a full-resolution page URL). */
  previewUrl?: string;
  pageCount?: number;
}

interface AdminSeedPaperModalProps {
  isOpen: boolean;
  onClose: () => void;
  examId: string;
  examTitle: string;
  onSuccess: () => void;
}

async function computeSha256Hex(file: File): Promise<string | undefined> {
  if (typeof crypto === "undefined" || !crypto.subtle) return undefined;
  try {
    const buf = await file.arrayBuffer();
    const digest = await crypto.subtle.digest("SHA-256", buf);
    return Array.from(new Uint8Array(digest))
      .map((b) => b.toString(16).padStart(2, "0"))
      .join("");
  } catch {
    return undefined;
  }
}

function putFileWithProgress(
  url: string,
  method: string,
  file: File,
  headers: Record<string, string>,
  onProgress: (pct: number) => void
): Promise<void> {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open(method, url, true);
    xhr.timeout = 120000;
    Object.entries(headers).forEach(([k, v]) => xhr.setRequestHeader(k, v));
    xhr.upload.onprogress = (ev) => {
      if (ev.lengthComputable && ev.total > 0) {
        onProgress(Math.round((ev.loaded / ev.total) * 100));
      }
    };
    xhr.onload = () => {
      if (xhr.status >= 200 && xhr.status < 300) resolve();
      else reject(new Error(`Direct storage upload failed (${xhr.status})`));
    };
    xhr.onerror = () => reject(new Error("Network error uploading to R2 storage."));
    xhr.ontimeout = () => reject(new Error("Upload timed out."));
    xhr.send(file);
  });
}

export function AdminSeedPaperModal({
  isOpen,
  onClose,
  examId,
  examTitle,
  onSuccess,
}: AdminSeedPaperModalProps) {
  const { toast } = useToast();
  const [candidates, setCandidates] = useState<SeedCandidate[]>([]);
  const [loadingCandidates, setLoadingCandidates] = useState(false);
  const [studentQuery, setStudentQuery] = useState("");
  const [selectedStudentId, setSelectedStudentId] = useState<string>("");
  const [replaceConfirmed, setReplaceConfirmed] = useState(false);

  const [items, setItems] = useState<SeedFileItem[]>([]);
  const [editingItemId, setEditingItemId] = useState<string | null>(null);
  const [stageText, setStageText] = useState<string>("");
  const [progressPct, setProgressPct] = useState<number>(0);
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [seededCount, setSeededCount] = useState(0);
  const [isDragOver, setIsDragOver] = useState(false);
  const [safeCameraOpen, setSafeCameraOpen] = useState(false);
  const [safeCameraStartSlots, setSafeCameraStartSlots] = useState(MAX_SEED_PAGES);
  const [processingCamera, setProcessingCamera] = useState(false);
  const [canUseSafeCamera, setCanUseSafeCamera] = useState(false);
  const [isTouchDevice, setIsTouchDevice] = useState(false);

  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const nativeCameraInputRef = useRef<HTMLInputElement | null>(null);
  const safeQueueRef = useRef<Array<{ file: File; meta?: SafeCameraCaptureMeta }>>([]);
  const safeQueueRunningRef = useRef(false);
  const sessionGenRef = useRef(0);
  const mountedRef = useRef(true);
  const sortableRef = useRef<HTMLDivElement | null>(null);
  const sortableInstanceRef = useRef<any>(null);
  const dragDepthRef = useRef(0);

  // Detect browser camera & touch capabilities once on mount
  useEffect(() => {
    setCanUseSafeCamera(
      typeof navigator !== "undefined" && Boolean(navigator.mediaDevices?.getUserMedia)
    );
    setIsTouchDevice(
      typeof window !== "undefined" &&
        ("ontouchstart" in window ||
          navigator.maxTouchPoints > 0 ||
          Boolean(window.matchMedia?.("(pointer: coarse)").matches))
    );
  }, []);

  useEffect(() => {
    if (!isOpen) return;
    setLoadingCandidates(true);
    setStudentQuery("");
    setSelectedStudentId("");
    setReplaceConfirmed(false);
    setStageText("");
    setProgressPct(0);
    setSeededCount(0);
    setIsDragOver(false);
    dragDepthRef.current = 0;

    api
      .getAdminSeedCandidates(examId)
      .then((res) => {
        setCandidates(res.candidates || []);
      })
      .catch((err: any) => {
        toast.error(err.message || "Failed to load enrolled students");
      })
      .finally(() => setLoadingCandidates(false));
  }, [isOpen, examId, toast]);

  // Clean up object URLs and invalidate in-flight capture queues on close/unmount
  const itemsRef = useRef(items);
  itemsRef.current = items;
  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
      sessionGenRef.current += 1;
      safeQueueRef.current = [];
      itemsRef.current.forEach((it) => {
        if (it.previewUrl) URL.revokeObjectURL(it.previewUrl);
      });
    };
  }, []);
  useEffect(() => {
    if (isOpen) return;
    sessionGenRef.current += 1;
    safeQueueRef.current = [];
    setSafeCameraOpen(false);
    setProcessingCamera(false);
    setEditingItemId(null);
    if (nativeCameraInputRef.current) nativeCameraInputRef.current.value = "";
    setItems((prev) => {
      prev.forEach((it) => {
        if (it.previewUrl) URL.revokeObjectURL(it.previewUrl);
      });
      return [];
    });
  }, [isOpen]);

  // SortableJS drag-and-drop
  useEffect(() => {
    if (!sortableRef.current || items.length <= 1) return;
    let cancelled = false;
    import("sortablejs").then(({ default: Sortable }) => {
      if (cancelled || !sortableRef.current) return;
      if (sortableInstanceRef.current) {
        sortableInstanceRef.current.destroy();
        sortableInstanceRef.current = null;
      }
      sortableInstanceRef.current = new Sortable(sortableRef.current, {
        animation: 200,
        easing: "cubic-bezier(0.2, 0, 0, 1)",
        delay: 150,
        delayOnTouchOnly: true,
        touchStartThreshold: 5,
        filter: "button, a, input",
        preventOnFilter: false,
        draggable: ".sortable-page-card",
        ghostClass: "sortable-page-ghost",
        chosenClass: "sortable-page-chosen",
        dragClass: "sortable-page-drag",
        forceFallback: true,
        fallbackClass: "sortable-page-fallback",
        fallbackOnBody: true,
        swapThreshold: 1,
        invertSwap: false,
        onChoose: () => {
          if (typeof window !== "undefined" && "vibrate" in navigator) {
            try {
              navigator.vibrate?.(35);
            } catch {
              // Ignore vibrate failures
            }
          }
        },
        onEnd: (evt: any) => {
          if (
            evt.oldIndex === undefined ||
            evt.newIndex === undefined ||
            evt.oldIndex === evt.newIndex
          ) {
            return;
          }

          const parent = evt.from;
          const item = evt.item;
          item.remove();
          if (evt.oldIndex < parent.children.length) {
            parent.insertBefore(item, parent.children[evt.oldIndex]);
          } else {
            parent.appendChild(item);
          }

          setItems((prev) => {
            const next = [...prev];
            const [moved] = next.splice(evt.oldIndex, 1);
            next.splice(evt.newIndex, 0, moved);
            return next;
          });
        },
      });
    });
    return () => {
      cancelled = true;
      if (sortableInstanceRef.current) {
        sortableInstanceRef.current.destroy();
        sortableInstanceRef.current = null;
      }
    };
  }, [items.length]);

  const filteredCandidates = useMemo(() => {
    const q = studentQuery.trim().toLowerCase();
    if (!q) return candidates;
    return candidates.filter(
      (c) =>
        c.full_name.toLowerCase().includes(q) ||
        c.roll_number.toLowerCase().includes(q) ||
        (c.batch_name || "").toLowerCase().includes(q)
    );
  }, [candidates, studentQuery]);

  const selectedCandidate = useMemo(
    () => candidates.find((c) => c.student_id === selectedStudentId) || null,
    [candidates, selectedStudentId]
  );

  const editingItem = useMemo(
    () => items.find((it) => it.id === editingItemId) || null,
    [items, editingItemId]
  );

  const handleFilesSelected = useCallback(
    async (fileList: FileList | File[] | null) => {
      if (!fileList || fileList.length === 0) return;
      const gen = sessionGenRef.current;
      const incoming = Array.from(fileList);
      const added: SeedFileItem[] = [];

      const revokeAdded = () => {
        added.forEach((it) => {
          if (it.previewUrl) URL.revokeObjectURL(it.previewUrl);
        });
      };

      for (const file of incoming) {
        if (!mountedRef.current || gen !== sessionGenRef.current) {
          revokeAdded();
          return;
        }
        const isPdf =
          file.type === "application/pdf" || file.name.toLowerCase().endsWith(".pdf");
        const isImg = file.type.startsWith("image/");
        if (!isPdf && !isImg) continue;

        let pageCount = 1;
        let preparedFile = file;
        let dhash: string | undefined;
        let thumbnailBlob: Blob | undefined;
        if (isPdf) {
          try {
            pageCount = await getPdfPageCount(file);
          } catch {
            if (mountedRef.current && gen === sessionGenRef.current) {
              toast.error(`Skipped "${file.name}": encrypted or unreadable PDF.`);
            }
            continue;
          }
        } else {
          try {
            const downscaled = await downscaleImageFile(file, {
              maxDimension: 1800,
              quality: 0.8,
            });
            preparedFile = downscaled.file;
            dhash = downscaled.dhash || undefined;
            thumbnailBlob = downscaled.thumbnailBlob || undefined;
          } catch {
            // Fall back to raw file if pre-downscale fails
          }
          if (!thumbnailBlob) {
            thumbnailBlob =
              (await createThumbnailFromFile(preparedFile).catch(() => null)) || undefined;
          }
        }
        if (!mountedRef.current || gen !== sessionGenRef.current) {
          revokeAdded();
          return;
        }
        added.push({
          id: `seed_${Date.now()}_${Math.random().toString(36).slice(2, 8)}`,
          file: preparedFile,
          dhash,
          kind: isPdf ? "pdf" : "image",
          thumbnailBlob,
          previewUrl:
            isImg && thumbnailBlob ? URL.createObjectURL(thumbnailBlob) : undefined,
          pageCount,
        });
      }

      if (!mountedRef.current || gen !== sessionGenRef.current) {
        revokeAdded();
        return;
      }
      if (added.length > 0) {
        setItems((prev) => [...prev, ...added]);
      }
      if (fileInputRef.current) fileInputRef.current.value = "";
    },
    [toast]
  );

  // Desktop Ctrl+V / Cmd+V clipboard paste for copied screenshots, images, or PDFs
  useEffect(() => {
    if (!isOpen || editingItemId || isSubmitting || safeCameraOpen || processingCamera) return;

    const onPaste = (e: ClipboardEvent) => {
      const data = e.clipboardData;
      if (!data) return;

      const rawFiles: File[] = [];
      if (data.items && data.items.length > 0) {
        for (let i = 0; i < data.items.length; i++) {
          const item = data.items[i];
          if (item.kind === "file") {
            const f = item.getAsFile();
            if (
              f &&
              (f.type.startsWith("image/") ||
                f.type === "application/pdf" ||
                f.name.toLowerCase().endsWith(".pdf"))
            ) {
              rawFiles.push(f);
            }
          }
        }
      }

      if (rawFiles.length === 0 && data.files && data.files.length > 0) {
        for (let i = 0; i < data.files.length; i++) {
          const f = data.files[i];
          if (
            f.type.startsWith("image/") ||
            f.type === "application/pdf" ||
            f.name.toLowerCase().endsWith(".pdf")
          ) {
            rawFiles.push(f);
          }
        }
      }

      if (rawFiles.length === 0) return;

      e.preventDefault();
      const stamp = Date.now().toString().slice(-4);
      const namedFiles = rawFiles.map((f, idx) => {
        const isGeneric = !f.name || /^image\.(png|jpe?g|webp|gif|bmp)$/i.test(f.name);
        if (!isGeneric) return f;
        const ext = f.type === "application/pdf" ? "pdf" : f.type.split("/")[1] || "png";
        return new File([f], `pasted_${stamp}_${idx + 1}.${ext}`, {
          type: f.type || "image/png",
        });
      });
      void handleFilesSelected(namedFiles);
    };

    window.addEventListener("paste", onPaste);
    return () => window.removeEventListener("paste", onPaste);
  }, [isOpen, editingItemId, isSubmitting, safeCameraOpen, processingCamera, handleFilesSelected]);

  const hasDraggedFiles = (e: React.DragEvent) =>
    Array.from(e.dataTransfer?.types || []).includes("Files");

  const handleDropzoneDragEnter = (e: React.DragEvent) => {
    if (isSubmitting || safeCameraOpen || processingCamera || !hasDraggedFiles(e)) return;
    e.preventDefault();
    e.stopPropagation();
    dragDepthRef.current += 1;
    setIsDragOver(true);
  };

  const handleDropzoneDragOver = (e: React.DragEvent) => {
    if (isSubmitting || safeCameraOpen || processingCamera || !hasDraggedFiles(e)) return;
    e.preventDefault();
    e.stopPropagation();
    if (e.dataTransfer) e.dataTransfer.dropEffect = "copy";
    if (!isDragOver) setIsDragOver(true);
  };

  const handleDropzoneDragLeave = (e: React.DragEvent) => {
    if (isSubmitting || safeCameraOpen || processingCamera || !hasDraggedFiles(e)) return;
    e.preventDefault();
    e.stopPropagation();
    dragDepthRef.current = Math.max(0, dragDepthRef.current - 1);
    if (dragDepthRef.current === 0) setIsDragOver(false);
  };

  const handleDropzoneDrop = (e: React.DragEvent) => {
    if (!hasDraggedFiles(e)) return;
    e.preventDefault();
    e.stopPropagation();
    dragDepthRef.current = 0;
    setIsDragOver(false);
    if (isSubmitting || safeCameraOpen || processingCamera) return;
    void handleFilesSelected(e.dataTransfer?.files || null);
  };

  const moveItem = (index: number, dir: -1 | 1) => {
    const target = index + dir;
    if (target < 0 || target >= items.length) return;
    setItems((prev) => {
      const next = [...prev];
      const [moved] = next.splice(index, 1);
      next.splice(target, 0, moved);
      return next;
    });
  };

  const removeItem = (id: string) => {
    setItems((prev) => {
      const found = prev.find((it) => it.id === id);
      if (found?.previewUrl) URL.revokeObjectURL(found.previewUrl);
      return prev.filter((it) => it.id !== id);
    });
  };

  const totalEstimatedPages = useMemo(
    () => items.reduce((sum, it) => sum + (it.pageCount || 1), 0),
    [items]
  );

  // Serialized FIFO queue for Safe Camera captures (prevents out-of-order pages & OOM bursts)
  const drainSafeCameraQueue = useCallback(async () => {
    if (safeQueueRunningRef.current) return;
    safeQueueRunningRef.current = true;
    const gen = sessionGenRef.current;
    if (mountedRef.current) setProcessingCamera(true);
    try {
      while (safeQueueRef.current.length > 0) {
        if (!mountedRef.current || gen !== sessionGenRef.current) break;
        const entry = safeQueueRef.current.shift();
        if (!entry) continue;
        const { file: rawFile, meta } = entry;
        let preparedFile = rawFile;
        let dhash: string | undefined;
        let thumbnailBlob: Blob | undefined;
        try {
          try {
            const downscaled = await downscaleImageFile(rawFile, {
              maxDimension: 1800,
              quality: 0.8,
            });
            preparedFile = downscaled.file;
            dhash = downscaled.dhash || undefined;
            thumbnailBlob = downscaled.thumbnailBlob || undefined;
          } catch {
            // Fall back to raw captured file if pre-downscale fails
          }
          if (!thumbnailBlob) {
            thumbnailBlob =
              (await createThumbnailFromFile(preparedFile).catch(() => null)) || undefined;
          }
          if (!mountedRef.current || gen !== sessionGenRef.current) break;

          const previewUrl = thumbnailBlob ? URL.createObjectURL(thumbnailBlob) : undefined;
          const newItem: SeedFileItem = {
            id: `seed_cam_${Date.now()}_${Math.random().toString(36).slice(2, 8)}`,
            file: preparedFile,
            originalFile: meta?.originalFile || preparedFile,
            cropRotation: meta?.cropRotation,
            cropRect: meta?.cropRect,
            dhash,
            kind: "image",
            thumbnailBlob,
            previewUrl,
            pageCount: 1,
          };

          setItems((prev) => {
            const currentPages = prev.reduce((sum, it) => sum + (it.pageCount || 1), 0);
            if (currentPages >= MAX_SEED_PAGES) {
              if (previewUrl) URL.revokeObjectURL(previewUrl);
              return prev;
            }
            return [...prev, newItem];
          });
        } catch (err: any) {
          if (mountedRef.current && gen === sessionGenRef.current) {
            toast.error(err?.message || `Failed to process captured page ${rawFile.name}.`);
          }
        }
      }
    } finally {
      safeQueueRunningRef.current = false;
      if (mountedRef.current) setProcessingCamera(false);
    }
  }, [toast]);

  const openSafeCamera = useCallback(() => {
    if (isSubmitting || processingCamera || Boolean(editingItemId)) return;
    const remaining = Math.max(0, MAX_SEED_PAGES - totalEstimatedPages);
    if (remaining <= 0) {
      toast.error(`${MAX_SEED_PAGES}-page limit reached. Remove a page before scanning more.`);
      return;
    }
    setSafeCameraStartSlots(remaining);
    setSafeCameraOpen(true);
  }, [isSubmitting, processingCamera, editingItemId, totalEstimatedPages, toast]);

  const closeSafeCamera = useCallback(() => setSafeCameraOpen(false), []);

  const handleSafeCameraCapture = useCallback(
    (file: File, meta?: SafeCameraCaptureMeta) => {
      safeQueueRef.current.push({ file, meta });
      void drainSafeCameraQueue();
    },
    [drainSafeCameraQueue]
  );

  const handleNativeCameraSelected = useCallback(
    (e: React.ChangeEvent<HTMLInputElement>) => {
      const files = e.target.files;
      void handleFilesSelected(files);
      if (nativeCameraInputRef.current) nativeCameraInputRef.current.value = "";
    },
    [handleFilesSelected]
  );

  const handleSeedSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!selectedCandidate) {
      toast.error("Select a student first.");
      return;
    }
    if (selectedCandidate.has_submission && !replaceConfirmed) {
      toast.error("Confirm replacing the student's existing submission.");
      return;
    }
    if (items.length === 0) {
      toast.error("Import at least one image or PDF.");
      return;
    }
    if (totalEstimatedPages > MAX_SEED_PAGES) {
      toast.error(`Total pages (${totalEstimatedPages}) exceeds the ${MAX_SEED_PAGES}-page limit.`);
      return;
    }

    setIsSubmitting(true);
    try {
      // Release cached question-paper / answer-key PDFs before allocating memory for seeding.
      clearRegisteredPdfCaches();

      setStageText("Assembling canonical PDF...");
      setProgressPct(10);
      const assembled = await assembleMixedItemsToPdf(
        items.map((it) => it.file),
        {
          outputFilename: `${selectedCandidate.roll_number}_seeded.pdf`,
          maxPageDimension: 1800,
          jpegQuality: 0.8,
          alreadyOptimized: true,
          precomputedHashes: items.map((it) => it.dhash),
          onProgress: (p: AssemblyProgress) => {
            setStageText(p.statusMessage);
            setProgressPct(Math.round(p.percent * 0.45));
          },
        }
      );

      setStageText("Computing integrity checksum...");
      setProgressPct(50);
      const sha256 = await computeSha256Hex(assembled.file);

      setStageText("Requesting HMAC R2 upload signature...");
      setProgressPct(55);
      const authRes = await api.requestAdminSeedUpload(examId, {
        student_id: selectedCandidate.student_id,
        roll_number: selectedCandidate.roll_number,
        batch_id: selectedCandidate.batch_id,
        replace_existing: selectedCandidate.has_submission && replaceConfirmed,
      });

      setStageText("Uploading PDF directly to R2...");
      await putFileWithProgress(
        authRes.upload_url,
        authRes.method || "PUT",
        assembled.file,
        authRes.headers || { "Content-Type": "application/pdf" },
        (pct) => setProgressPct(55 + Math.round(pct * 0.35))
      );

      setStageText("Confirming submission...");
      setProgressPct(95);
      await api.confirmAdminSeedUpload(examId, {
        student_id: selectedCandidate.student_id,
        roll_number: selectedCandidate.roll_number,
        student_name: selectedCandidate.full_name,
        batch_id: selectedCandidate.batch_id,
        storage_key: authRes.destination_key,
        upload_session_id: authRes.upload_session_id,
        file_size_bytes: assembled.file.size,
        page_count: assembled.pageCount,
        sha256_hash: sha256,
        page_hashes: assembled.pageHashes,
        replace_existing: selectedCandidate.has_submission && replaceConfirmed,
      });

      setProgressPct(100);
      const seededStudentId = selectedCandidate.student_id;
      toast.success(
        `Seeded ${assembled.pageCount} page(s) for ${selectedCandidate.full_name} (${selectedCandidate.roll_number}).`,
        { title: "Paper Seeded" }
      );
      onSuccess();

      // Keep modal open until manually closed; reset per-student draft for fast sequential seeding
      setCandidates((prev) =>
        prev.map((c) =>
          c.student_id === seededStudentId ? { ...c, has_submission: true } : c
        )
      );
      api
        .getAdminSeedCandidates(examId)
        .then((res) => setCandidates(res.candidates || []))
        .catch(() => {});

      sessionGenRef.current += 1;
      safeQueueRef.current = [];
      setSafeCameraOpen(false);
      setProcessingCamera(false);
      setItems((prev) => {
        prev.forEach((it) => {
          if (it.previewUrl) URL.revokeObjectURL(it.previewUrl);
        });
        return [];
      });
      setSelectedStudentId("");
      setReplaceConfirmed(false);
      setStageText("");
      setProgressPct(0);
      setSeededCount((c) => c + 1);
      if (fileInputRef.current) fileInputRef.current.value = "";
      if (nativeCameraInputRef.current) nativeCameraInputRef.current.value = "";
    } catch (err: any) {
      toast.error(err.message || "Failed to seed answer sheet.", {
        title: "Seeding Failed",
      });
    } finally {
      setIsSubmitting(false);
    }
  };

  return (
    <>
      <ModalCard
        isOpen={isOpen}
        onClose={onClose}
        title="Manual Paper Seeding (Root Admin)"
        disableClose={isSubmitting || safeCameraOpen || processingCamera}
        preventBackdropClose={isSubmitting || safeCameraOpen || processingCamera}
        maxWidth="max-w-2xl"
      >
        <form onSubmit={handleSeedSubmit} className="space-y-4">
          <p className="text-xs text-ink-muted -mt-1">
            Assemble images or PDFs client-side and upload directly to R2 for{" "}
            <span className="font-medium text-ink">{examTitle}</span>. No notifications are sent.
          </p>

          {/* 1. Student Selector */}
          <div className="space-y-2">
            <label className="block text-xs font-semibold text-ink">1. Select Enrolled Student</label>
            <div className="relative">
              <Search className="h-3.5 w-3.5 text-ink-muted absolute left-2.5 top-1/2 -translate-y-1/2 pointer-events-none" />
              <input
                type="text"
                value={studentQuery}
                onChange={(e) => setStudentQuery(e.target.value)}
                placeholder="Search by roll number, name, or batch..."
                className="pl-8 pr-3 h-9 w-full text-xs rounded-md border border-hairline bg-surface text-ink focus:outline-none focus:border-primary"
              />
            </div>

            <div className="max-h-40 overflow-y-auto rounded-md border border-hairline divide-y divide-hairline bg-canvas-soft/40">
              {loadingCandidates ? (
                <div className="p-4 text-center text-xs text-ink-muted flex items-center justify-center gap-2">
                  <Loader2 className="h-3.5 w-3.5 animate-spin" />
                  <span>Loading enrolled students...</span>
                </div>
              ) : filteredCandidates.length === 0 ? (
                <div className="p-4 text-center text-xs text-ink-muted">No matching students found.</div>
              ) : (
                filteredCandidates.map((c) => {
                  const isSelected = c.student_id === selectedStudentId;
                  return (
                    <button
                      key={c.student_id}
                      type="button"
                      onClick={() => {
                        setSelectedStudentId(c.student_id);
                        setReplaceConfirmed(false);
                      }}
                      className={`w-full px-3 py-2 text-left flex items-center justify-between gap-2 text-xs transition-colors cursor-pointer ${
                        isSelected ? "bg-primary/10" : "hover:bg-surface"
                      }`}
                    >
                      <div className="min-w-0">
                        <span className="font-mono font-semibold text-ink">{c.roll_number}</span>
                        <span className="mx-1.5 text-ink-muted">•</span>
                        <span className="font-medium text-ink">{c.full_name}</span>
                        {c.batch_name && (
                          <span className="ml-2 text-[10px] text-ink-muted">({c.batch_name})</span>
                        )}
                      </div>
                      <span
                        className={`shrink-0 px-2 py-0.5 rounded-full text-[10px] font-medium border ${
                          c.has_submission
                            ? "bg-amber-50 text-amber-700 border-amber-200 dark:bg-amber-950/40 dark:text-amber-300 dark:border-amber-800/60"
                            : "bg-surface text-ink-secondary border-hairline"
                        }`}
                      >
                        {c.has_submission ? "Submitted (Replace)" : "Missing"}
                      </span>
                    </button>
                  );
                })
              )}
            </div>

            {selectedCandidate?.has_submission && (
              <label className="flex items-start gap-2 rounded-md border border-amber-300/80 dark:border-amber-800/70 bg-amber-50/60 dark:bg-amber-950/30 p-2.5 text-xs text-amber-900 dark:text-amber-200 cursor-pointer">
                <input
                  type="checkbox"
                  checked={replaceConfirmed}
                  onChange={(e) => setReplaceConfirmed(e.target.checked)}
                  className="mt-0.5 h-3.5 w-3.5 accent-primary"
                />
                <span>
                  <AlertTriangle className="h-3.5 w-3.5 inline mr-1 -mt-0.5" />
                  <strong>{selectedCandidate.full_name}</strong> already has a submission. Check to replace it permanently.
                </span>
              </label>
            )}
          </div>

          {/* 2. Import Images & PDFs */}
          <div
            onDragEnter={handleDropzoneDragEnter}
            onDragOver={handleDropzoneDragOver}
            onDragLeave={handleDropzoneDragLeave}
            onDrop={handleDropzoneDrop}
            className={`space-y-2 rounded-lg transition-all ${
              isDragOver ? "ring-2 ring-primary/30 bg-primary/5 p-2 -m-2" : ""
            }`}
          >
            <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-2">
              <label className="text-xs font-semibold text-ink">
                2. Import &amp; Order Pages ({items.length} file{items.length === 1 ? "" : "s"} ·{" "}
                {totalEstimatedPages} page{totalEstimatedPages === 1 ? "" : "s"})
              </label>
              <div className="flex flex-wrap items-center gap-1.5">
                {canUseSafeCamera && (
                  <button
                    type="button"
                    onClick={openSafeCamera}
                    disabled={
                      isSubmitting ||
                      safeCameraOpen ||
                      processingCamera ||
                      Boolean(editingItemId) ||
                      totalEstimatedPages >= MAX_SEED_PAGES
                    }
                    className="notion-btn-utility min-h-0 h-7 px-2.5 text-xs disabled:opacity-45"
                    title="Scan multiple pages inside the Safe Camera drawer with review & crop"
                  >
                    <ShieldCheck className="h-3 w-3 text-primary shrink-0" />
                    <span>Safe Camera</span>
                  </button>
                )}
                {isTouchDevice && (
                  <button
                    type="button"
                    onClick={() => nativeCameraInputRef.current?.click()}
                    disabled={
                      isSubmitting ||
                      safeCameraOpen ||
                      processingCamera ||
                      totalEstimatedPages >= MAX_SEED_PAGES
                    }
                    className="notion-btn-utility min-h-0 h-7 px-2.5 text-xs disabled:opacity-45"
                    title="Take a photo using the native device camera"
                  >
                    <Camera className="h-3 w-3 shrink-0" />
                    <span>Camera</span>
                  </button>
                )}
                <button
                  type="button"
                  onClick={() => fileInputRef.current?.click()}
                  disabled={isSubmitting || safeCameraOpen || processingCamera}
                  className="notion-btn-utility min-h-0 h-7 px-2.5 text-xs disabled:opacity-45"
                >
                  <Upload className="h-3 w-3 shrink-0" />
                  <span>Add Images / PDFs</span>
                </button>
              </div>
              <input
                ref={nativeCameraInputRef}
                type="file"
                accept="image/*"
                capture="environment"
                onChange={handleNativeCameraSelected}
                className="hidden"
              />
              <input
                ref={fileInputRef}
                type="file"
                multiple
                accept="image/*,.pdf,application/pdf"
                onChange={(e) => handleFilesSelected(e.target.files)}
                className="hidden"
              />
            </div>

            {processingCamera && (
              <div className="flex items-center gap-2 rounded-md border border-hairline bg-canvas-soft px-3 py-2 text-xs text-ink-secondary">
                <Loader2 className="h-3.5 w-3.5 animate-spin text-primary shrink-0" />
                <span>Processing captured pages...</span>
              </div>
            )}

            {items.length === 0 ? (
              <button
                type="button"
                onClick={() => fileInputRef.current?.click()}
                disabled={isSubmitting || safeCameraOpen || processingCamera}
                className={`w-full rounded-lg border border-dashed p-6 text-center transition-colors cursor-pointer disabled:opacity-45 disabled:cursor-not-allowed ${
                  isDragOver
                    ? "border-primary bg-primary/10"
                    : "border-hairline bg-canvas-soft/40 hover:bg-canvas-soft/80"
                }`}
              >
                <Upload
                  className={`h-5 w-5 mx-auto mb-1.5 ${
                    isDragOver ? "text-primary" : "text-ink-muted"
                  }`}
                />
                <p className="text-xs font-medium text-ink">
                  {isDragOver
                    ? "Drop images or PDFs to add them"
                    : "Click, drag & drop, or paste (Ctrl+V) images or PDFs"}
                </p>
                <p className="text-[11px] text-ink-muted mt-0.5">
                  Drag rows to reorder, crop/rotate images, and merge everything into one PDF.
                </p>
              </button>
            ) : (
              <div
                ref={sortableRef}
                className={`max-h-56 overflow-y-auto rounded-md border divide-y divide-hairline bg-surface transition-colors ${
                  isDragOver ? "border-primary" : "border-hairline"
                }`}
              >
                {items.map((item, idx) => (
                  <div
                    key={item.id}
                    data-id={item.id}
                    className={`sortable-page-card flex items-center justify-between gap-2 p-2 text-xs select-none cursor-grab active:cursor-grabbing transition-colors duration-150 ${
                      isSubmitting ? "opacity-60 pointer-events-none" : "hover:bg-canvas-soft/60"
                    }`}
                  >
                    <div className="flex items-center gap-2 min-w-0">
                      <span className="flex sm:hidden items-center justify-center text-ink-muted/50 touch-none py-1 -ml-0.5 shrink-0">
                        <GripVertical className="h-4 w-4" />
                      </span>
                      {item.kind === "image" && item.previewUrl ? (
                        <img
                          src={item.previewUrl}
                          alt={item.file.name}
                          className="h-9 w-9 rounded object-cover border border-hairline shrink-0 pointer-events-none"
                        />
                      ) : (
                        <div className="h-9 w-9 rounded bg-canvas-soft border border-hairline flex items-center justify-center shrink-0 pointer-events-none">
                          {item.kind === "pdf" ? (
                            <FileText className="h-4 w-4 text-primary" />
                          ) : (
                            <ImageIcon className="h-4 w-4 text-ink-muted" />
                          )}
                        </div>
                      )}
                      <div className="min-w-0 pointer-events-none">
                        <p className="font-medium text-ink truncate">
                          #{idx + 1} · {item.file.name}
                        </p>
                        <p className="text-[10px] text-ink-muted font-mono">
                          {item.kind.toUpperCase()} · {item.pageCount || 1}{" "}
                          {(item.pageCount || 1) === 1 ? "pg" : "pgs"} ·{" "}
                          {(item.file.size / 1024).toFixed(0)} KB
                        </p>
                      </div>
                    </div>

                    <div className="flex items-center gap-1 shrink-0">
                      {item.kind === "image" && (
                        <button
                          type="button"
                          onClick={() => setEditingItemId(item.id)}
                          disabled={isSubmitting}
                          className="notion-btn-utility min-h-0 h-7 px-2"
                          title="Crop & Rotate image"
                        >
                          <Crop className="h-3 w-3" />
                        </button>
                      )}
                      <button
                        type="button"
                        onClick={() => moveItem(idx, -1)}
                        disabled={isSubmitting || idx === 0}
                        className="hidden sm:inline-flex notion-btn-utility min-h-0 h-7 px-1.5 disabled:opacity-40"
                        title="Move up"
                      >
                        <ArrowUp className="h-3 w-3" />
                      </button>
                      <button
                        type="button"
                        onClick={() => moveItem(idx, 1)}
                        disabled={isSubmitting || idx === items.length - 1}
                        className="hidden sm:inline-flex notion-btn-utility min-h-0 h-7 px-1.5 disabled:opacity-40"
                        title="Move down"
                      >
                        <ArrowDown className="h-3 w-3" />
                      </button>
                      <span className="h-4 w-px bg-hairline mx-0.5" aria-hidden="true" />
                      <button
                        type="button"
                        onClick={() => removeItem(item.id)}
                        disabled={isSubmitting}
                        className="notion-btn-utility min-h-0 h-7 px-1.5 text-rose-600"
                        title="Remove"
                      >
                        <Trash2 className="h-3 w-3" />
                      </button>
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>

          {isSubmitting && (
            <div className="space-y-1.5 rounded-md border border-hairline bg-canvas-soft p-3">
              <div className="flex items-center justify-between text-xs">
                <span className="font-medium text-ink">{stageText}</span>
                <span className="font-mono text-ink-muted">{progressPct}%</span>
              </div>
              <div className="h-1.5 w-full rounded-full bg-surface overflow-hidden">
                <div
                  className="h-full bg-primary transition-all duration-200"
                  style={{ width: `${progressPct}%` }}
                />
              </div>
            </div>
          )}

          <div className="flex items-center justify-between gap-2 pt-2 border-t border-hairline">
            <div className="text-[11px] text-ink-muted">
              {seededCount > 0 ? (
                <span className="text-emerald-600 dark:text-emerald-400 font-medium">
                  Seeded {seededCount} paper{seededCount === 1 ? "" : "s"} this session
                </span>
              ) : null}
            </div>
            <div className="flex items-center gap-2">
              <button
                type="button"
                onClick={onClose}
                disabled={isSubmitting || safeCameraOpen || processingCamera}
                className="notion-btn-utility disabled:opacity-45"
              >
                {seededCount > 0 ? "Done" : "Close"}
              </button>
              <button
                type="submit"
                disabled={
                  isSubmitting ||
                  safeCameraOpen ||
                  processingCamera ||
                  !selectedCandidate ||
                  items.length === 0 ||
                  totalEstimatedPages > MAX_SEED_PAGES ||
                  (selectedCandidate.has_submission && !replaceConfirmed)
                }
                className="notion-btn-primary disabled:opacity-50"
              >
                <CheckCircle2 className="h-3.5 w-3.5 shrink-0" />
                <span>{isSubmitting ? "Seeding..." : "Assemble & Seed to R2"}</span>
              </button>
            </div>
          </div>
        </form>
      </ModalCard>

      <SafeCropDrawerModal
        isOpen={Boolean(editingItem)}
        file={editingItem ? editingItem.originalFile || editingItem.file : null}
        initialRotation={editingItem?.cropRotation}
        initialCrop={editingItem?.cropRect}
        title={editingItem ? `Crop & Rotate: ${editingItem.file.name}` : "Crop & Rotate"}
        onClose={() => setEditingItemId(null)}
        onSave={(editedFile, state) => {
          if (!editingItem) return;
          const targetId = editingItem.id;
          const nextThumbnailBlob = state.thumbnailBlob;
          const nextPreview = nextThumbnailBlob
            ? URL.createObjectURL(nextThumbnailBlob)
            : undefined;
          setItems((prev) =>
            prev.map((it) => {
              if (it.id !== targetId) return it;
              if (it.previewUrl) URL.revokeObjectURL(it.previewUrl);
              return {
                ...it,
                originalFile: it.originalFile || it.file,
                file: editedFile,
                thumbnailBlob: nextThumbnailBlob,
                previewUrl: nextPreview,
                dhash: state.dhash || it.dhash,
                cropRotation: state.rotation,
                cropRect: state.crop,
              };
            })
          );
          setEditingItemId(null);
          if (!nextThumbnailBlob) {
            createThumbnailFromFile(editedFile)
              .then((thumbBlob) => {
                if (!thumbBlob) return;
                const url = URL.createObjectURL(thumbBlob);
                let applied = false;
                setItems((prev) => {
                  const next = prev.map((it) => {
                    if (it.id === targetId && !it.previewUrl) {
                      applied = true;
                      return { ...it, thumbnailBlob: thumbBlob, previewUrl: url };
                    }
                    return it;
                  });
                  if (!applied) URL.revokeObjectURL(url);
                  return applied ? next : prev;
                });
              })
              .catch(() => {});
          }
        }}
      />

      <InAppCameraModal
        isOpen={safeCameraOpen}
        remainingSlots={safeCameraStartSlots}
        onCapture={handleSafeCameraCapture}
        onDone={closeSafeCamera}
        onClose={closeSafeCamera}
      />
    </>
  );
}
