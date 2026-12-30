"use client";

import React, { useState, useRef, useEffect, useCallback } from "react";
import Link from "next/link";
import {
  Clock,
  Camera,
  CheckCircle2,
  FileCheck2,
  Trash2,
  ImageIcon,
  ArrowUp,
  ArrowDown,
  Plus,
  Cpu,
  Eye,
  RotateCcw,
  Lock,
  AlertCircle,
  Info,
  GripVertical,
  Calendar,
  Crop,
} from "lucide-react";
import { FeatureCard, BadgePill, ButtonPrimary, ModalCard, useConfirm } from "@/components/ui";
import { AnimatedCountdown } from "@/components/ui/AnimatedNumber";
import { SafeCropDrawerModal, type CropRect } from "@/components/student/SafeCropDrawerModal";
import { InAppCameraModal, type SafeCameraCaptureMeta } from "@/components/student/InAppCameraModal";
import { API_BASE, api, getAuthToken } from "@/lib/api";
import { formatExamDate, resolveExamDate } from "@/lib/dateFormat";
import { useQueryClient } from "@tanstack/react-query";
import { queryKeys } from "@/lib/queryKeys";
import { useToast } from "@/lib/ToastContext";
import { useWindowCountdown } from "@/hooks/useWindowCountdown";
import {
  downscaleImageFile,
  createThumbnailFromFile,
  type AssemblyProgress,
} from "@/lib/pdfAssembler";
import { clearRegisteredPdfCaches } from "@/lib/pdfCacheRegistry";
import {
  makeDraftKey,
  saveDraftPages,
  loadDraftPages,
  clearDraftPages,
} from "@/lib/scanDraftStore";

const MAX_SCAN_PAGES = 25;

interface ScannedPage {
  id: string;
  file: File;
  originalFile?: File;
  cropRotation?: number;
  cropRect?: CropRect;
  name: string;
  size: number;
  /** Small JPEG blob rendered from the capture/crop canvas for the page list. */
  thumbnailBlob?: Blob;
  /** Object URL for thumbnailBlob (never a full-resolution page URL). */
  thumbnailUrl?: string;
  dhash: string;
}

async function retryWithBackoff<T>(
  fn: () => Promise<T>,
  attempts = 3,
  options?: { retryOn409?: boolean }
): Promise<T> {
  let lastError: unknown;
  for (let i = 0; i < attempts; i++) {
    try {
      return await fn();
    } catch (err: any) {
      lastError = err;
      const isRetryable409 = Boolean(options?.retryOn409 && err?.status === 409);
      const isNonRetryable4xx =
        typeof err?.status === "number" &&
        err.status >= 400 &&
        err.status < 500 &&
        err.status !== 408 &&
        err.status !== 429 &&
        !isRetryable409;
      if ((err?.nonRetryable && !isRetryable409) || isNonRetryable4xx || i === attempts - 1) throw err;
      const delay = 400 * Math.pow(2, i) + Math.floor(Math.random() * 1200);
      await new Promise((r) => setTimeout(r, delay));
    }
  }
  throw lastError;
}

function uploadXhrWithProgress(
  url: string,
  method: string,
  body: Document | XMLHttpRequestBodyInit,
  headers: Record<string, string>,
  timeoutMs: number,
  onProgress?: (ratio: number) => void
): Promise<string> {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open(method, url, true);
    xhr.timeout = timeoutMs;
    Object.entries(headers).forEach(([k, v]) => {
      xhr.setRequestHeader(k, v);
    });
    if (xhr.upload && onProgress) {
      xhr.upload.onprogress = (ev) => {
        if (ev.lengthComputable && ev.total > 0) {
          onProgress(Math.min(1, ev.loaded / ev.total));
        }
      };
    }
    xhr.onload = () => {
      if (xhr.status >= 200 && xhr.status < 300) {
        resolve(xhr.responseText || "{}");
      } else {
        let msg = `Upload failed (${xhr.status})`;
        try {
          const parsed = JSON.parse(xhr.responseText);
          if (parsed?.detail) msg = String(parsed.detail);
        } catch {
          /* non-JSON error body */
        }
        const err: any = new Error(msg);
        err.status = xhr.status;
        if (xhr.status >= 400 && xhr.status < 500 && xhr.status !== 408 && xhr.status !== 429) {
          err.nonRetryable = true;
        }
        reject(err);
      }
    };
    xhr.onerror = () => {
      reject(new Error("Network error while uploading answer sheet."));
    };
    xhr.ontimeout = () => {
      reject(new Error("Upload timed out due to slow network connection."));
    };
    xhr.send(body);
  });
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

export interface ActiveExamSubmissionCardProps {
  activeExam: {
    id: string;
    title: string;
    subject?: string;
    exam_date?: string | null;
    created_at?: string | null;
  };
  windowStatus: {
    is_active?: boolean;
    is_in_grace?: boolean;
    seconds_remaining?: number;
    opened_at?: string;
    deadline_at?: string;
    grace_deadline_at?: string;
    closed_at?: string;
    window_number?: number;
    reopen_scope?: string | null;
    reopen_reason?: string | null;
    first_submitted_at?: string | null;
    replace_deadline_at?: string | null;
    replace_seconds_remaining?: number | null;
    replace_grace_minutes?: number | null;
    can_replace?: boolean;
  } | null;
  activeExamSubmission: any | null;
  user: any;
  onUploadSuccess: () => Promise<void>;
  onUploadStateChange?: (state: { uploading: boolean; hasStagedPages: boolean }) => void;
  onPostSubmitScroll?: () => void;
}

