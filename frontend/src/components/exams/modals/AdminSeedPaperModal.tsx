"use client";

import React, { useState, useEffect, useMemo, useRef, useCallback } from "react";
import {
  Upload,
  FileText,
  Image as ImageIcon,
  ChevronLeft,
  ChevronRight,
  Trash2,
  GripVertical,
  Search,
  Crop,
  AlertTriangle,
  CheckCircle2,
  Loader2,
  Camera,
  ShieldCheck,
  UserCheck,
  Plus,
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

type StudentTab = "missing" | "submitted" | "all";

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
      else reject(new Error(`Upload failed (${xhr.status}). Please try again.`));
    };
    xhr.onerror = () => reject(new Error("Network error during upload. Please try again."));
    xhr.ontimeout = () => reject(new Error("Upload timed out. Please try again."));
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
  const [studentTab, setStudentTab] = useState<StudentTab>("missing");
  const [selectedStudentId, setSelectedStudentId] = useState<string>("");
  const [replaceConfirmed, setReplaceConfirmed] = useState(false);

  const [items, setItems] = useState<SeedFileItem[]>([]);
  const [editingItemId, setEditingItemId] = useState<string | null>(null);
  const [stageText, setStageText] = useState<string>("");
  const [progressPct, setProgressPct] = useState<number>(0);
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [uploadedCount, setUploadedCount] = useState(0);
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
    setStudentTab("missing");
    setSelectedStudentId("");
    setReplaceConfirmed(false);
    setStageText("");
    setProgressPct(0);
    setUploadedCount(0);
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

  // SortableJS drag-and-drop for visual page grid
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

  const tabCounts = useMemo(() => {
    let missing = 0;
    let submitted = 0;
    for (const c of candidates) {
      if (c.has_submission) submitted += 1;
      else missing += 1;
    }
    return { missing, submitted, all: candidates.length };
  }, [candidates]);

  const filteredCandidates = useMemo(() => {
    const q = studentQuery.trim().toLowerCase();
    return candidates.filter((c) => {
      if (studentTab === "missing" && c.has_submission) return false;
      if (studentTab === "submitted" && !c.has_submission) return false;
      if (!q) return true;
      return (
        c.full_name.toLowerCase().includes(q) ||
        c.roll_number.toLowerCase().includes(q) ||
        (c.batch_name || "").toLowerCase().includes(q)
      );
    });
  }, [candidates, studentQuery, studentTab]);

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
          id: `page_${Date.now()}_${Math.random().toString(36).slice(2, 8)}`,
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

  // Serialized FIFO queue for Safe Camera captures (prevents out-of-order pages & memory spikes)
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
            id: `cam_${Date.now()}_${Math.random().toString(36).slice(2, 8)}`,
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

  const handleSubmit = async (e: React.FormEvent) => {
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
      toast.error("Scan or add at least one page.");
      return;
    }
    if (totalEstimatedPages > MAX_SEED_PAGES) {
      toast.error(`Total pages (${totalEstimatedPages}) exceeds the ${MAX_SEED_PAGES}-page limit.`);
      return;
    }

    setIsSubmitting(true);
    try {
      clearRegisteredPdfCaches();

      setStageText("Preparing pages...");
      setProgressPct(10);
      const assembled = await assembleMixedItemsToPdf(
        items.map((it) => it.file),
        {
          outputFilename: `${selectedCandidate.roll_number}_answer_sheet.pdf`,
          maxPageDimension: 1800,
          jpegQuality: 0.8,
          alreadyOptimized: true,
          precomputedHashes: items.map((it) => it.dhash),
          onProgress: (p: AssemblyProgress) => {
            setStageText("Preparing pages...");
            setProgressPct(Math.round(p.percent * 0.45));
          },
        }
      );

      setStageText("Securing upload...");
      setProgressPct(50);
      const sha256 = await computeSha256Hex(assembled.file);

      const authRes = await api.requestAdminSeedUpload(examId, {
        student_id: selectedCandidate.student_id,
        roll_number: selectedCandidate.roll_number,
        batch_id: selectedCandidate.batch_id,
        replace_existing: selectedCandidate.has_submission && replaceConfirmed,
      });

      setStageText("Uploading answer sheet...");
      await putFileWithProgress(
        authRes.upload_url,
        authRes.method || "PUT",
        assembled.file,
        authRes.headers || { "Content-Type": "application/pdf" },
        (pct) => setProgressPct(55 + Math.round(pct * 0.35))
      );

      setStageText("Saving submission...");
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
      const uploadedStudentId = selectedCandidate.student_id;
      const pageWord = assembled.pageCount === 1 ? "page" : "pages";
      toast.success(
        `Uploaded ${assembled.pageCount} ${pageWord} for ${selectedCandidate.full_name} (${selectedCandidate.roll_number}).`,
        { title: "Answer Sheet Uploaded" }
      );
      onSuccess();

      // Keep modal open for fast sequential stack scanning
      setCandidates((prev) =>
        prev.map((c) =>
          c.student_id === uploadedStudentId ? { ...c, has_submission: true } : c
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
      setStudentTab("missing");
      setReplaceConfirmed(false);
      setStageText("");
      setProgressPct(0);
      setUploadedCount((c) => c + 1);
      if (fileInputRef.current) fileInputRef.current.value = "";
      if (nativeCameraInputRef.current) nativeCameraInputRef.current.value = "";
    } catch (err: any) {
      toast.error(err.message || "Could not upload answer sheet.", {
        title: "Upload Failed",
      });
    } finally {
      setIsSubmitting(false);
    }
  };

  const isReplacing = Boolean(selectedCandidate?.has_submission);
  const canScanMore =
    !isSubmitting &&
    !safeCameraOpen &&
    !processingCamera &&
    !editingItemId &&
    totalEstimatedPages < MAX_SEED_PAGES;

  return (
    <>
      <ModalCard
        isOpen={isOpen}
        onClose={onClose}
        title="Upload Answer Sheet"
        disableClose={isSubmitting || safeCameraOpen || processingCamera}
        preventBackdropClose={isSubmitting || safeCameraOpen || processingCamera}
        maxWidth="max-w-2xl"
      >
        <form onSubmit={handleSubmit} className="space-y-5">
          <p className="text-xs text-ink-muted -mt-1">
            Scan or attach answer sheet pages for{" "}
            <span className="font-medium text-ink">{examTitle}</span>.
          </p>

          {/* Step 1: Smart Collapsible Student Picker */}
          <div className="space-y-2.5">
            <div className="flex items-center justify-between gap-2">
              <label className="text-xs font-semibold text-ink">
                1. Student
              </label>
              {!selectedCandidate && (
                <div className="inline-flex rounded-md border border-hairline bg-canvas-soft p-0.5 text-[11px]">
                  {(
                    [
                      { key: "missing", label: `Missing (${tabCounts.missing})` },
                      { key: "submitted", label: `Submitted (${tabCounts.submitted})` },
                      { key: "all", label: `All (${tabCounts.all})` },
                    ] as { key: StudentTab; label: string }[]
                  ).map((t) => (
                    <button
                      key={t.key}
                      type="button"
                      onClick={() => setStudentTab(t.key)}
                      className={`px-2 py-0.5 rounded font-medium transition-colors cursor-pointer ${
                        studentTab === t.key
                          ? "bg-surface text-ink shadow-2xs"
                          : "text-ink-muted hover:text-ink"
                      }`}
                    >
                      {t.label}
                    </button>
                  ))}
                </div>
              )}
            </div>

            {selectedCandidate ? (
              <div className="space-y-2">
                <div className="flex items-center justify-between gap-3 rounded-lg border border-primary/25 bg-primary/[0.04] px-3 py-2.5">
                  <div className="flex items-center gap-2.5 min-w-0">
                    <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full bg-primary/10 text-primary">
                      <UserCheck className="h-4 w-4" />
                    </div>
                    <div className="min-w-0">
                      <div className="flex items-center gap-2 flex-wrap">
                        <span className="text-xs font-semibold text-ink truncate">
                          {selectedCandidate.full_name}
                        </span>
                        <span
                          className={`shrink-0 px-2 py-0.5 rounded-full text-[10px] font-medium border ${
                            selectedCandidate.has_submission
                              ? "bg-amber-50 text-amber-700 border-amber-200 dark:bg-amber-950/40 dark:text-amber-300 dark:border-amber-800/60"
                              : "bg-surface text-ink-secondary border-hairline"
                          }`}
                        >
                          {selectedCandidate.has_submission ? "Submitted" : "Missing"}
                        </span>
                      </div>
                      <p className="text-[11px] text-ink-muted font-mono truncate">
                        {selectedCandidate.roll_number}
                        {selectedCandidate.batch_name ? ` · ${selectedCandidate.batch_name}` : ""}
                      </p>
                    </div>
                  </div>
                  <button
                    type="button"
                    onClick={() => {
                      setSelectedStudentId("");
                      setReplaceConfirmed(false);
                    }}
                    disabled={isSubmitting}
                    className="notion-btn-utility min-h-0 h-7 px-2.5 text-xs shrink-0 disabled:opacity-45"
                  >
                    Change
                  </button>
                </div>

                {selectedCandidate.has_submission && (
                  <label className="flex items-start gap-2 rounded-lg border border-amber-300/80 dark:border-amber-800/70 bg-amber-50/60 dark:bg-amber-950/30 p-2.5 text-xs text-amber-900 dark:text-amber-200 cursor-pointer">
                    <input
                      type="checkbox"
                      checked={replaceConfirmed}
                      onChange={(e) => setReplaceConfirmed(e.target.checked)}
                      className="mt-0.5 h-3.5 w-3.5 accent-primary"
                    />
                    <span>
                      <AlertTriangle className="h-3.5 w-3.5 inline mr-1 -mt-0.5" />
                      <strong>{selectedCandidate.full_name}</strong> already has a submission. Confirm to replace it.
                    </span>
                  </label>
                )}
              </div>
            ) : (
              <>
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

                <div className="max-h-44 overflow-y-auto rounded-lg border border-hairline divide-y divide-hairline bg-canvas-soft/40">
                  {loadingCandidates ? (
                    <div className="p-5 text-center text-xs text-ink-muted flex items-center justify-center gap-2">
                      <Loader2 className="h-3.5 w-3.5 animate-spin" />
                      <span>Loading students...</span>
                    </div>
                  ) : filteredCandidates.length === 0 ? (
                    <div className="p-5 text-center text-xs text-ink-muted">
                      {studentTab === "missing" && tabCounts.missing === 0
                        ? "All students have submitted! Switch to Submitted or All to replace a sheet."
                        : "No matching students found."}
                    </div>
                  ) : (
                    filteredCandidates.map((c) => (
                      <button
                        key={c.student_id}
                        type="button"
                        onClick={() => {
                          setSelectedStudentId(c.student_id);
                          setReplaceConfirmed(false);
                        }}
                        className="w-full px-3 py-2.5 text-left flex items-center justify-between gap-2 text-xs transition-colors cursor-pointer hover:bg-surface"
                      >
                        <div className="min-w-0">
                          <span className="font-mono font-semibold text-ink">{c.roll_number}</span>
                          <span className="mx-1.5 text-ink-muted">·</span>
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
                          {c.has_submission ? "Submitted" : "Missing"}
                        </span>
                      </button>
                    ))
                  )}
                </div>
              </>
            )}
          </div>

          {/* Step 2: Capture & Visual Page Grid */}
          <div
            onDragEnter={handleDropzoneDragEnter}
            onDragOver={handleDropzoneDragOver}
            onDragLeave={handleDropzoneDragLeave}
            onDrop={handleDropzoneDrop}
            className={`space-y-2.5 rounded-lg transition-all ${
              isDragOver ? "ring-2 ring-primary/30 bg-primary/5 p-2 -m-2" : ""
            }`}
          >
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-2">
                <label className="text-xs font-semibold text-ink">2. Answer Sheet Pages</label>
                {items.length > 0 && (
                  <span
                    className={`rounded-full px-2 py-0.5 text-[10px] font-mono font-medium border ${
                      totalEstimatedPages > MAX_SEED_PAGES
                        ? "bg-rose-50 text-rose-700 border-rose-200 dark:bg-rose-950/40 dark:text-rose-300 dark:border-rose-800/60"
                        : "bg-canvas-soft text-ink-muted border-hairline"
                    }`}
                  >
                    {totalEstimatedPages} / {MAX_SEED_PAGES} pages
                  </span>
                )}
              </div>

              {items.length > 0 && (
                <div className="flex flex-wrap items-center gap-1.5">
                  {canUseSafeCamera && (
                    <button
                      type="button"
                      onClick={openSafeCamera}
                      disabled={!canScanMore}
                      className="notion-btn-primary min-h-0 h-7 px-2.5 text-xs disabled:opacity-45"
                    >
                      <ShieldCheck className="h-3.5 w-3.5 shrink-0" />
                      <span>Scan More</span>
                    </button>
                  )}
                  {isTouchDevice && (
                    <button
                      type="button"
                      onClick={() => nativeCameraInputRef.current?.click()}
                      disabled={!canScanMore}
                      className="notion-btn-utility min-h-0 h-7 px-2.5 text-xs disabled:opacity-45"
                    >
                      <Camera className="h-3.5 w-3.5 shrink-0" />
                      <span>Normal Camera</span>
                    </button>
                  )}
                  <button
                    type="button"
                    onClick={() => fileInputRef.current?.click()}
                    disabled={isSubmitting || safeCameraOpen || processingCamera}
                    className="notion-btn-utility min-h-0 h-7 px-2.5 text-xs disabled:opacity-45"
                  >
                    <Plus className="h-3.5 w-3.5 shrink-0" />
                    <span>Add Files</span>
                  </button>
                </div>
              )}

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
              <div className="flex items-center gap-2 rounded-lg border border-hairline bg-canvas-soft px-3 py-2 text-xs text-ink-secondary">
                <Loader2 className="h-3.5 w-3.5 animate-spin text-primary shrink-0" />
                <span>Processing captured pages...</span>
              </div>
            )}

            {items.length === 0 ? (
              <div className="space-y-2.5">
                {canUseSafeCamera ? (
                  <>
                    <button
                      type="button"
                      onClick={openSafeCamera}
                      disabled={!canScanMore}
                      className="w-full rounded-xl border border-primary/30 bg-primary/[0.06] hover:bg-primary/[0.1] p-4 sm:p-5 text-left transition-colors cursor-pointer disabled:opacity-45 disabled:cursor-not-allowed"
                    >
                      <div className="flex items-center gap-3.5">
                        <div className="flex h-11 w-11 shrink-0 items-center justify-center rounded-xl bg-primary text-white shadow-xs">
                          <ShieldCheck className="h-5 w-5" />
                        </div>
                        <div className="min-w-0 flex-1">
                          <div className="flex items-center gap-2 flex-wrap">
                            <span className="text-sm font-semibold text-ink">
                              Scan with Safe Camera
                            </span>
                            <span className="rounded-full bg-primary/15 px-2 py-0.5 text-[10px] font-semibold text-primary">
                              Recommended
                            </span>
                          </div>
                          <p className="text-xs text-ink-muted mt-0.5">
                            Multi-page scan with live review, crop &amp; rotate.
                          </p>
                        </div>
                      </div>
                    </button>

                    <div
                      className={`grid gap-2 ${
                        isTouchDevice ? "grid-cols-2" : "grid-cols-1"
                      }`}
                    >
                      {isTouchDevice && (
                        <button
                          type="button"
                          onClick={() => nativeCameraInputRef.current?.click()}
                          disabled={!canScanMore}
                          className="flex items-center justify-center gap-2 rounded-lg border border-hairline bg-surface hover:bg-canvas-soft py-2.5 px-3 text-xs font-medium text-ink transition-colors cursor-pointer disabled:opacity-45"
                        >
                          <Camera className="h-3.5 w-3.5 text-ink-muted shrink-0" />
                          <span>Normal Camera</span>
                        </button>
                      )}
                      <button
                        type="button"
                        onClick={() => fileInputRef.current?.click()}
                        disabled={isSubmitting || safeCameraOpen || processingCamera}
                        className={`flex items-center justify-center gap-2 rounded-lg border border-dashed py-2.5 px-3 text-xs font-medium text-ink transition-colors cursor-pointer disabled:opacity-45 ${
                          isDragOver
                            ? "border-primary bg-primary/10"
                            : "border-hairline bg-surface hover:bg-canvas-soft"
                        }`}
                      >
                        <Upload className="h-3.5 w-3.5 text-ink-muted shrink-0" />
                        <span>
                          {isDragOver
                            ? "Drop files here"
                            : isTouchDevice
                            ? "Upload Files / PDF"
                            : "Upload Files / PDF (or drag, drop & paste)"}
                        </span>
                      </button>
                    </div>
                  </>
                ) : (
                  <button
                    type="button"
                    onClick={() => fileInputRef.current?.click()}
                    disabled={isSubmitting || safeCameraOpen || processingCamera}
                    className={`w-full rounded-xl border border-dashed p-7 text-center transition-colors cursor-pointer disabled:opacity-45 disabled:cursor-not-allowed ${
                      isDragOver
                        ? "border-primary bg-primary/10"
                        : "border-hairline bg-canvas-soft/40 hover:bg-canvas-soft/80"
                    }`}
                  >
                    <Upload
                      className={`h-6 w-6 mx-auto mb-2 ${
                        isDragOver ? "text-primary" : "text-ink-muted"
                      }`}
                    />
                    <p className="text-sm font-semibold text-ink">
                      {isDragOver
                        ? "Drop images or PDFs here"
                        : "Upload Files / PDF"}
                    </p>
                    <p className="text-xs text-ink-muted mt-1">
                      Click to browse, drag &amp; drop, or paste (Ctrl+V) screenshots and PDFs.
                    </p>
                  </button>
                )}
              </div>
            ) : (
              <div
                ref={sortableRef}
                className={`grid grid-cols-2 sm:grid-cols-3 gap-2.5 max-h-80 overflow-y-auto p-1 -m-1 ${
                  isDragOver ? "ring-2 ring-primary/40 rounded-lg" : ""
                }`}
              >
                {items.map((item, idx) => (
                  <div
                    key={item.id}
                    data-id={item.id}
                    className={`sortable-page-card group relative flex flex-col overflow-hidden rounded-lg border border-hairline bg-surface shadow-2xs select-none cursor-grab active:cursor-grabbing transition-all ${
                      isSubmitting ? "opacity-60 pointer-events-none" : "hover:border-primary/40"
                    }`}
                  >
                    <div className="relative aspect-[3/4] w-full bg-canvas-soft overflow-hidden">
                      {item.kind === "image" && item.previewUrl ? (
                        <img
                          src={item.previewUrl}
                          alt={`Page ${idx + 1}`}
                          className="h-full w-full object-cover pointer-events-none"
                        />
                      ) : (
                        <div className="flex h-full w-full flex-col items-center justify-center gap-1.5 px-2 text-center pointer-events-none">
                          {item.kind === "pdf" ? (
                            <FileText className="h-8 w-8 text-primary" />
                          ) : (
                            <ImageIcon className="h-8 w-8 text-ink-muted" />
                          )}
                          <span className="text-[11px] font-medium text-ink line-clamp-2">
                            {item.file.name}
                          </span>
                          <span className="rounded-full bg-surface border border-hairline px-2 py-0.5 text-[10px] font-mono text-ink-muted">
                            {item.pageCount || 1} {(item.pageCount || 1) === 1 ? "pg" : "pgs"}
                          </span>
                        </div>
                      )}

                      <span className="absolute left-1.5 top-1.5 inline-flex items-center gap-1 rounded-md bg-black/70 px-1.5 py-0.5 text-[10px] font-semibold text-white backdrop-blur-xs pointer-events-none">
                        <GripVertical className="h-2.5 w-2.5 opacity-80 sm:hidden" />
                        Page {idx + 1}
                      </span>
                    </div>

                    <div className="flex items-center justify-between gap-1 border-t border-hairline bg-surface px-1.5 py-1">
                      <div className="flex items-center gap-0.5">
                        {item.kind === "image" && (
                          <button
                            type="button"
                            onClick={() => setEditingItemId(item.id)}
                            disabled={isSubmitting}
                            className="inline-flex h-7 items-center gap-1 rounded px-1.5 text-[11px] font-medium text-ink-secondary hover:bg-canvas-soft hover:text-ink transition-colors cursor-pointer"
                            title="Crop & Rotate"
                          >
                            <Crop className="h-3 w-3" />
                            <span>Crop</span>
                          </button>
                        )}
                        <button
                          type="button"
                          onClick={() => moveItem(idx, -1)}
                          disabled={isSubmitting || idx === 0}
                          className="hidden sm:inline-flex h-7 w-6 items-center justify-center rounded text-ink-muted hover:bg-canvas-soft hover:text-ink disabled:opacity-30 cursor-pointer"
                          title="Move earlier"
                        >
                          <ChevronLeft className="h-3.5 w-3.5" />
                        </button>
                        <button
                          type="button"
                          onClick={() => moveItem(idx, 1)}
                          disabled={isSubmitting || idx === items.length - 1}
                          className="hidden sm:inline-flex h-7 w-6 items-center justify-center rounded text-ink-muted hover:bg-canvas-soft hover:text-ink disabled:opacity-30 cursor-pointer"
                          title="Move later"
                        >
                          <ChevronRight className="h-3.5 w-3.5" />
                        </button>
                      </div>
                      <button
                        type="button"
                        onClick={() => removeItem(item.id)}
                        disabled={isSubmitting}
                        className="inline-flex h-7 w-7 items-center justify-center rounded text-rose-600 hover:bg-rose-50 dark:hover:bg-rose-950/40 transition-colors cursor-pointer"
                        title="Remove page"
                      >
                        <Trash2 className="h-3.5 w-3.5" />
                      </button>
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>

          {isSubmitting && (
            <div className="space-y-1.5 rounded-lg border border-hairline bg-canvas-soft p-3">
              <div className="flex items-center justify-between text-xs">
                <span className="font-medium text-ink">{stageText}</span>
                <span className="font-mono text-ink-muted tabular-nums">{progressPct}%</span>
              </div>
              <div className="h-1.5 w-full rounded-full bg-surface overflow-hidden">
                <div
                  className="h-full bg-primary transition-all duration-200"
                  style={{ width: `${progressPct}%` }}
                />
              </div>
            </div>
          )}

          <div className="flex items-center justify-between gap-2 pt-3 border-t border-hairline">
            <div className="text-xs">
              {uploadedCount > 0 ? (
                <span className="inline-flex items-center gap-1 rounded-full bg-emerald-50 dark:bg-emerald-950/40 border border-emerald-200 dark:border-emerald-800/60 px-2.5 py-0.5 text-[11px] font-medium text-emerald-700 dark:text-emerald-300">
                  <CheckCircle2 className="h-3 w-3" />
                  {uploadedCount} uploaded this session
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
                {uploadedCount > 0 ? "Done" : "Cancel"}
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
                {isSubmitting ? (
                  <Loader2 className="h-3.5 w-3.5 animate-spin shrink-0" />
                ) : (
                  <CheckCircle2 className="h-3.5 w-3.5 shrink-0" />
                )}
                <span>
                  {isSubmitting
                    ? "Uploading..."
                    : isReplacing
                    ? "Replace Answer Sheet"
                    : "Upload Answer Sheet"}
                </span>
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
