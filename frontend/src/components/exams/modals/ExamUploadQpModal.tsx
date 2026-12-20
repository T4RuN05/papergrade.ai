"use client";

import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  Upload,
  FileText,
  Loader2,
  Camera,
  Files,
  GripVertical,
  ArrowUp,
  ArrowDown,
  Trash2,
  ImageIcon,
  Crop,
} from "lucide-react";
import { ModalCard } from "@/components/ui";
import { SafeCropDrawerModal, type CropRect } from "@/components/student/SafeCropDrawerModal";

interface ExamUploadQpModalProps {
  isOpen: boolean;
  onClose: () => void;
  onSubmit: (files: File[]) => Promise<void>;
  isUploading: boolean;
}

interface PageItem {
  id: string;
  file: File;
  originalFile?: File;
  cropRotation?: number;
  cropRect?: CropRect;
  name: string;
  size: number;
  previewUrl?: string;
  isPdf: boolean;
}

function formatSize(bytes: number): string {
  if (bytes >= 1024 * 1024) return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
  return `${Math.max(1, Math.round(bytes / 1024))} KB`;
}

function isAcceptedFile(file: File): boolean {
  return (
    file.type === "application/pdf" ||
    file.type.startsWith("image/") ||
    /\.(pdf|png|jpe?g|webp|heic)$/i.test(file.name)
  );
}