export function ActiveExamSubmissionCard({
  activeExam,
  windowStatus,
  activeExamSubmission,
  user,
  onUploadSuccess,
  onUploadStateChange,
  onPostSubmitScroll,
}: ActiveExamSubmissionCardProps) {
  const { toast } = useToast();
  const { confirm } = useConfirm();
  const queryClient = useQueryClient();
  const [isReplacingUpload, setIsReplacingUpload] = useState(false);
  const verifyStorageKey = `pg_verify_sheet_pending_${activeExam.id}`;
  const activeSubmissionId = activeExamSubmission?.id ?? null;
  const [needsSheetVerify, setNeedsSheetVerify] = useState(false);

  useEffect(() => {
    if (!activeSubmissionId) {
      setNeedsSheetVerify(false);
      return;
    }
    try {
      setNeedsSheetVerify(localStorage.getItem(verifyStorageKey) === "1");
    } catch {
      setNeedsSheetVerify(false);
    }
  }, [verifyStorageKey, activeSubmissionId]);
  const handleWindowExpire = useCallback(() => {
    queryClient.invalidateQueries({ queryKey: queryKeys.submissions.studentPortalState() });
  }, [queryClient]);
  const countdown = useWindowCountdown(windowStatus as any, handleWindowExpire);
  const isSyntheticAbsent = Boolean(
    activeExamSubmission &&
    (activeExamSubmission.submission_status === "ABSENT" ||
      activeExamSubmission.status === "ABSENT" ||
      activeExamSubmission.is_absent ||
      (typeof activeExamSubmission.id === "string" &&
        activeExamSubmission.id.startsWith("absent_")))
  );
  const realSubmission = isSyntheticAbsent ? null : activeExamSubmission;

  const isUnsubmittedOnlyReopen = Boolean(
    windowStatus?.reopen_scope === "UNSUBMITTED_ONLY" &&
    ((windowStatus?.window_number ?? 1) > 1 || Boolean(windowStatus?.reopen_reason))
  );
  const submittedBeforeCurrentWindow = (() => {
    if (!realSubmission) return false;
    if (!windowStatus?.opened_at) return true;
    const subIso = realSubmission.submitted_at || realSubmission.created_at;
    if (!subIso) return true;
    const subMs = new Date(subIso).getTime();
    const winMs = new Date(windowStatus.opened_at).getTime();
    if (Number.isNaN(subMs) || Number.isNaN(winMs)) return true;
    return subMs < winMs;
  })();
  const isLockedForSubmittedStudent = Boolean(
    realSubmission && isUnsubmittedOnlyReopen && submittedBeforeCurrentWindow
  );
  const showActiveWindowToStudent = Boolean(windowStatus?.is_active && !isLockedForSubmittedStudent);
  const replaceGraceMinutes = windowStatus?.replace_grace_minutes ?? 7;

  // Per-student 7-minute replacement countdown anchored to server `replace_deadline_at`
  // (absolute UTC timestamp so 304 ETag responses after expiry immediately lock the UI)
  const [replaceSecondsLeft, setReplaceSecondsLeft] = useState<number | null>(() => {
    if (windowStatus?.replace_deadline_at) {
      const parsedMs = Date.parse(windowStatus.replace_deadline_at);
      if (Number.isFinite(parsedMs)) {
        return Math.max(0, Math.ceil((parsedMs - Date.now()) / 1000));
      }
    }
    if (typeof windowStatus?.replace_seconds_remaining === "number") {
      return Math.max(0, windowStatus.replace_seconds_remaining);
    }
    return null;
  });

  useEffect(() => {
    let deadlineMs: number | null = null;
    if (windowStatus?.replace_deadline_at) {
      const parsedMs = Date.parse(windowStatus.replace_deadline_at);
      if (Number.isFinite(parsedMs)) {
        deadlineMs = parsedMs;
      }
    }
    if (deadlineMs === null && typeof windowStatus?.replace_seconds_remaining === "number") {
      deadlineMs = Date.now() + Math.max(0, windowStatus.replace_seconds_remaining) * 1000;
    }
    if (deadlineMs === null) {
      if (!realSubmission) setReplaceSecondsLeft(null);
      return;
    }
    const targetDeadlineMs = deadlineMs;
    const tick = () => {
      const rem = Math.max(0, Math.ceil((targetDeadlineMs - Date.now()) / 1000));
      setReplaceSecondsLeft(rem);
    };
    tick();
    const id = window.setInterval(tick, 1000);
    return () => window.clearInterval(id);
  }, [
    windowStatus?.replace_seconds_remaining,
    windowStatus?.replace_deadline_at,
    realSubmission,
  ]);

  const canStudentReplace = Boolean(
    showActiveWindowToStudent &&
    (!realSubmission || replaceSecondsLeft === null || replaceSecondsLeft > 0)
  );

  const formatReplaceTimer = (totalSec: number) => {
    const mins = Math.floor(totalSec / 60);
    const secs = totalSec % 60;
    return `${mins}:${String(secs).padStart(2, "0")}`;
  };

  // Multi-page Scanning & Upload state
  const [scannedPages, setScannedPages] = useState<ScannedPage[]>([]);
  const [processingCamera, setProcessingCamera] = useState(false);
  const [uploading, setUploading] = useState(false);

  // Auto-exit replace mode when the 7-minute grace timer expires while idle
  useEffect(() => {
    if (isReplacingUpload && !uploading && realSubmission && !canStudentReplace) {
      setIsReplacingUpload(false);
      setScannedPages((prev) => {
        prev.forEach((p) => {
          if (p.thumbnailUrl) URL.revokeObjectURL(p.thumbnailUrl);
        });
        return [];
      });
      toast.info(`Your ${replaceGraceMinutes}-minute replacement window has ended.`, {
        title: "Submission Locked",
      });
    }
  }, [isReplacingUpload, uploading, realSubmission, canStudentReplace, replaceGraceMinutes, toast]);
  const [assemblyProgress, setAssemblyProgress] = useState<AssemblyProgress | null>(null);
  const [uploadError, setUploadError] = useState<string | null>(null);
  const [editingPageId, setEditingPageId] = useState<string | null>(null);
  const [isAndroidDevice, setIsAndroidDevice] = useState(false);
  const [safeCameraOpen, setSafeCameraOpen] = useState(false);
  const [safeCameraStartSlots, setSafeCameraStartSlots] = useState(MAX_SCAN_PAGES);
  const [showLowMemoryBanner, setShowLowMemoryBanner] = useState(false);
  const [windowClosedWarningOpen, setWindowClosedWarningOpen] = useState(false);
  const prevWindowActiveRef = useRef<{ examId: string; isActive: boolean }>({
    examId: activeExam?.id || "",
    isActive: Boolean(windowStatus?.is_active),
  });

  const cameraInputRef = useRef<HTMLInputElement | null>(null);
  const captureSourceRef = useRef<"NATIVE_CAMERA" | "IN_APP_CAMERA">("NATIVE_CAMERA");
  const safeQueueRef = useRef<Array<{ file: File; meta?: SafeCameraCaptureMeta }>>([]);
  const safeQueueRunningRef = useRef(false);
  const draftHydratedKeyRef = useRef<string | null>(null);
  const draftKey = makeDraftKey(
    user?.student_id || user?.student?.student_id || user?.id,
    activeExam?.id || ""
  );
  const sortableContainerRef = useRef<HTMLDivElement | null>(null);
  const sortableInstanceRef = useRef<any>(null);
  const isSubmittingRef = useRef<boolean>(false);
  const scannedPagesRef = useRef(scannedPages);
  const isMountedRef = useRef(true);
  const [postCloseTick, setPostCloseTick] = useState<number>(() => Date.now());

  useEffect(() => {
    scannedPagesRef.current = scannedPages;
  }, [scannedPages]);

  // If the submission window closes while an unsubmitted student is actively inside the
  // camera/crop drawer or has staged pages, close the drawers immediately and show a
  // targeted warning modal. Idle students who never started uploading see nothing.
  useEffect(() => {
    const examId = activeExam?.id || "";
    const nowActive = Boolean(windowStatus?.is_active);
    const prev = prevWindowActiveRef.current;

    if (prev.examId !== examId) {
      prevWindowActiveRef.current = { examId, isActive: nowActive };
      return;
    }

    if (prev.isActive && !nowActive) {
      const wasActivelyUploading =
        safeCameraOpen || Boolean(editingPageId) || scannedPagesRef.current.length > 0;
      if (wasActivelyUploading) {
        setSafeCameraOpen(false);
        setEditingPageId(null);
      }
      if (!realSubmission && wasActivelyUploading) {
        setWindowClosedWarningOpen(true);
      } else if (realSubmission && isReplacingUpload) {
        setIsReplacingUpload(false);
        toast.warning(
          "The submission window has closed. Your previously submitted answer sheet remains safely recorded.",
          { title: "Window Closed" }
        );
      }
      clearDraftPages(draftKey).catch(() => {});
    } else if (!nowActive && draftKey) {
      clearDraftPages(draftKey).catch(() => {});
    }

    prevWindowActiveRef.current = { examId, isActive: nowActive };
  }, [activeExam?.id, windowStatus?.is_active, realSubmission, safeCameraOpen, editingPageId, isReplacingUpload, toast, draftKey]);

  useEffect(() => {
    onUploadStateChange?.({
      uploading,
      hasStagedPages: scannedPages.length > 0,
    });
  }, [uploading, scannedPages.length, onUploadStateChange]);

  useEffect(() => {
    isMountedRef.current = true;
    const isAndroid =
      typeof navigator !== "undefined" && /android/i.test(navigator.userAgent || "");
    setIsAndroidDevice(isAndroid);

    // Detect Android LMK browser restart while external camera app was open
    if (isAndroid && activeExam?.id && typeof window !== "undefined") {
      try {
        const raw = window.localStorage.getItem("pg_native_cam_pending");
        if (raw) {
          const parsed = JSON.parse(raw) as { examId?: string; ts?: number };
          const isRecent = typeof parsed.ts === "number" && Date.now() - parsed.ts < 5 * 60 * 1000;
          if (isRecent && (!parsed.examId || parsed.examId === activeExam.id)) {
            setShowLowMemoryBanner(true);
          }
          window.localStorage.removeItem("pg_native_cam_pending");
        }
      } catch {
        // Ignore storage errors
      }
    }

    return () => {
      isMountedRef.current = false;
      scannedPagesRef.current.forEach((item) => {
        if (item.thumbnailUrl) {
          URL.revokeObjectURL(item.thumbnailUrl);
        }
      });
    };
  }, [activeExam?.id]);

  // Clear pending native camera flag if user backs out (cancels) without taking a photo
  useEffect(() => {
    const input = cameraInputRef.current;
    if (!input) return;
    const handleCancel = () => {
      try {
        window.localStorage.removeItem("pg_native_cam_pending");
      } catch {
        // Ignore
      }
    };
    input.addEventListener("cancel", handleCancel);
    return () => input.removeEventListener("cancel", handleCancel);
  }, [showActiveWindowToStudent, isReplacingUpload]);

  const openNativeCamera = () => {
    if (isAndroidDevice && activeExam?.id && typeof window !== "undefined") {
      try {
        window.localStorage.setItem(
          "pg_native_cam_pending",
          JSON.stringify({ examId: activeExam.id, ts: Date.now() })
        );
      } catch {
        // Ignore storage errors
      }
    }
    cameraInputRef.current?.click();
  };

  const drainSafeCameraQueue = useCallback(async () => {
    if (safeQueueRunningRef.current) return;
    safeQueueRunningRef.current = true;
    setProcessingCamera(true);
    try {
      while (safeQueueRef.current.length > 0 && isMountedRef.current) {
        const queued = safeQueueRef.current.shift()!;
        const rawFile = queued.file;
        const meta = queued.meta;
        if (scannedPagesRef.current.length >= MAX_SCAN_PAGES) {
          toast.warning(`Maximum ${MAX_SCAN_PAGES} pages allowed per answer sheet.`);
          safeQueueRef.current = [];
          break;
        }
        try {
          const downscaled = await downscaleImageFile(rawFile, {
            maxDimension: 1920,
            quality: 0.8,
          });
          let thumbnailBlob = downscaled.thumbnailBlob;
          if (!thumbnailBlob) {
            thumbnailBlob = await createThumbnailFromFile(downscaled.file).catch(() => null);
          }
          const newPage: ScannedPage = {
            id: `page_${Date.now()}_${Math.random().toString(36).substring(2, 7)}`,
            file: downscaled.file,
            originalFile: meta?.originalFile || downscaled.file,
            cropRect: meta?.cropRect,
            cropRotation: meta?.cropRotation,
            name: downscaled.file.name,
            size: downscaled.file.size,
            thumbnailBlob: thumbnailBlob || undefined,
            thumbnailUrl: thumbnailBlob ? URL.createObjectURL(thumbnailBlob) : undefined,
            dhash: downscaled.dhash,
          };
          if (!isMountedRef.current) {
            if (newPage.thumbnailUrl) URL.revokeObjectURL(newPage.thumbnailUrl);
            break;
          }
          draftHydratedKeyRef.current = draftKey;
          setScannedPages((prev) => {
            if (prev.length >= MAX_SCAN_PAGES) {
              if (newPage.thumbnailUrl) URL.revokeObjectURL(newPage.thumbnailUrl);
              return prev;
            }
            return [...prev, newPage];
          });
        } catch (err: any) {
          toast.error(err?.message || `Failed to process captured page ${rawFile.name}.`);
        }
      }
    } finally {
      safeQueueRunningRef.current = false;
      if (isMountedRef.current) {
        setProcessingCamera(false);
      }
    }
  }, [draftKey, toast]);

  const openSafeCamera = () => {
    setSafeCameraStartSlots(Math.max(0, MAX_SCAN_PAGES - scannedPagesRef.current.length));
    setSafeCameraOpen(true);
  };

  const closeSafeCamera = useCallback(() => setSafeCameraOpen(false), []);

  const handleSafeCameraCapture = useCallback(
    (file: File, meta?: SafeCameraCaptureMeta) => {
      captureSourceRef.current = "IN_APP_CAMERA";
      setShowLowMemoryBanner(false);
      setUploadError(null);
      safeQueueRef.current.push({ file, meta });
      void drainSafeCameraQueue();
    },
    [drainSafeCameraQueue]
  );

  /**
   * Attaches an asynchronously rebuilt thumbnail to a page that still exists
   * without a thumbnail. Revokes the object URL if the page was removed or
   * already got a newer thumbnail in the meantime.
   */
  const applyRebuiltThumbnail = useCallback((pageId: string, thumbBlob: Blob) => {
    if (!isMountedRef.current) return;
    const url = URL.createObjectURL(thumbBlob);
    setScannedPages((prev) => {
      let applied = false;
      const next = prev.map((p) => {
        if (p.id === pageId && !p.thumbnailUrl) {
          applied = true;
          return { ...p, thumbnailBlob: thumbBlob, thumbnailUrl: url };
        }
        return p;
      });
      if (!applied) {
        URL.revokeObjectURL(url);
        return prev;
      }
      return next;
    });
  }, []);

  // Restore persisted IndexedDB camera scan draft if the OS evicted the tab between snaps
  // (including mid-way during "Replace Answer Sheet")
  useEffect(() => {
    if (!activeExam?.id || !windowStatus?.is_active) return;
    if (draftHydratedKeyRef.current === draftKey) return;

    let cancelled = false;
    loadDraftPages(draftKey)
      .then((saved) => {
        if (cancelled) return;
        draftHydratedKeyRef.current = draftKey;
        if (!saved || saved.length === 0) return;

        const restored = saved.slice(0, MAX_SCAN_PAGES).map((item) => ({
          id: item.id,
          file: item.file,
          originalFile: item.originalFile,
          cropRotation: item.cropRotation,
          cropRect: item.cropRect,
          name: item.file.name,
          size: item.file.size,
          thumbnailBlob: item.thumbnailBlob,
          thumbnailUrl: item.thumbnailBlob
            ? URL.createObjectURL(item.thumbnailBlob)
            : undefined,
          dhash: item.dhash || "",
        }));
        if (restored.length === 0) return;
        if (activeExamSubmission) {
          setIsReplacingUpload(true);
        }
        setScannedPages((prev) => {
          if (prev.length > 0) {
            restored.forEach((r) => {
              if (r.thumbnailUrl) URL.revokeObjectURL(r.thumbnailUrl);
            });
            return prev;
          }
          toast.info(`Restored ${restored.length} captured page(s) from draft.`);
          return restored;
        });

        // Legacy drafts saved before thumbnailBlob existed: rebuild tiny previews
        // asynchronously without ever decoding them into the visible <img> tags.
        restored
          .filter((page) => !page.thumbnailUrl)
          .forEach((page) => {
            createThumbnailFromFile(page.file)
              .then((thumbBlob) => {
                if (!thumbBlob) return;
                applyRebuiltThumbnail(page.id, thumbBlob);
              })
              .catch(() => { });
          });
      })
      .catch(() => {
        draftHydratedKeyRef.current = draftKey;
      });

    return () => {
      cancelled = true;
    };
  }, [
    activeExam?.id,
    windowStatus?.is_active,
    activeExamSubmission,
    isReplacingUpload,
    draftKey,
    toast,
    applyRebuiltThumbnail,
  ]);

  // Keep IndexedDB draft in sync after hydration so adds, reorders, deletes, and resets survive tab reloads.
  // Blob/File objects are passed straight to IndexedDB (no Promise.all arrayBuffer copies).
  useEffect(() => {
    if (draftHydratedKeyRef.current !== draftKey) return;
    if (scannedPages.length === 0) {
      clearDraftPages(draftKey).catch(() => { });
      return;
    }
    const serialized = scannedPages.map((p) => ({
      id: p.id,
      name: p.name,
      size: p.size,
      dhash: p.dhash,
      file: p.file,
      originalFile: p.originalFile,
      thumbnailBlob: p.thumbnailBlob,
      cropRotation: p.cropRotation,
      cropRect: p.cropRect,
    }));
    saveDraftPages(draftKey, serialized).catch(() => { });
  }, [scannedPages, draftKey]);

  // Localized post-close notice countdown ticker (only ticks when window is closed)
  useEffect(() => {
    if (!windowStatus || windowStatus.is_active) return;
    setPostCloseTick(Date.now());
    const ticker = setInterval(() => setPostCloseTick(Date.now()), 15000);
    return () => clearInterval(ticker);
  }, [windowStatus]);

  // Setup mobile touch drag-and-drop via dynamic SortableJS import (only when reordering 2+ pages)
  useEffect(() => {
    if (!sortableContainerRef.current || scannedPages.length <= 1) return;

    let isCancelled = false;

    import("sortablejs").then(({ default: Sortable }) => {
      if (isCancelled || !sortableContainerRef.current) return;

      if (sortableInstanceRef.current) {
        sortableInstanceRef.current.destroy();
        sortableInstanceRef.current = null;
      }

      sortableInstanceRef.current = new Sortable(sortableContainerRef.current, {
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

          setScannedPages((prev) => {
            const copy = [...prev];
            const [moved] = copy.splice(evt.oldIndex!, 1);
            copy.splice(evt.newIndex!, 0, moved);
            return copy;
          });
        },
      });
    });

    return () => {
      isCancelled = true;
      if (sortableInstanceRef.current) {
        sortableInstanceRef.current.destroy();
        sortableInstanceRef.current = null;
      }
    };
  }, [scannedPages.length]);

  const cleanupThumbnails = (items: ScannedPage[]) => {
    items.forEach((item) => {
      if (item.thumbnailUrl) {
        URL.revokeObjectURL(item.thumbnailUrl);
      }
    });
  };

  const handleAddFiles = async (newFiles: FileList | File[]) => {
    if (uploading || processingCamera) return;
    setUploadError(null);

    const addedList = Array.from(newFiles);
    if (addedList.length === 0) return;

    const hasPdf = addedList.some(
      (f) => f.type === "application/pdf" || f.name.toLowerCase().endsWith(".pdf")
    );

    if (hasPdf) {
      const msg = "Direct PDF or gallery uploads are disabled. Please scan pages using your phone camera.";
      setUploadError(msg);
      toast.error(msg);
      return;
    }

    const imageFiles = addedList.filter(
      (f) =>
        f.type.startsWith("image/") ||
        /\.(jpe?g|png|webp|heic|heif)$/i.test(f.name)
    );
    if (imageFiles.length === 0) return;

    const remainingSlots = Math.max(0, MAX_SCAN_PAGES - scannedPagesRef.current.length);
    if (remainingSlots === 0) {
      toast.warning(`Maximum ${MAX_SCAN_PAGES} pages allowed per answer sheet.`);
      return;
    }

    const filesToProcess = imageFiles.slice(0, remainingSlots);
    if (imageFiles.length > remainingSlots) {
      toast.warning(`Maximum ${MAX_SCAN_PAGES} pages allowed per answer sheet.`);
    }

    setProcessingCamera(true);
    try {
      const processed: ScannedPage[] = [];
      for (const rawFile of filesToProcess) {
        try {
          const downscaled = await downscaleImageFile(rawFile, {
            maxDimension: 1920,
            quality: 0.8,
          });
          let thumbnailBlob = downscaled.thumbnailBlob;
          if (!thumbnailBlob) {
            thumbnailBlob = await createThumbnailFromFile(downscaled.file).catch(() => null);
          }
          processed.push({
            id: `page_${Date.now()}_${Math.random().toString(36).substring(2, 7)}`,
            file: downscaled.file,
            name: downscaled.file.name,
            size: downscaled.file.size,
            thumbnailBlob: thumbnailBlob || undefined,
            thumbnailUrl: thumbnailBlob ? URL.createObjectURL(thumbnailBlob) : undefined,
            dhash: downscaled.dhash,
          });
        } catch (err: any) {
          toast.error(err?.message || `Failed to process captured page ${rawFile.name}.`);
        }
      }

      if (processed.length > 0) {
        draftHydratedKeyRef.current = draftKey;
        setScannedPages((prev) => {
          const available = Math.max(0, MAX_SCAN_PAGES - prev.length);
          const accepted = processed.slice(0, available);
          processed.slice(available).forEach((unused) => {
            if (unused.thumbnailUrl) URL.revokeObjectURL(unused.thumbnailUrl);
          });
          return [...prev, ...accepted];
        });
      }
    } finally {
      setProcessingCamera(false);
    }
  };

  const handleRemovePage = async (index: number) => {
    if (uploading || processingCamera) return;
    const ok = await confirm({
      title: `Remove Page ${index + 1}?`,
      message: "This captured page will be removed from your draft answer sheet.",
      confirmText: "Remove Page",
      variant: "danger",
    });
    if (!ok) return;
    setScannedPages((prev) => {
      const target = prev[index];
      if (target?.thumbnailUrl) {
        URL.revokeObjectURL(target.thumbnailUrl);
      }
      return prev.filter((_, i) => i !== index);
    });
  };

  const handleMovePage = (index: number, direction: "up" | "down") => {
    if (uploading) return;
    setScannedPages((prev) => {
      const targetIdx = direction === "up" ? index - 1 : index + 1;
      if (targetIdx < 0 || targetIdx >= prev.length) return prev;
      const copy = [...prev];
      const temp = copy[index];
      copy[index] = copy[targetIdx];
      copy[targetIdx] = temp;
      return copy;
    });
  };

  const clearAllPagesSilent = () => {
    cleanupThumbnails(scannedPages);
    setScannedPages([]);
    setUploadError(null);
    captureSourceRef.current = "NATIVE_CAMERA";
    clearDraftPages(draftKey).catch(() => { });
  };

  const handleClearAllPages = async () => {
    if (uploading || processingCamera || scannedPages.length === 0) return;
    const ok = await confirm({
      title: "Reset All Captured Pages?",
      message: `This will permanently clear all ${scannedPages.length} captured ${scannedPages.length === 1 ? "page" : "pages"
        } from your draft. You will need to re-capture them.`,
      confirmText: "Reset All",
      variant: "danger",
    });
    if (!ok) return;
    clearAllPagesSilent();
  };

  const formatCountdown = (totalSec: number) => {
    const mins = Math.floor(totalSec / 60);
    const secs = totalSec % 60;
    return `${mins.toString().padStart(2, "0")}:${secs.toString().padStart(2, "0")}`;
  };

  const getRemainingCardTime = () => {
    if (!windowStatus || windowStatus.is_active) return null;
    const closedIso =
      windowStatus.grace_deadline_at ||
      windowStatus.deadline_at ||
      windowStatus.closed_at;
    if (!closedIso) return null;
    const closedTime = new Date(closedIso).getTime();
    if (isNaN(closedTime)) return null;
    const elapsedMs = postCloseTick - closedTime;
    const remainingMs = 2 * 60 * 60 * 1000 - elapsedMs;
    if (remainingMs <= 0) return null;
    const mins = Math.ceil(remainingMs / 60000);
    if (mins >= 60) {
      const h = Math.floor(mins / 60);
      const m = mins % 60;
      return `${h}h ${m}m`;
    }
    return `${mins}m`;
  };

  const handleUploadSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (isSubmittingRef.current || uploading || processingCamera || scannedPages.length === 0 || !activeExam) return;

    const totalMb = (scannedPages.reduce((acc, p) => acc + p.size, 0) / (1024 * 1024)).toFixed(2);
    const pageWord = scannedPages.length === 1 ? "page" : "pages";
    const ok = await confirm({
      title: "Submit Answer Sheet?",
      message: `You are about to submit ${scannedPages.length} ${pageWord} (${totalMb} MB)
      for "${activeExam.title}". Please make sure all pages are clear and in the right order.`,
      confirmText: "Yes, Submit",
      variant: "primary",
    })
    if (!ok) return;

    isSubmittingRef.current = true;
    setUploading(true);
    setUploadError(null);
    setAssemblyProgress(null);

    try {
      // Release any cached question-paper / answer-key PDF documents and rendered
      // page canvases before allocating memory for scan assembly.
      clearRegisteredPdfCaches();

      const roll = user?.roll_number || user?.student?.roll_number || "ROLL-101";
      const studentName = user?.full_name || "Enrolled Student";

      setAssemblyProgress({
        currentPage: 1,
        totalPages: scannedPages.length,
        percent: 5,
        stage: "optimizing",
        statusMessage: "Preparing pages for upload...",
      });

      const { assembleFilesToCanonicalPdf } = await import("@/lib/pdfAssembler");
      const finalPdfFile = await assembleFilesToCanonicalPdf(
        scannedPages.map((p) => p.file),
        {
          outputFilename: `answersheet_${roll.replace(/[^a-zA-Z0-9]/g, "_")}.pdf`,
          maxPageDimension: 1920,
          jpegQuality: 0.8,
          alreadyOptimized: true,
          onProgress: (p) => setAssemblyProgress(p),
        }
      );

      const pageHashes = scannedPages.map((p) => p.dhash).filter(Boolean);
      const sha256Hex = await computeSha256Hex(finalPdfFile);

      setAssemblyProgress({
        currentPage: scannedPages.length,
        totalPages: scannedPages.length,
        percent: 92,
        stage: "finalizing",
        statusMessage: "Securing upload authorization...",
      });

      let result: any = null;
      let r2PutCompleted = false;
      try {
        const ticket = await retryWithBackoff(
          () =>
            api.requestPresignedUpload(activeExam.id, {
              roll_number: roll,
              student_name: studentName,
              student_id: user?.student_id || user?.student?.student_id || user?.id,
              batch_id: user?.batch_id || user?.student?.batch_id,
            }),
          3
        );

        setAssemblyProgress({
          currentPage: scannedPages.length,
          totalPages: scannedPages.length,
          percent: 95,
          stage: "finalizing",
          statusMessage: "Uploading answer sheet to storage...",
        });

        const reportByteProgress = (ratio: number) => {
          const pct = Math.min(98, 95 + Math.floor(ratio * 3));
          setAssemblyProgress({
            currentPage: scannedPages.length,
            totalPages: scannedPages.length,
            percent: pct,
            stage: "finalizing",
            statusMessage: `Uploading answer sheet (${Math.round(ratio * 100)}%)...`,
          });
        };

        // P0-8: Retry direct-to-R2 upload (3 attempts with jitter) before falling back to VPS multipart.
        // If backend returned a local/proxy ticket (is_direct_cloud: false), skip the raw XHR PUT
        // (which lacks API_BASE + Bearer auth) and fall through cleanly to authenticated /upload-single.
        if (!ticket.is_direct_cloud) {
          throw new Error("Direct cloud upload unavailable; using server multipart upload.");
        }
        if (ticket.fields && Object.keys(ticket.fields).length > 0) {
          const ticketFields = ticket.fields;
          await retryWithBackoff(
            () => {
              const cloudFormData = new FormData();
              Object.entries(ticketFields).forEach(([k, v]) => {
                cloudFormData.append(k, String(v));
              });
              cloudFormData.append("file", finalPdfFile);
              return uploadXhrWithProgress(
                ticket.upload_url,
                "POST",
                cloudFormData,
                {},
                60000,
                reportByteProgress
              );
            },
            3
          );
        } else {
          await retryWithBackoff(
            () =>
              uploadXhrWithProgress(
                ticket.upload_url,
                ticket.method || "PUT",
                finalPdfFile,
                ticket.headers || { "Content-Type": "application/pdf" },
                60000,
                reportByteProgress
              ),
            3
          );
        }
        r2PutCompleted = true;

        setAssemblyProgress({
          currentPage: scannedPages.length,
          totalPages: scannedPages.length,
          percent: 99,
          stage: "finalizing",
          statusMessage: "Registering submission...",
        });

        const verifiedPageCount = scannedPages.length || 1;

        // P0-8: Treat 409 Conflict on confirm-upload as retryable so retries hit the 15s idempotency cache
        result = await retryWithBackoff(
          () =>
            api.confirmPresignedUpload(activeExam.id, {
              roll_number: roll,
              student_name: studentName,
              student_id: user?.student_id || user?.student?.student_id || user?.id,
              batch_id: user?.batch_id || user?.student?.batch_id,
              storage_key: ticket.destination_key,
              upload_session_id: ticket.upload_session_id,
              page_count: verifiedPageCount,
              file_size_bytes: finalPdfFile.size,
              sha256_hash: sha256Hex,
              capture_source: captureSourceRef.current,
              page_hashes: pageHashes,
            }),
          5,
          { retryOn409: true }
        );
      } catch (directErr: any) {
        const isClientRejection =
          directErr?.nonRetryable ||
          (typeof directErr?.status === "number" &&
            directErr.status >= 400 &&
            directErr.status < 500 &&
            directErr.status !== 408 &&
            directErr.status !== 429);
        if (isClientRejection || r2PutCompleted) {
          if (r2PutCompleted && !isClientRejection) {
            throw new Error(
              "Your PDF reached cloud storage, but network dropped while confirming. Please tap Submit again to finish."
            );
          }
          throw directErr;
        }
        console.warn("Direct cloud upload failed or timed out, falling back to server multipart:", directErr);
        const formData = new FormData();
        formData.append("file", finalPdfFile);
        formData.append("roll_number", roll);
        formData.append("student_name", studentName);
        formData.append("capture_source", captureSourceRef.current);
        if (pageHashes.length > 0) {
          formData.append("page_hashes", JSON.stringify(pageHashes));
        }
        if (user?.batch_id || user?.student?.batch_id) {
          formData.append("batch_id", user?.batch_id || user?.student?.batch_id || "");
        }
        const token = getAuthToken();
        const headers: Record<string, string> = {};
        if (token) headers.Authorization = `Bearer ${token}`;
        const rawJson = await uploadXhrWithProgress(
          `${API_BASE}/api/submissions/${activeExam.id}/upload-single`,
          "POST",
          formData,
          headers,
          60000,
          (ratio) => {
            const pct = Math.min(98, 95 + Math.floor(ratio * 3));
            setAssemblyProgress({
              currentPage: scannedPages.length,
              totalPages: scannedPages.length,
              percent: pct,
              stage: "finalizing",
              statusMessage: `Uploading answer sheet (${Math.round(ratio * 100)}%)...`,
            });
          }
        );
        result = JSON.parse(rawJson);
      }

      setAssemblyProgress({
        currentPage: scannedPages.length,
        totalPages: scannedPages.length,
        percent: 100,
        stage: "finalizing",
        statusMessage: "Confirming submission...",
      });

      // Persist verify-sheet flag BEFORE refetching portal state so the
      // useEffect sees "1" immediately when activeExamSubmission updates.
      setNeedsSheetVerify(true);
      try {
        localStorage.setItem(verifyStorageKey, "1");
      } catch {
        // Ignore storage errors
      }
      if (!result.is_replacement) {
        const graceSec = replaceGraceMinutes * 60;
        const winRem =
          typeof windowStatus?.seconds_remaining === "number"
            ? windowStatus.seconds_remaining
            : graceSec;
        setReplaceSecondsLeft(Math.max(0, Math.min(graceSec, winRem)));
      }

      try {
        await onUploadSuccess();
      } catch {
        // Upload is already confirmed on the server; do not fail the UX on a refresh hiccup.
      }

      const successMsg = result.is_replacement
        ? "Answer sheet replaced successfully!"
        : "Answer sheet uploaded successfully!";
      setUploading(false);
      setAssemblyProgress(null);
      clearAllPagesSilent();
      setIsReplacingUpload(false);
      if (typeof window !== "undefined") {
        window.requestAnimationFrame(() => {
          window.requestAnimationFrame(() => {
            onPostSubmitScroll?.();
          });
        });
      }
      toast.success(successMsg, { title: "Submission Received" });
    } catch (err: any) {
      const errorMsg = err.message || "Failed to upload answer sheet.";
      setUploadError(errorMsg);
      toast.error(errorMsg, { title: "Upload Failed" });
    } finally {
      isSubmittingRef.current = false;
      setUploading(false);
      setAssemblyProgress(null);
    }
  };

  return (
    <FeatureCard className="p-4 sm:p-5 rounded-lg">
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 pb-4 border-b border-hairline">
        <div className="space-y-1 min-w-0">
          <div className="flex items-center gap-2 flex-wrap text-xs">
            <span className="inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-full font-medium bg-canvas-soft border border-hairline text-ink-secondary">
              <span
                className={`w-1.5 h-1.5 rounded-full shrink-0 ${showActiveWindowToStudent
                    ? windowStatus?.is_in_grace
                      ? "bg-amber-500"
                      : "bg-emerald-500"
                    : "bg-ink-faint"
                  }`}
              />
              {showActiveWindowToStudent
                ? windowStatus?.is_in_grace
                  ? "Grace Period (2m)"
                  : "Submission Window Open"
                : "Window Closed"}
            </span>
            <span className="text-ink-faint">•</span>
            <span className="text-ink-muted font-medium">{activeExam.subject}</span>
            {formatExamDate(resolveExamDate({ ...activeExam, window_status: windowStatus })) && (
              <>
                <span className="text-ink-faint">•</span>
                <span
                  className="inline-flex items-center gap-1 text-[11px] text-ink-muted tabular-nums whitespace-nowrap"
                  title="Exam Date"
                >
                  <Calendar className="h-3 w-3 text-ink-faint shrink-0" />
                  <span>{formatExamDate(resolveExamDate({ ...activeExam, window_status: windowStatus }))}</span>
                </span>
              </>
            )}
            {!windowStatus?.is_active && getRemainingCardTime() && (
              <>
                <span className="text-ink-faint">•</span>
                <span className="text-[11px] text-ink-muted">
                  Notice disappears in {getRemainingCardTime()}
                </span>
              </>
            )}
          </div>
          <h3 className="notion-heading-3 text-ink truncate">{activeExam.title}</h3>
        </div>

        {/* Countdown Clock */}
        {showActiveWindowToStudent && (
          <div className="flex items-center gap-2.5 bg-canvas-soft border border-hairline px-3 py-2 rounded-md shrink-0 self-start sm:self-auto">
            <Clock className={`h-4 w-4 shrink-0 ${countdown.isInGrace ? "text-amber-600" : "text-primary"}`} />
            <div>
              <div className="text-[11px] font-medium text-ink-muted leading-none">
                {countdown.isInGrace ? "Grace Period" : "Time Remaining"}
              </div>
              <div className="text-sm font-mono tabular-nums font-semibold text-ink mt-0.5 leading-tight">
                <AnimatedCountdown remainingSeconds={countdown.remainingSeconds} />
              </div>
            </div>
          </div>
        )}
      </div>

      {/* Submission Section */}
      <div className="mt-4 space-y-4">
        {realSubmission && !isReplacingUpload ? (
          <div className="rounded-lg border border-hairline bg-surface p-4 space-y-3.5">
            <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 pb-3 border-b border-hairline">
              <div className="flex items-center gap-3">
                <div className="h-9 w-9 rounded-md bg-canvas-soft border border-hairline flex items-center justify-center shrink-0">
                  <CheckCircle2 className="h-4 w-4 text-emerald-600" />
                </div>
                <div>
                  <div className="flex items-center gap-2">
                    <h4 className="text-sm font-semibold text-ink">Answer Sheet Submitted</h4>
                  </div>
                  <p className="text-xs text-ink-muted mt-0.5">
                    Submitted{" "}
                    {activeExamSubmission.created_at
                      ? new Date(activeExamSubmission.created_at).toLocaleDateString(undefined, {
                        month: "short",
                        day: "numeric",
                        year: "numeric",
                        hour: "2-digit",
                        minute: "2-digit",
                      })
                      : "recently"}
                  </p>
                </div>
              </div>

              {(!windowStatus?.is_active ||
                activeExamSubmission.status === "EVALUATED" ||
                activeExamSubmission.publication_status === "PUBLISHED") && (
                  <span className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full text-[11px] font-medium bg-canvas-soft text-ink-secondary border border-hairline self-start sm:self-auto">
                    <span
                      className={`w-1.5 h-1.5 rounded-full shrink-0 ${activeExamSubmission.status === "EVALUATED" ||
                          activeExamSubmission.publication_status === "PUBLISHED"
                          ? "bg-emerald-500"
                          : "bg-amber-500"
                        }`}
                    />
                    {activeExamSubmission.status === "EVALUATED" ||
                      activeExamSubmission.publication_status === "PUBLISHED"
                      ? "Evaluation Complete"
                      : "Grading in Progress"}
                  </span>
                )}
            </div>

            <div className="p-3 rounded-md bg-canvas-soft border border-hairline flex flex-col sm:flex-row sm:items-center justify-between gap-2 text-xs">
              <div className="flex flex-wrap items-center gap-2.5 text-ink-muted">
                <span className="whitespace-nowrap font-mono text-[11px] text-ink-secondary">
                  Roll <strong className="text-ink font-medium">{activeExamSubmission.roll_number}</strong>
                </span>
                {activeExamSubmission.page_count && (
                  <>
                    <span className="text-ink-faint">•</span>
                    <span className="whitespace-nowrap tabular-nums">
                      <strong className="text-ink font-medium">{activeExamSubmission.page_count}</strong>{" "}
                      {activeExamSubmission.page_count === 1 ? "page" : "pages"}
                    </span>
                  </>
                )}
              </div>
              <span className="text-[11px] text-ink-muted">
                Detailed marks unlock upon publication.
              </span>
            </div>

            <div className="grid grid-cols-1 sm:flex sm:items-center sm:justify-between gap-2.5 pt-1">
              <Link
                href={`/student/submissions/${activeExamSubmission.id}`}
                onClick={() => {
                  setNeedsSheetVerify(false);
                  try {
                    localStorage.removeItem(verifyStorageKey);
                  } catch {
                    // Ignore storage errors
                  }
                }}
                className={`notion-btn-primary justify-center px-4 py-2 text-xs ${
                  needsSheetVerify ? "btn-verify-wave" : ""
                }`}
              >
                <Eye className="h-3.5 w-3.5" />
                <span>View Submitted Sheet →</span>
              </Link>

              {showActiveWindowToStudent && (
                canStudentReplace ? (
                  <button
                    type="button"
                    onClick={() => {
                      setIsReplacingUpload(true);
                      clearAllPagesSilent();
                    }}
                    className="notion-btn-utility justify-center px-3.5 py-2 text-xs tabular-nums"
                  >
                    <RotateCcw className="h-3.5 w-3.5 text-ink-muted" />
                    <span>
                      {replaceSecondsLeft !== null
                        ? `Replace Answer Sheet (${formatReplaceTimer(replaceSecondsLeft)})`
                        : "Replace Answer Sheet"}
                    </span>
                  </button>
                ) : (
                  <span
                    className="inline-flex items-center justify-center gap-1.5 px-3 py-2 rounded-md border border-hairline bg-canvas-soft text-xs font-medium text-ink-muted"
                    title={`${replaceGraceMinutes}-minute replacement window ended`}
                  >
                    <Lock className="h-3.5 w-3.5 shrink-0" />
                    <span>Submission Locked</span>
                  </span>
                )
              )}
            </div>
          </div>
        ) : windowStatus?.is_active ? (
          <form onSubmit={handleUploadSubmit} className="space-y-4">
            {isReplacingUpload && (
              <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2.5 p-3 rounded-lg bg-[#faf4ec] text-[#7a4e18] border border-[#e8dac5] dark:bg-[#241a10] dark:text-[#e5ad68] dark:border-[#422c17] text-xs">
                <div className="flex items-start sm:items-center gap-2 min-w-0">
                  <AlertCircle className="h-4 w-4 text-[#7a4e18] dark:text-[#e5ad68] shrink-0 mt-0.5 sm:mt-0" />
                  <span className="leading-relaxed">Uploading a new file will replace your existing submitted answer sheet.</span>
                </div>
                <button
                  type="button"
                  onClick={() => {
                    setIsReplacingUpload(false);
                    clearAllPagesSilent();
                  }}
                  className="w-full sm:w-auto text-center px-3 py-2 sm:py-1.5 rounded-md border border-[#dec8aa] dark:border-[#5a3d20] bg-[#f3e7d7] dark:bg-[#332211] text-xs font-semibold text-[#7a4e18] dark:text-[#e5ad68] hover:opacity-90 shrink-0 cursor-pointer transition-opacity"
                >
                  Keep Current
                </button>
              </div>
            )}

            <input
              ref={cameraInputRef}
              type="file"
              accept="image/*"
              capture="environment"
              className="hidden"
              onChange={(e) => {
                try {
                  window.localStorage.removeItem("pg_native_cam_pending");
                } catch {
                  // Ignore
                }
                if (e.target.files) handleAddFiles(e.target.files);
                e.target.value = "";
              }}
            />

            {showLowMemoryBanner && isAndroidDevice && (
              <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2.5 p-3 rounded-lg bg-[#faf4ec] text-[#7a4e18] border border-[#e8dac5] dark:bg-[#241a10] dark:text-[#e5ad68] dark:border-[#422c17] text-xs">
                <div className="flex items-start gap-2 min-w-0">
                  <AlertCircle className="h-4 w-4 shrink-0 mt-0.5" />
                  <span className="leading-relaxed">
                    Your phone closed the camera due to low memory. Use <strong>Safe Camera</strong> to scan multiple pages without leaving this screen.
                  </span>
                </div>
                <button
                  type="button"
                  disabled={uploading}
                  onClick={() => {
                    setShowLowMemoryBanner(false);
                    openSafeCamera();
                  }}
                  className="w-full sm:w-auto px-3 py-1.5 rounded-md bg-primary text-white text-xs font-semibold hover:bg-primary-hover shrink-0 cursor-pointer transition-colors"
                >
                  Open Safe Camera
                </button>
              </div>
            )}

            {scannedPages.length === 0 ? (
              <div className="rounded-xl border-2 border-dashed border-hairline hover:border-primary/50 bg-canvas-soft/40 p-6 sm:p-8 text-center transition-all">
                <div className="mx-auto h-12 w-12 rounded-full bg-primary/10 flex items-center justify-center text-primary mb-3">
                  <Camera className="h-6 w-6" />
                </div>
                <h3 className="text-sm font-bold text-ink">Capture Answer Sheet</h3>
                <p className="text-xs text-ink-muted max-w-sm mx-auto mt-1 mb-5">
                  Snap pages sequentially with your phone camera (Max {MAX_SCAN_PAGES} pages, 12 MB). Direct file or gallery uploads are disabled.
                </p>

                <div className="flex flex-col items-center justify-center gap-2.5">
                  <button
                    type="button"
                    disabled={processingCamera || uploading}
                    onClick={openNativeCamera}
                    className={`w-full sm:w-auto inline-flex items-center justify-center gap-2 px-4 py-2.5 rounded-lg bg-primary text-white text-xs font-semibold hover:bg-primary-hover shadow-xs active:scale-[0.98] transition-all cursor-pointer ${processingCamera || uploading ? "opacity-60 pointer-events-none" : ""
                      }`}
                  >
                    <Camera className="h-4 w-4" />
                    <span>{processingCamera ? "Processing Photo..." : "Scan Page (Camera)"}</span>
                  </button>
                  {isAndroidDevice && (
                    <button
                      type="button"
                      disabled={uploading}
                      onClick={openSafeCamera}
                      className="text-[11px] font-medium text-ink-muted hover:text-primary underline underline-offset-2 transition-colors cursor-pointer disabled:opacity-40"
                    >
                      Camera closing app? Use Safe Camera
                    </button>
                  )}
                </div>
              </div>
            ) : (
              <div className="rounded-xl border border-hairline bg-surface p-4 sm:p-5 space-y-4">
                <div className="flex items-center justify-between border-b border-hairline pb-3">
                  <div className="flex items-center gap-2">
                    <FileCheck2 className="h-4 w-4 text-emerald-600" />
                    <span className="text-xs font-bold text-ink">
                      {`Scanned Pages (${scannedPages.length} of ${MAX_SCAN_PAGES})`}
                    </span>
                  </div>
                  <button
                    type="button"
                    disabled={uploading || processingCamera}
                    onClick={handleClearAllPages}
                    className={`text-[11px] font-medium flex items-center gap-1 transition-colors ${uploading || processingCamera
                        ? "text-red-400/40 opacity-40 cursor-not-allowed pointer-events-none"
                        : "text-red-600 hover:text-red-700 hover:underline cursor-pointer"
                      }`}
                  >
                    <Trash2 className="h-3 w-3" />
                    Reset
                  </button>
                </div>

                <div className="space-y-2.5">
                  {/* Mobile Touch & Hold Hint */}
                  {scannedPages.length > 1 && (
                    <div className="flex sm:hidden items-center justify-between text-[11px] text-ink-muted bg-canvas-soft/70 px-2.5 py-1.5 rounded-md border border-hairline select-none">
                      <span className="flex items-center gap-1.5 font-medium">
                        <GripVertical className="h-3.5 w-3.5 text-primary shrink-0" />
                        <span>Press & hold any card to drag & reorder pages</span>
                      </span>
                    </div>
                  )}

                  <div
                    ref={sortableContainerRef}
                    className="grid grid-cols-1 sm:grid-cols-2 gap-2.5 max-h-72 overflow-y-auto pr-1"
                  >
                    {scannedPages.map((page, idx) => (
                      <div
                        key={page.id}
                        data-id={page.id}
                        className={`sortable-page-card flex items-center justify-between p-2.5 rounded-lg border border-hairline transition-colors duration-150 select-none cursor-grab active:cursor-grabbing ${uploading
                            ? "bg-canvas-soft/30 opacity-60 pointer-events-none select-none"
                            : "bg-canvas-soft/40 hover:bg-canvas-soft/80"
                          }`}
                      >
                        <div className="flex items-center gap-2 min-w-0 pr-2">
                          {/* Mobile drag grip handle */}
                          <div className="flex sm:hidden items-center justify-center text-ink-muted/50 touch-none py-1 -ml-0.5 shrink-0">
                            <GripVertical className="h-4 w-4" />
                          </div>

                          {page.thumbnailUrl ? (
                            <img
                              src={page.thumbnailUrl}
                              alt={`Page ${idx + 1}`}
                              className="h-12 w-9 rounded object-cover border border-hairline shrink-0 shadow-2xs pointer-events-none"
                            />
                          ) : (
                            <div className="h-12 w-9 rounded bg-primary/10 text-primary flex items-center justify-center shrink-0 pointer-events-none">
                              <ImageIcon className="h-4 w-4" />
                            </div>
                          )}
                          <div className="min-w-0">
                            <div className="flex items-center gap-1.5">
                              <span className="text-[10px] font-bold uppercase tracking-wider px-1.5 py-0.5 rounded bg-primary/10 text-primary pointer-events-none">
                                Page {idx + 1}
                              </span>
                            </div>
                            <p className="text-[11px] font-mono text-ink-muted truncate break-all max-w-[120px] sm:max-w-[160px] mt-0.5 pointer-events-none">
                              {page.name}
                            </p>
                            <p className="text-[10px] text-ink-faint pointer-events-none">
                              {(page.size / 1024).toFixed(0)} KB
                            </p>
                          </div>
                        </div>

                        <div className="flex items-center gap-1.5 shrink-0">
                          <button
                            type="button"
                            disabled={uploading}
                            onClick={() => setEditingPageId(page.id)}
                            title="Crop & Rotate page"
                            className="p-1.5 rounded text-ink-muted hover:text-primary hover:bg-surface disabled:opacity-30 disabled:pointer-events-none cursor-pointer"
                          >
                            <Crop className="h-3.5 w-3.5" />
                          </button>
                          {/* Arrow controls: hidden on mobile, visible on desktop */}
                          <button
                            type="button"
                            disabled={uploading || idx === 0}
                            onClick={() => handleMovePage(idx, "up")}
                            title="Move earlier"
                            className="hidden sm:inline-flex p-1 rounded text-ink-muted hover:text-ink hover:bg-surface disabled:opacity-30 disabled:pointer-events-none cursor-pointer"
                          >
                            <ArrowUp className="h-3.5 w-3.5" />
                          </button>
                          <button
                            type="button"
                            disabled={uploading || idx === scannedPages.length - 1}
                            onClick={() => handleMovePage(idx, "down")}
                            title="Move later"
                            className="hidden sm:inline-flex p-1 rounded text-ink-muted hover:text-ink hover:bg-surface disabled:opacity-30 disabled:pointer-events-none cursor-pointer"
                          >
                            <ArrowDown className="h-3.5 w-3.5" />
                          </button>
                          <span className="h-4 w-px bg-hairline mx-0.5" aria-hidden="true" />
                          <button
                            type="button"
                            disabled={uploading}
                            onClick={() => handleRemovePage(idx)}
                            title="Delete page"
                            className={`p-1.5 rounded transition-colors ${uploading
                                ? "text-ink-muted/30 opacity-30 cursor-not-allowed pointer-events-none"
                                : "text-red-500 hover:text-red-700 hover:bg-red-50 cursor-pointer"
                              }`}
                          >
                            <Trash2 className="h-3.5 w-3.5" />
                          </button>
                        </div>
                      </div>
                    ))}
                  </div>

                  {scannedPages.length < MAX_SCAN_PAGES && (
                    <div className="pt-1 flex flex-col items-center gap-2">
                      <button
                        type="button"
                        disabled={uploading || processingCamera}
                        onClick={openNativeCamera}
                        className={`notion-btn-utility w-full justify-center px-4 py-2.5 text-xs font-medium ${uploading || processingCamera ? "opacity-40 cursor-not-allowed pointer-events-none" : ""
                          }`}
                      >
                        <Camera className="h-4 w-4 text-ink-secondary" />
                        <span>{processingCamera ? "Processing Photo..." : "Scan Next Page"}</span>
                      </button>
                      {isAndroidDevice && (
                        <button
                          type="button"
                          disabled={uploading}
                          onClick={openSafeCamera}
                          className="text-[11px] font-medium text-ink-muted hover:text-primary underline underline-offset-2 transition-colors cursor-pointer disabled:opacity-40"
                        >
                          Camera closing app? Use Safe Camera
                        </button>
                      )}
                    </div>
                  )}
                </div>
              </div>
            )}

            {uploading && assemblyProgress && (
              <div className="rounded-xs bg-brand-50 border border-brand-200 p-3 space-y-2">
                <div className="flex items-center justify-between text-xs text-brand-700 font-medium">
                  <span className="flex items-center gap-1.5">
                    <Cpu className="h-3.5 w-3.5 animate-spin text-brand-600" />
                    {assemblyProgress.statusMessage}
                  </span>
                  <span>{assemblyProgress.percent}%</span>
                </div>
                <div className="w-full bg-brand-100 rounded-full h-1.5 overflow-hidden">
                  <div
                    className="bg-brand-600 h-1.5 transition-all duration-200 ease-out rounded-full"
                    style={{ width: `${assemblyProgress.percent}%` }}
                  />
                </div>
                <p className="text-[11px] text-brand-600/80">
                  Preparing high-quality PDF for submission...
                </p>
              </div>
            )}

            {uploadError && (
              <div className="rounded-xs bg-red-50 border border-red-200 p-2.5 text-xs text-red-600">
                {uploadError}
              </div>
            )}

            {scannedPages.length > 0 && (
              <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 pt-2">
                <div className="text-xs text-ink-muted">
                  <span className="font-semibold text-ink">
                    {(scannedPages.reduce((acc, p) => acc + p.size, 0) / (1024 * 1024)).toFixed(2)} MB
                  </span>{" "}
                  across {scannedPages.length} {scannedPages.length === 1 ? "page" : "pages"}
                </div>
                <ButtonPrimary type="submit" isLoading={uploading} disabled={processingCamera} className="w-full sm:w-auto">
                  {uploading
                    ? assemblyProgress && assemblyProgress.stage !== "ready"
                      ? "Preparing Document..."
                      : "Uploading PDF..."
                    : "Submit Answer Sheet"}
                </ButtonPrimary>
              </div>
            )}
          </form>
        ) : (
          <div className="flex items-center gap-2.5 text-xs text-ink-muted py-1">
            <Info className="h-4 w-4 text-ink-faint shrink-0" />
            <span>
              The upload window for <strong className="text-ink">{activeExam.title}</strong> is currently closed.
            </span>
          </div>
        )}
      </div>

      <InAppCameraModal
        isOpen={safeCameraOpen}
        remainingSlots={safeCameraStartSlots}
        onCapture={handleSafeCameraCapture}
        onDone={closeSafeCamera}
        onClose={closeSafeCamera}
      />

      <SafeCropDrawerModal
        isOpen={Boolean(editingPageId)}
        file={
          (() => {
            const pg = scannedPages.find((p) => p.id === editingPageId);
            return pg ? pg.originalFile || pg.file : null;
          })()
        }
        initialRotation={scannedPages.find((p) => p.id === editingPageId)?.cropRotation}
        initialCrop={scannedPages.find((p) => p.id === editingPageId)?.cropRect}
        title="Crop & Rotate Page"
        onClose={() => setEditingPageId(null)}
        onSave={(editedFile, state) => {
          const targetId = editingPageId;
          setEditingPageId(null);
          if (!targetId) return;
          const nextThumbnailBlob = state.thumbnailBlob;
          const nextThumbnailUrl = nextThumbnailBlob
            ? URL.createObjectURL(nextThumbnailBlob)
            : undefined;
          setScannedPages((prev) =>
            prev.map((p) => {
              if (p.id !== targetId) return p;
              if (p.thumbnailUrl) URL.revokeObjectURL(p.thumbnailUrl);
              return {
                ...p,
                originalFile: p.originalFile || p.file,
                file: editedFile,
                name: editedFile.name,
                size: editedFile.size,
                thumbnailBlob: nextThumbnailBlob,
                thumbnailUrl: nextThumbnailUrl,
                dhash: state.dhash || p.dhash,
                cropRotation: state.rotation,
                cropRect: state.crop,
              };
            })
          );
          if (!nextThumbnailBlob) {
            createThumbnailFromFile(editedFile)
              .then((thumbBlob) => {
                if (thumbBlob) applyRebuiltThumbnail(targetId, thumbBlob);
              })
              .catch(() => { });
          }
        }}
      />

      <ModalCard
        isOpen={windowClosedWarningOpen}
        onClose={() => setWindowClosedWarningOpen(false)}
        title="Submission Window Closed"
        maxWidth="max-w-md"
      >
        <div className="space-y-4 text-xs">
          <div className="flex items-start gap-3">
            <div className="h-9 w-9 rounded-md bg-amber-50 dark:bg-amber-950/40 border border-amber-200 dark:border-amber-800/60 text-amber-600 dark:text-amber-400 flex items-center justify-center shrink-0">
              <AlertCircle className="h-4 w-4" />
            </div>
            <div className="space-y-1.5 min-w-0">
              <p className="text-ink leading-relaxed">
                The submission window for <strong>{activeExam.title}</strong> closed before your
                answer sheet could be uploaded. Your camera and crop view have been closed.
              </p>
              <p className="text-ink-muted leading-relaxed">
                If this window was closed early by mistake, please contact your administrator or
                branch manager to reopen it for you.
              </p>
            </div>
          </div>
          <div className="flex justify-end">
            <ButtonPrimary onClick={() => setWindowClosedWarningOpen(false)}>
              Understood
            </ButtonPrimary>
          </div>
        </div>
      </ModalCard>
    </FeatureCard>
  );
}