export function ExamUploadQpModal({
  isOpen,
  onClose,
  onSubmit,
  isUploading,
}: ExamUploadQpModalProps) {
  const [pages, setPages] = useState<PageItem[]>([]);
  const [editingPageId, setEditingPageId] = useState<string | null>(null);
  const [isDragging, setIsDragging] = useState(false);
  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const cameraInputRef = useRef<HTMLInputElement | null>(null);
  const sortableContainerRef = useRef<HTMLDivElement | null>(null);
  const sortableInstanceRef = useRef<any>(null);
  const pagesRef = useRef(pages);

  useEffect(() => {
    pagesRef.current = pages;
  }, [pages]);

  useEffect(() => {
    return () => {
      pagesRef.current.forEach((item) => {
        if (item.previewUrl && !item.isPdf) {
          URL.revokeObjectURL(item.previewUrl);
        }
      });
    };
  }, []);

  // Touch hold & slide reordering via dynamic SortableJS import (only when 2+ pages)
  useEffect(() => {
    if (!sortableContainerRef.current || pages.length <= 1) return;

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

          setPages((prev) => {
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
  }, [pages.length]);

  useEffect(() => {
    if (sortableInstanceRef.current) {
      sortableInstanceRef.current.option("disabled", isUploading);
    }
  }, [isUploading]);

  const revokePreviews = (items: PageItem[]) => {
    items.forEach((item) => {
      if (item.previewUrl && !item.isPdf) {
        URL.revokeObjectURL(item.previewUrl);
      }
    });
  };

  const editingPage = useMemo(
    () => pages.find((p) => p.id === editingPageId) || null,
    [pages, editingPageId]
  );

  const addFiles = useCallback(
    (incoming: FileList | File[] | null) => {
      if (!incoming || isUploading) return;
      const accepted = Array.from(incoming).filter(isAcceptedFile);
      if (accepted.length === 0) return;
      const newItems: PageItem[] = accepted.map((file) => {
        const isPdf =
          file.type === "application/pdf" || file.name.toLowerCase().endsWith(".pdf");
        return {
          id: `page_${Date.now()}_${Math.random().toString(36).substring(2, 7)}`,
          file,
          name: file.name,
          size: file.size,
          previewUrl: isPdf ? undefined : URL.createObjectURL(file),
          isPdf,
        };
      });
      setPages((prev) => [...prev, ...newItems]);
    },
    [isUploading]
  );

  // Desktop Ctrl+V / Cmd+V clipboard paste support
  useEffect(() => {
    if (!isOpen || editingPageId || isUploading) return;

    const onPaste = (e: ClipboardEvent) => {
      const data = e.clipboardData;
      if (!data) return;

      const rawFiles: File[] = [];
      if (data.items && data.items.length > 0) {
        for (let i = 0; i < data.items.length; i++) {
          const item = data.items[i];
          if (item.kind === "file") {
            const f = item.getAsFile();
            if (f && isAcceptedFile(f)) rawFiles.push(f);
          }
        }
      }
      if (rawFiles.length === 0 && data.files && data.files.length > 0) {
        for (let i = 0; i < data.files.length; i++) {
          if (isAcceptedFile(data.files[i])) rawFiles.push(data.files[i]);
        }
      }
      if (rawFiles.length === 0) return;

      e.preventDefault();
      const stamp = Date.now().toString().slice(-4);
      const named = rawFiles.map((f, idx) => {
        const isGeneric = !f.name || /^image\.(png|jpe?g|webp|gif|bmp)$/i.test(f.name);
        if (!isGeneric) return f;
        const ext = f.type === "application/pdf" ? "pdf" : f.type.split("/")[1] || "png";
        return new File([f], `pasted_${stamp}_${idx + 1}.${ext}`, {
          type: f.type || "image/png",
        });
      });
      addFiles(named);
    };

    window.addEventListener("paste", onPaste);
    return () => window.removeEventListener("paste", onPaste);
  }, [isOpen, editingPageId, isUploading, addFiles]);

  const hasDraggedFiles = (e: React.DragEvent) =>
    Array.from(e.dataTransfer?.types || []).includes("Files");

  const removePage = (index: number) => {
    if (isUploading) return;
    setPages((prev) => {
      const target = prev[index];
      if (target?.previewUrl && !target.isPdf) {
        URL.revokeObjectURL(target.previewUrl);
      }
      return prev.filter((_, i) => i !== index);
    });
  };

  const movePage = (index: number, direction: "up" | "down") => {
    if (isUploading) return;
    setPages((prev) => {
      const targetIdx = direction === "up" ? index - 1 : index + 1;
      if (targetIdx < 0 || targetIdx >= prev.length) return prev;
      const copy = [...prev];
      const temp = copy[index];
      copy[index] = copy[targetIdx];
      copy[targetIdx] = temp;
      return copy;
    });
  };

  const clearPages = () => {
    revokePreviews(pagesRef.current);
    setPages([]);
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (pages.length === 0 || isUploading) return;
    const submitted = pages;
    await onSubmit(submitted.map((p) => p.file));
    revokePreviews(submitted);
    setPages([]);
  };

  const handleClose = () => {
    if (isUploading) return;
    clearPages();
    onClose();
  };

  const handleDrop = (e: React.DragEvent) => {
    if (!hasDraggedFiles(e)) return;
    e.preventDefault();
    setIsDragging(false);
    if (isUploading) return;
    addFiles(e.dataTransfer.files);
  };

  return (
    <>
      <ModalCard
        isOpen={isOpen}
        onClose={handleClose}
        title="Upload Master Question Paper"
        disableClose={isUploading}
        preventBackdropClose={isUploading}
      >
        <form onSubmit={handleSubmit} className="space-y-4">
          <p className="text-xs text-ink-muted leading-relaxed">
            Upload the master PDF or scanned pages of the question paper. This allows students to view the paper alongside their evaluated answers.
          </p>

          <div
            onDragOver={(e) => {
              if (!hasDraggedFiles(e)) return;
              e.preventDefault();
              if (!isUploading) setIsDragging(true);
            }}
            onDragLeave={(e) => {
              if (!hasDraggedFiles(e)) return;
              e.preventDefault();
              setIsDragging(false);
            }}
            onDrop={handleDrop}
          className={`border border-dashed rounded-lg p-6 text-center transition-colors bg-canvas-soft ${
            isDragging ? "border-primary bg-primary/5" : "border-hairline"
          } ${isUploading ? "opacity-40 pointer-events-none cursor-not-allowed select-none" : ""}`}
        >
          <input
            ref={fileInputRef}
            type="file"
            accept=".pdf,image/*"
            multiple
            onChange={(e) => {
              addFiles(e.target.files);
              e.target.value = "";
            }}
            className="hidden"
            disabled={isUploading}
          />
          <input
            ref={cameraInputRef}
            type="file"
            accept="image/*"
            capture="environment"
            onChange={(e) => {
              addFiles(e.target.files);
              e.target.value = "";
            }}
            className="hidden"
            disabled={isUploading}
          />

          <FileText className="h-7 w-7 text-primary mx-auto" />
          <div className="text-xs font-semibold text-ink mt-2">
            {pages.length > 0
              ? `${pages.length} page${pages.length > 1 ? "s" : ""} selected`
              : "Drag & drop or paste (Ctrl+V) the question paper"}
          </div>
          <div className="text-[11px] text-ink-muted mb-3">
            PDF or high-res images supported · add one page at a time from your camera
          </div>

          <div className="flex flex-wrap items-center justify-center gap-2">
            <button
              type="button"
              onClick={() => cameraInputRef.current?.click()}
              disabled={isUploading}
              className="notion-btn-utility disabled:opacity-40 disabled:cursor-not-allowed disabled:pointer-events-none"
            >
              <Camera className="h-3.5 w-3.5 shrink-0" />
              <span>Scan with camera</span>
            </button>
            <button
              type="button"
              onClick={() => fileInputRef.current?.click()}
              disabled={isUploading}
              className="notion-btn-utility disabled:opacity-40 disabled:cursor-not-allowed disabled:pointer-events-none"
            >
              <Files className="h-3.5 w-3.5 shrink-0" />
              <span>Choose files</span>
            </button>
          </div>
        </div>

        {pages.length > 0 && (
          <div className="space-y-2.5">
            {pages.length > 1 && (
              <div className="flex sm:hidden items-center justify-between text-[11px] text-ink-muted bg-canvas-soft/70 px-2.5 py-1.5 rounded-md border border-hairline select-none">
                <span className="flex items-center gap-1.5 font-medium">
                  <GripVertical className="h-3.5 w-3.5 text-primary shrink-0" />
                  <span>Press & hold any card to drag & reorder pages</span>
                </span>
              </div>
            )}

            <div
              ref={sortableContainerRef}
              className="grid grid-cols-1 sm:grid-cols-2 gap-2.5 max-h-60 overflow-y-auto pr-1"
            >
              {pages.map((page, idx) => (
                <div
                  key={page.id}
                  data-id={page.id}
                  className={`sortable-page-card flex items-center justify-between p-2.5 rounded-lg border border-hairline transition-colors duration-150 select-none cursor-grab active:cursor-grabbing ${
                    isUploading
                      ? "bg-canvas-soft/30 opacity-40 pointer-events-none select-none cursor-not-allowed"
                      : "bg-canvas-soft/40 hover:bg-canvas-soft/80"
                  }`}
                >
                  <div className="flex items-center gap-2 min-w-0 pr-2">
                    <div className="flex sm:hidden items-center justify-center text-ink-muted/50 touch-none py-1 -ml-0.5 shrink-0">
                      <GripVertical className="h-4 w-4" />
                    </div>

                    {page.previewUrl ? (
                      <img
                        src={page.previewUrl}
                        alt={`Page ${idx + 1}`}
                        className="h-12 w-9 rounded object-cover border border-hairline shrink-0 shadow-2xs pointer-events-none"
                      />
                    ) : (
                      <div className="h-12 w-9 rounded bg-primary/10 text-primary flex items-center justify-center shrink-0 pointer-events-none">
                        {page.isPdf ? <FileText className="h-4 w-4" /> : <ImageIcon className="h-4 w-4" />}
                      </div>
                    )}
                    <div className="min-w-0">
                      <span className="text-[10px] font-bold uppercase tracking-wider px-1.5 py-0.5 rounded bg-primary/10 text-primary pointer-events-none">
                        Page {idx + 1}
                      </span>
                      <p className="text-[11px] font-mono text-ink-muted truncate break-all max-w-[120px] sm:max-w-[160px] mt-0.5 pointer-events-none">
                        {page.name}
                      </p>
                      <p className="text-[10px] text-ink-faint pointer-events-none">
                        {formatSize(page.size)}
                      </p>
                    </div>
                  </div>

                  <div className="flex items-center gap-1 shrink-0">
                    {!page.isPdf && (
                      <button
                        type="button"
                        disabled={isUploading}
                        onClick={() => setEditingPageId(page.id)}
                        title="Crop & Rotate image"
                        className="p-1 rounded text-ink-muted hover:text-ink hover:bg-surface disabled:opacity-30 disabled:pointer-events-none cursor-pointer"
                      >
                        <Crop className="h-3.5 w-3.5" />
                      </button>
                    )}
                    <button
                      type="button"
                      disabled={isUploading || idx === 0}
                      onClick={() => movePage(idx, "up")}
                      title="Move earlier"
                      className="hidden sm:inline-flex p-1 rounded text-ink-muted hover:text-ink hover:bg-surface disabled:opacity-30 disabled:pointer-events-none cursor-pointer"
                    >
                      <ArrowUp className="h-3.5 w-3.5" />
                    </button>
                    <button
                      type="button"
                      disabled={isUploading || idx === pages.length - 1}
                      onClick={() => movePage(idx, "down")}
                      title="Move later"
                      className="hidden sm:inline-flex p-1 rounded text-ink-muted hover:text-ink hover:bg-surface disabled:opacity-30 disabled:pointer-events-none cursor-pointer"
                    >
                      <ArrowDown className="h-3.5 w-3.5" />
                    </button>
                    <button
                      type="button"
                      disabled={isUploading}
                      onClick={() => removePage(idx)}
                      title="Delete page"
                      className={`p-1 rounded transition-colors ${
                        isUploading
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
          </div>
        )}

        <div className="grid grid-cols-2 sm:flex sm:justify-end gap-2 pt-3 border-t border-hairline">
          <button
            type="button"
            onClick={handleClose}
            disabled={isUploading}
            className="notion-btn-utility justify-center disabled:opacity-40 disabled:cursor-not-allowed disabled:pointer-events-none"
          >
            Cancel
          </button>
          <button
            type="submit"
            disabled={pages.length === 0 || isUploading}
            className="notion-btn-primary justify-center disabled:opacity-50 disabled:cursor-not-allowed disabled:pointer-events-none"
          >
            {isUploading ? (
              <Loader2 className="h-3.5 w-3.5 animate-spin shrink-0" />
            ) : (
              <Upload className="h-3.5 w-3.5 shrink-0" />
            )}
            <span>{isUploading ? "Uploading..." : "Upload Paper"}</span>
          </button>
        </div>
      </form>
    </ModalCard>

      <SafeCropDrawerModal
        isOpen={Boolean(editingPage)}
        file={editingPage ? editingPage.originalFile || editingPage.file : null}
        initialRotation={editingPage?.cropRotation}
        initialCrop={editingPage?.cropRect}
        title={editingPage ? `Crop & Rotate: ${editingPage.name}` : "Crop & Rotate"}
        onClose={() => setEditingPageId(null)}
        onSave={(editedFile, state) => {
          if (!editingPage) return;
          const nextPreview = URL.createObjectURL(editedFile);
          setPages((prev) =>
            prev.map((item) => {
              if (item.id !== editingPage.id) return item;
              if (item.previewUrl && !item.isPdf) URL.revokeObjectURL(item.previewUrl);
              return {
                ...item,
                originalFile: item.originalFile || item.file,
                file: editedFile,
                name: editedFile.name,
                size: editedFile.size,
                previewUrl: nextPreview,
                cropRotation: state.rotation,
                cropRect: state.crop,
              };
            })
          );
          setEditingPageId(null);
        }}
      />
    </>
  );
}
