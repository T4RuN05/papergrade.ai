"use client";

import React, { useEffect, useMemo, useRef, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import {
  BookOpen,
  Upload,
  Trash2,
  RefreshCw,
  Download,
  Search,
  Loader2,
  CheckCircle2,
  AlertCircle,
  Globe,
  Building2,
  Library,
  FileText,
  Lock,
  Eye,
  EyeOff,
} from "lucide-react";
import { api } from "@/lib/api";
import { queryKeys } from "@/lib/queryKeys";
import { useKbDocuments, useKbStatus } from "@/lib/queries";
import { useToast } from "@/lib/ToastContext";
import { AppleSelect, Skeleton, useConfirm } from "@/components/ui";
import type {
  KbDocType,
  KbDocVisibility,
  KbDocumentItem,
  KbSearchPreviewHit,
} from "@/lib/types";

interface InstituteKbManagerProps {
  instituteId: string;
  instituteName: string;
  isRootAdmin: boolean;
  kbEnabled: boolean;
  maxDocuments: number;
  maxFileSizeMb: number;
}

type LibraryFilter = "ALL" | "INSTITUTE" | "LIBRARY" | "GLOBAL";
type UploadMode = "EMBEDDINGS_ONLY" | "BOTH" | "RESOURCES_ONLY";

const DOC_TYPE_OPTIONS: { value: KbDocType; label: string }[] = [
  { value: "NOTES", label: "Coaching Notes" },
  { value: "TEXTBOOK", label: "Textbook" },
  { value: "SYLLABUS", label: "Syllabus" },
  { value: "FORMULA_SHEET", label: "Formula Sheet" },
  { value: "POLICY", label: "Policy / Manual" },
];

const ALLOWED_EXTENSIONS = [".pdf", ".docx", ".txt", ".md"];

function formatBytes(bytes: number): string {
  if (!bytes || bytes <= 0) return "—";
  if (bytes >= 1024 * 1024) return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
  return `${Math.max(1, Math.round(bytes / 1024))} KB`;
}

function VisibilityBadge({ visibility }: { visibility: KbDocVisibility }) {
  if (visibility === "GLOBAL") {
    return (
      <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[10px] font-semibold bg-canvas-soft border border-hairline text-ink-secondary whitespace-nowrap">
        <Globe className="h-2.5 w-2.5 shrink-0" />
        Global Policy
      </span>
    );
  }
  if (visibility === "LIBRARY") {
    return (
      <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[10px] font-semibold bg-primary/10 border border-primary/20 text-primary whitespace-nowrap">
        <Library className="h-2.5 w-2.5 shrink-0" />
        Shared Library
      </span>
    );
  }
  return (
    <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[10px] font-semibold bg-canvas-soft border border-hairline text-ink whitespace-nowrap">
      <Building2 className="h-2.5 w-2.5 shrink-0" />
      Private
    </span>
  );
}

function StatusBadge({ doc }: { doc: KbDocumentItem }) {
  if (doc.status === "PROCESSING") {
    return (
      <span className="inline-flex items-center gap-1.5 px-2 py-0.5 rounded-full text-[10px] font-semibold bg-canvas-soft border border-hairline text-primary whitespace-nowrap">
        <Loader2 className="h-2.5 w-2.5 animate-spin shrink-0" />
        Indexing...
      </span>
    );
  }
  if (doc.status === "FAILED") {
    return (
      <span
        className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[10px] font-semibold bg-red-500/10 border border-red-500/25 text-red-600 dark:text-red-400 whitespace-nowrap"
        title={doc.error_message || "Embedding failed"}
      >
        <AlertCircle className="h-2.5 w-2.5 shrink-0" />
        Failed
      </span>
    );
  }
  return (
    <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[10px] font-semibold bg-emerald-500/10 border border-emerald-500/25 text-emerald-700 dark:text-emerald-400 whitespace-nowrap">
      <CheckCircle2 className="h-2.5 w-2.5 shrink-0" />
      Ready
    </span>
  );
}

export function InstituteKbManager({
  instituteId,
  instituteName,
  isRootAdmin,
  kbEnabled,
  maxDocuments,
  maxFileSizeMb,
}: InstituteKbManagerProps) {
  const queryClient = useQueryClient();
  const { toast } = useToast();
  const { confirm } = useConfirm();
  const fileInputRef = useRef<HTMLInputElement | null>(null);

  const [filter, setFilter] = useState<LibraryFilter>("ALL");

  // Upload form state (ROOT_ADMIN only)
  const [selectedFile, setSelectedFile] = useState<File | null>(null);
  const [title, setTitle] = useState("");
  const [visibility, setVisibility] = useState<KbDocVisibility>("INSTITUTE");
  const [docType, setDocType] = useState<KbDocType>("NOTES");
  const [subject, setSubject] = useState("");
  const [description, setDescription] = useState("");
  const [uploadMode, setUploadMode] = useState<UploadMode>("EMBEDDINGS_ONLY");
  const [allowDownload, setAllowDownload] = useState(true);
  const [replaceExisting, setReplaceExisting] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [dragActive, setDragActive] = useState(false);

  // Per-row action loading state
  const [busyDocId, setBusyDocId] = useState<string | null>(null);

  // Retrieval preview state (ROOT_ADMIN only)
  const [previewQuery, setPreviewQuery] = useState("");
  const [previewLoading, setPreviewLoading] = useState(false);
  const [previewHits, setPreviewHits] = useState<KbSearchPreviewHit[] | null>(null);

  const {
    data: docs = [],
    isLoading: docsLoading,
    refetch: refetchDocs,
  } = useKbDocuments(instituteId, Boolean(instituteId), isRootAdmin);

  const { data: kbStatus, refetch: refetchStatus } = useKbStatus(
    instituteId,
    Boolean(instituteId)
  );

  // Zero idle polling: refresh header chunk counts once when indexing transitions back to settled.
  const prevProcessingRef = useRef(false);
  useEffect(() => {
    const hasProcessing = docs.some((d) => d.status === "PROCESSING");
    if (prevProcessingRef.current && !hasProcessing) {
      refetchStatus();
    }
    prevProcessingRef.current = hasProcessing;
  }, [docs, refetchStatus]);

  const invalidateKb = () => {
    queryClient.invalidateQueries({ queryKey: queryKeys.kb.all() });
  };

  const counts = useMemo(() => {
    const instCount = docs.filter((d) => d.visibility === "INSTITUTE").length;
    const libCount = docs.filter((d) => d.visibility === "LIBRARY").length;
    const globalCount = docs.filter((d) => d.visibility === "GLOBAL").length;
    return { instCount, libCount, globalCount };
  }, [docs]);

  const filteredDocs = useMemo(() => {
    if (filter === "ALL") return docs;
    return docs.filter((d) => d.visibility === filter);
  }, [docs, filter]);

  const pickFile = (file: File | null) => {
    if (!file) return;
    const lower = file.name.toLowerCase();
    const okExt = ALLOWED_EXTENSIONS.some((ext) => lower.endsWith(ext));
    if (!okExt) {
      toast.error("Only .pdf, .docx, .txt, and .md files are supported.", {
        title: "Unsupported File",
      });
      return;
    }
    const maxMb = visibility === "INSTITUTE" ? maxFileSizeMb : 50;
    if (file.size > maxMb * 1024 * 1024) {
      toast.error(`File exceeds the ${maxMb} MB limit.`, {
        title: "File Too Large",
      });
      return;
    }
    setSelectedFile(file);
    if (!title.trim()) {
      const stripped = file.name.replace(/\.[^.]+$/, "").replace(/[_-]+/g, " ").trim();
      setTitle(stripped);
    }
  };

  const handleVisibilityChange = (next: KbDocVisibility) => {
    setVisibility(next);
    if (next === "GLOBAL") {
      setDocType("POLICY");
      setUploadMode("EMBEDDINGS_ONLY");
    } else if (next === "LIBRARY" && docType === "POLICY") {
      setDocType("TEXTBOOK");
    }
  };

  const handleUpload = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!selectedFile || !title.trim() || uploading) return;

    const effMode: UploadMode = visibility === "GLOBAL" ? "EMBEDDINGS_ONLY" : uploadMode;
    const enableEmbeddings = effMode !== "RESOURCES_ONLY";
    const isStudentVisible = effMode !== "EMBEDDINGS_ONLY";

    const fd = new FormData();
    fd.append("file", selectedFile);
    fd.append("title", title.trim());
    fd.append("visibility", visibility);
    fd.append("doc_type", visibility === "GLOBAL" ? "POLICY" : docType);
    if (subject.trim()) fd.append("subject", subject.trim());
    if (description.trim()) fd.append("description", description.trim());
    fd.append("enable_embeddings", String(enableEmbeddings));
    fd.append("is_student_visible", String(isStudentVisible));
    fd.append("allow_download", String(allowDownload));
    if (visibility === "INSTITUTE") {
      fd.append("institute_id", instituteId);
    } else if (visibility === "LIBRARY") {
      fd.append("grant_institute_id", instituteId);
    }
    fd.append("replace_existing", String(replaceExisting));

    setUploading(true);
    try {
      await api.uploadKbDocument(fd);
      toast.success(
        enableEmbeddings
          ? `Queued "${title.trim()}" for chunking & embedding. Status updates automatically.`
          : `Published "${title.trim()}" directly to Student Resources.`,
        { title: enableEmbeddings ? "Upload Accepted" : "Resource Published" }
      );
      setSelectedFile(null);
      setTitle("");
      setSubject("");
      setDescription("");
      setUploadMode("EMBEDDINGS_ONLY");
      setAllowDownload(true);
      setReplaceExisting(false);
      if (fileInputRef.current) fileInputRef.current.value = "";
      invalidateKb();
      queryClient.invalidateQueries({ queryKey: queryKeys.resources.all() });
      await Promise.all([refetchDocs(), refetchStatus()]);
    } catch (err: any) {
      toast.error(err?.message || "Failed to upload document.", {
        title: "Upload Failed",
      });
    } finally {
      setUploading(false);
    }
  };

  const handleToggleStudentVisible = async (doc: KbDocumentItem) => {
    if (busyDocId) return;
    setBusyDocId(doc.id);
    try {
      const currentlyVisible =
        doc.visibility === "LIBRARY"
          ? Boolean(doc.grant_student_visible)
          : Boolean(doc.is_student_visible);
      const nextVisible = !currentlyVisible;

      if (doc.visibility === "LIBRARY") {
        await api.updateKbGrantVisibility(doc.id, instituteId, nextVisible);
      } else {
        await api.updateKbDocument(doc.id, { is_student_visible: nextVisible });
      }
      toast.success(
        nextVisible
          ? `"${doc.title}" is now visible in Student Resources for ${instituteName}.`
          : `"${doc.title}" is now Mark AI-only for ${instituteName}.`,
        { title: nextVisible ? "Shown to Students" : "Hidden from Students" }
      );
      invalidateKb();
      queryClient.invalidateQueries({ queryKey: queryKeys.resources.all() });
      await refetchDocs();
    } catch (err: any) {
      toast.error(err?.message || "Could not update student visibility.", {
        title: "Update Failed",
      });
    } finally {
      setBusyDocId(null);
    }
  };

  const handleToggleGrant = async (doc: KbDocumentItem) => {
    if (busyDocId) return;
    setBusyDocId(doc.id);
    try {
      if (doc.is_granted_to_selected) {
        await api.revokeKbDocumentGrant(doc.id, instituteId);
        toast.info(`Removed "${doc.title}" from ${instituteName}.`, {
          title: "Access Revoked",
        });
      } else {
        await api.grantKbDocument(doc.id, instituteId);
        toast.success(`Assigned "${doc.title}" privately to ${instituteName}.`, {
          title: "Access Granted",
        });
      }
      invalidateKb();
      await Promise.all([refetchDocs(), refetchStatus()]);
    } catch (err: any) {
      toast.error(err?.message || "Could not update library grant.", {
        title: "Action Failed",
      });
    } finally {
      setBusyDocId(null);
    }
  };

  const handleReembed = async (doc: KbDocumentItem) => {
    if (busyDocId) return;
    setBusyDocId(doc.id);
    try {
      await api.reembedKbDocument(doc.id);
      toast.info(`Re-indexing "${doc.title}" from archived source file.`, {
        title: "Re-embed Started",
      });
      invalidateKb();
      await refetchDocs();
    } catch (err: any) {
      toast.error(err?.message || "Failed to start re-embedding.", {
        title: "Re-embed Failed",
      });
    } finally {
      setBusyDocId(null);
    }
  };

  const handleDownload = async (doc: KbDocumentItem) => {
    if (busyDocId) return;
    setBusyDocId(doc.id);
    try {
      await api.downloadKbDocumentBlob(doc.id, doc.file_name || `${doc.title}.pdf`);
    } catch (err: any) {
      toast.error(err?.message || "Download failed.", { title: "Download Error" });
    } finally {
      setBusyDocId(null);
    }
  };

  const handleDelete = async (doc: KbDocumentItem) => {
    const scopeWarning =
      doc.visibility === "GLOBAL"
        ? "This removes a GLOBAL PaperGrade policy document for ALL institutes."
        : doc.visibility === "LIBRARY"
        ? "This deletes the shared library document and revokes it from every assigned institute."
        : `This permanently deletes "${doc.title}" and all its vector chunks from ${instituteName}.`;

    const ok = await confirm({
      title: `Delete "${doc.title}"?`,
      message: `${scopeWarning} The archived source file in storage will also be deleted.`,
      confirmText: "Delete Permanently",
      variant: "danger",
    });
    if (!ok) return;

    setBusyDocId(doc.id);
    try {
      await api.deleteKbDocument(doc.id);
      toast.success(`Deleted "${doc.title}".`, { title: "Document Deleted" });
      invalidateKb();
      await Promise.all([refetchDocs(), refetchStatus()]);
    } catch (err: any) {
      toast.error(err?.message || "Failed to delete document.", {
        title: "Delete Failed",
      });
    } finally {
      setBusyDocId(null);
    }
  };

  const handlePreviewSearch = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!previewQuery.trim() || previewLoading) return;
    setPreviewLoading(true);
    try {
      const res = await api.previewKbSearch({
        query: previewQuery.trim(),
        institute_id: instituteId,
      });
      setPreviewHits(res.hits || []);
    } catch (err: any) {
      toast.error(err?.message || "Retrieval preview failed.", {
        title: "Preview Failed",
      });
    } finally {
      setPreviewLoading(false);
    }
  };

  return (
    <div className="notion-card overflow-hidden">
      {/* Header & Quota Strip */}
      <div className="p-4 sm:p-5 border-b border-hairline bg-canvas-soft/40 flex flex-col sm:flex-row sm:items-center justify-between gap-3">
        <div className="space-y-1 min-w-0">
          <div className="flex flex-wrap items-center gap-2">
            <BookOpen className="h-4 w-4 text-primary shrink-0" />
            <h3 className="notion-heading-3 text-base text-ink">
              Knowledge Base Library
            </h3>
            {!isRootAdmin && (
              <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[10px] font-semibold bg-surface border border-hairline text-ink-muted">
                <Lock className="h-2.5 w-2.5 shrink-0" />
                Managed by PaperGrade AI
              </span>
            )}
          </div>
          <p className="text-xs text-ink-muted leading-relaxed">
            Private notes &amp; assigned curriculum textbooks are strictly isolated to{" "}
            <strong className="font-medium text-ink-secondary">{instituteName}</strong>. Only PaperGrade AI policy docs are global.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2 text-[11px] font-mono tabular-nums text-ink-secondary shrink-0">
          <span className="px-2.5 py-1 rounded-md bg-surface border border-hairline">
            {kbStatus?.institute_documents ?? counts.instCount} / {maxDocuments} Private
          </span>
          <span className="px-2.5 py-1 rounded-md bg-surface border border-hairline">
            {kbStatus?.granted_library_documents ?? 0} Library
          </span>
          <span className="px-2.5 py-1 rounded-md bg-surface border border-hairline">
            {kbStatus?.chunks ?? 0} Chunks
          </span>
        </div>
      </div>

      {!kbEnabled && (
        <div className="mx-4 sm:mx-5 mt-4 p-3 rounded-md border border-amber-500/30 bg-amber-500/10 flex items-start gap-2 text-xs text-amber-800 dark:text-amber-300">
          <AlertCircle className="h-4 w-4 shrink-0 mt-0.5" />
          <span>
            Knowledge Base retrieval is currently disabled for {instituteName}. Toggle &ldquo;Knowledge Base Retrieval (RAG)&rdquo; on above and save to activate uploads and retrieval.
          </span>
        </div>
      )}

      {/* Upload Form (ROOT_ADMIN only) */}
      {isRootAdmin && (
        <form
          onSubmit={handleUpload}
          className="p-4 sm:p-5 border-b border-hairline space-y-4"
        >
          <div className="flex items-center justify-between gap-2">
            <span className="text-xs font-semibold text-ink">
              Upload Document (Archived in R2 + Auto-Embedded)
            </span>
            <span className="text-[11px] text-ink-faint">
              .pdf, .docx, .txt, .md · Max{" "}
              {visibility === "INSTITUTE" ? maxFileSizeMb : 50} MB
            </span>
          </div>

          <div
            onDragOver={(e) => {
              e.preventDefault();
              setDragActive(true);
            }}
            onDragLeave={() => setDragActive(false)}
            onDrop={(e) => {
              e.preventDefault();
              setDragActive(false);
              pickFile(e.dataTransfer.files?.[0] || null);
            }}
            onClick={() => fileInputRef.current?.click()}
            className={`border border-dashed rounded-md p-4 text-center cursor-pointer transition-colors ${
              dragActive
                ? "border-primary bg-primary/5"
                : "border-hairline hover:border-primary/50 bg-canvas-soft/40"
            }`}
          >
            <input
              ref={fileInputRef}
              type="file"
              accept=".pdf,.docx,.txt,.md"
              className="hidden"
              onChange={(e) => pickFile(e.target.files?.[0] || null)}
            />
            {selectedFile ? (
              <div className="flex items-center justify-center gap-2 text-xs text-ink">
                <FileText className="h-4 w-4 text-primary shrink-0" />
                <span className="font-semibold truncate max-w-xs">
                  {selectedFile.name}
                </span>
                <span className="text-ink-muted font-mono">
                  ({formatBytes(selectedFile.size)})
                </span>
              </div>
            ) : (
              <div className="flex flex-col items-center gap-1 text-xs text-ink-muted">
                <Upload className="h-4 w-4 text-ink-faint" />
                <span>
                  Click or drop a text-selectable PDF, DOCX, TXT, or Markdown file
                </span>
              </div>
            )}
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3">
            <div className="lg:col-span-2">
              <label className="block text-[11px] font-medium text-ink-muted mb-1">
                Document Title
              </label>
              <input
                type="text"
                required
                value={title}
                onChange={(e) => setTitle(e.target.value)}
                placeholder="e.g. Organic Chemistry Coaching Notes"
                className="w-full h-9 px-3 rounded-xs border border-hairline bg-surface text-xs text-ink placeholder:text-ink-faint focus:outline-none focus:border-primary"
              />
            </div>

            <div>
              <label className="block text-[11px] font-medium text-ink-muted mb-1">
                Visibility Scope
              </label>
              <AppleSelect
                value={visibility}
                onChange={(v) => handleVisibilityChange(v as KbDocVisibility)}
                options={[
                  { value: "INSTITUTE", label: `Private (${instituteName})` },
                  { value: "LIBRARY", label: "Shared Library (Assign)" },
                  { value: "GLOBAL", label: "Global Policy Only" },
                ]}
                className="w-full"
              />
            </div>

            <div>
              <label className="block text-[11px] font-medium text-ink-muted mb-1">
                Category
              </label>
              <AppleSelect
                value={visibility === "GLOBAL" ? "POLICY" : docType}
                disabled={visibility === "GLOBAL"}
                onChange={(v) => setDocType(v as KbDocType)}
                options={DOC_TYPE_OPTIONS}
                className="w-full"
              />
            </div>
          </div>

          <div className="space-y-3">
            {visibility !== "GLOBAL" && (
              <div className="flex flex-wrap items-center gap-2">
                <span className="text-[11px] font-medium text-ink-muted mr-1">
                  Usage Mode:
                </span>
                {(
                  [
                    { id: "EMBEDDINGS_ONLY", label: "Embeddings Only" },
                    { id: "BOTH", label: "Mark AI + Student Resources" },
                    { id: "RESOURCES_ONLY", label: "Resources Only (No Embed)" },
                  ] as const
                ).map((modeOpt) => (
                  <button
                    key={modeOpt.id}
                    type="button"
                    onClick={() => setUploadMode(modeOpt.id)}
                    className={`px-2.5 py-1 rounded-md text-[11px] font-medium border cursor-pointer transition-colors ${
                      uploadMode === modeOpt.id
                        ? "bg-primary/10 border-primary/40 text-primary font-semibold"
                        : "bg-canvas-soft border-hairline text-ink-muted hover:text-ink"
                    }`}
                  >
                    {modeOpt.label}
                  </button>
                ))}
                {uploadMode === "RESOURCES_ONLY" && (
                  <span className="text-[10px] text-ink-faint">
                    Scanned PDFs allowed · $0 embedding cost
                  </span>
                )}
              </div>
            )}

            <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
              <div className="flex flex-col sm:flex-row sm:items-center gap-3 flex-1">
                <input
                  type="text"
                  value={subject}
                  onChange={(e) => setSubject(e.target.value)}
                  placeholder="Subject (optional, e.g. Physics)"
                  className="h-9 sm:w-48 px-3 rounded-xs border border-hairline bg-surface text-xs text-ink placeholder:text-ink-faint focus:outline-none focus:border-primary"
                />
                {visibility !== "GLOBAL" && uploadMode !== "EMBEDDINGS_ONLY" && (
                  <input
                    type="text"
                    value={description}
                    onChange={(e) => setDescription(e.target.value)}
                    placeholder="Short card description (optional)"
                    className="h-9 flex-1 min-w-[160px] px-3 rounded-xs border border-hairline bg-surface text-xs text-ink placeholder:text-ink-faint focus:outline-none focus:border-primary"
                  />
                )}
              </div>

              <button
                type="submit"
                disabled={!selectedFile || !title.trim() || uploading || (visibility === "INSTITUTE" && !kbEnabled)}
                className="notion-btn-primary text-xs justify-center disabled:opacity-50 shrink-0"
              >
                {uploading ? (
                  <Loader2 className="h-3.5 w-3.5 animate-spin shrink-0" />
                ) : (
                  <Upload className="h-3.5 w-3.5 shrink-0" />
                )}
                <span>
                  {uploading
                    ? "Uploading..."
                    : uploadMode === "RESOURCES_ONLY" && visibility !== "GLOBAL"
                    ? "Publish Resource"
                    : "Upload & Embed"}
                </span>
              </button>
            </div>

            <div className="flex flex-wrap items-center gap-4">
              {visibility !== "GLOBAL" && uploadMode !== "EMBEDDINGS_ONLY" && (
                <label className="inline-flex items-center gap-2 text-xs text-ink-secondary cursor-pointer select-none">
                  <input
                    type="checkbox"
                    checked={allowDownload}
                    onChange={(e) => setAllowDownload(e.target.checked)}
                    className="accent-primary"
                  />
                  <span>Allow students to download</span>
                </label>
              )}
              <label className="inline-flex items-center gap-2 text-xs text-ink-secondary cursor-pointer select-none">
                <input
                  type="checkbox"
                  checked={replaceExisting}
                  onChange={(e) => setReplaceExisting(e.target.checked)}
                  className="accent-primary"
                />
                <span>Replace if identical file already exists</span>
              </label>
            </div>
          </div>
        </form>
      )}

      {/* Filter Bar */}
      <div className="px-4 sm:px-5 py-3 border-b border-hairline flex flex-wrap items-center justify-between gap-2 bg-canvas-soft/20">
        <div className="inline-flex items-center gap-1 p-0.5 rounded-md bg-canvas-soft border border-hairline overflow-x-auto no-scrollbar">
          {(
            [
              { id: "ALL", label: `All (${docs.length})` },
              { id: "INSTITUTE", label: `Private (${counts.instCount})` },
              { id: "LIBRARY", label: `Library (${counts.libCount})` },
              { id: "GLOBAL", label: `Global (${counts.globalCount})` },
            ] as const
          ).map((tab) => (
            <button
              key={tab.id}
              type="button"
              onClick={() => setFilter(tab.id)}
              className={`px-2.5 py-1 rounded-sm text-xs font-medium whitespace-nowrap cursor-pointer transition-colors ${
                filter === tab.id
                  ? "bg-surface text-ink border border-hairline shadow-2xs font-semibold"
                  : "text-ink-muted hover:text-ink border border-transparent"
              }`}
            >
              {tab.label}
            </button>
          ))}
        </div>

        <button
          type="button"
          onClick={() => {
            refetchDocs();
            refetchStatus();
          }}
          className="notion-btn-utility min-h-0 h-7 px-2.5 text-xs"
        >
          <RefreshCw className="h-3 w-3 shrink-0" />
          <span>Refresh</span>
        </button>
      </div>

      {/* Document Inventory */}
      {docsLoading ? (
        <div className="p-5 space-y-2.5">
          <Skeleton className="h-12 w-full rounded-md" />
          <Skeleton className="h-12 w-full rounded-md" />
        </div>
      ) : filteredDocs.length === 0 ? (
        <div className="p-8 text-center text-xs text-ink-muted">
          No documents in this view yet.
        </div>
      ) : (
        <div className="divide-y divide-hairline">
          {filteredDocs.map((doc) => {
            const busy = busyDocId === doc.id;
            return (
              <div
                key={doc.id}
                className="p-4 sm:px-5 flex flex-col lg:flex-row lg:items-center justify-between gap-3"
              >
                <div className="space-y-1.5 min-w-0 flex-1">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="text-sm font-semibold text-ink truncate">
                      {doc.title}
                    </span>
                    <VisibilityBadge visibility={doc.visibility} />
                    <StatusBadge doc={doc} />
                    {!doc.enable_embeddings && (
                      <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[10px] font-semibold bg-canvas-soft border border-hairline text-ink-muted whitespace-nowrap">
                        Resources Only
                      </span>
                    )}
                    {((doc.visibility === "INSTITUTE" && doc.is_student_visible) ||
                      (doc.visibility === "LIBRARY" && doc.is_granted_to_selected && doc.grant_student_visible)) && (
                      <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[10px] font-semibold bg-sky-500/10 border border-sky-500/25 text-sky-700 dark:text-sky-400 whitespace-nowrap">
                        <Eye className="h-2.5 w-2.5 shrink-0" />
                        Student Visible
                      </span>
                    )}
                  </div>
                  <div className="flex flex-wrap items-center gap-x-2.5 gap-y-1 text-[11px] text-ink-muted">
                    <span className="font-mono">{doc.doc_type}</span>
                    {doc.subject && (
                      <>
                        <span>•</span>
                        <span>{doc.subject}</span>
                      </>
                    )}
                    {doc.page_count != null && (
                      <>
                        <span>•</span>
                        <span className="tabular-nums">{doc.page_count} pg</span>
                      </>
                    )}
                    <span>•</span>
                    <span className="tabular-nums">{doc.chunk_count} chunks</span>
                    {(doc.figure_count ?? 0) > 0 && (
                      <>
                        <span>•</span>
                        <span className="tabular-nums">{doc.figure_count} figs</span>
                      </>
                    )}
                    {doc.file_size_bytes > 0 && (
                      <>
                        <span>•</span>
                        <span className="font-mono">
                          {formatBytes(doc.file_size_bytes)}
                        </span>
                      </>
                    )}
                  </div>
                  {doc.status === "FAILED" && doc.error_message && (
                    <p className="text-[11px] text-red-600 dark:text-red-400">
                      {doc.error_message}
                    </p>
                  )}
                </div>

                {isRootAdmin && (
                  <div className="flex flex-wrap items-center gap-1.5 shrink-0">
                    {doc.visibility === "LIBRARY" && (
                      <button
                        type="button"
                        disabled={busy}
                        onClick={() => handleToggleGrant(doc)}
                        className={`min-h-0 h-7 px-2.5 rounded-md text-[11px] font-semibold border transition-colors cursor-pointer disabled:opacity-50 ${
                          doc.is_granted_to_selected
                            ? "bg-emerald-500/10 border-emerald-500/30 text-emerald-700 dark:text-emerald-400 hover:bg-emerald-500/20"
                            : "bg-canvas-soft border-hairline text-ink-secondary hover:text-ink hover:border-primary/40"
                        }`}
                      >
                        {doc.is_granted_to_selected ? "Assigned" : "Assign"}
                      </button>
                    )}

                    {doc.has_source_file &&
                      ((doc.visibility === "INSTITUTE") ||
                        (doc.visibility === "LIBRARY" && doc.is_granted_to_selected)) && (
                        <button
                          type="button"
                          disabled={busy}
                          onClick={() => handleToggleStudentVisible(doc)}
                          className={`min-h-0 h-7 px-2.5 rounded-md text-[11px] font-semibold border inline-flex items-center gap-1 transition-colors cursor-pointer disabled:opacity-50 ${
                            (doc.visibility === "LIBRARY"
                              ? doc.grant_student_visible
                              : doc.is_student_visible)
                              ? "bg-sky-500/10 border-sky-500/30 text-sky-700 dark:text-sky-400 hover:bg-sky-500/20"
                              : "bg-canvas-soft border-hairline text-ink-muted hover:text-ink hover:border-primary/40"
                          }`}
                          title={
                            (doc.visibility === "LIBRARY"
                              ? doc.grant_student_visible
                              : doc.is_student_visible)
                              ? "Hide from Student Resources"
                              : "Publish to Student Resources"
                          }
                        >
                          {(doc.visibility === "LIBRARY"
                            ? doc.grant_student_visible
                            : doc.is_student_visible) ? (
                            <>
                              <Eye className="h-3 w-3 shrink-0" />
                              <span>Visible</span>
                            </>
                          ) : (
                            <>
                              <EyeOff className="h-3 w-3 shrink-0" />
                              <span>AI Only</span>
                            </>
                          )}
                        </button>
                      )}

                    {doc.has_source_file && (
                      <>
                        <button
                          type="button"
                          disabled={busy}
                          onClick={() => handleDownload(doc)}
                          className="notion-btn-utility min-h-0 h-7 px-2 text-xs disabled:opacity-50"
                          title="Download archived source file"
                        >
                          <Download className="h-3 w-3 shrink-0" />
                        </button>
                        {doc.enable_embeddings && (
                          <button
                            type="button"
                            disabled={busy || doc.status === "PROCESSING"}
                            onClick={() => handleReembed(doc)}
                            className="notion-btn-utility min-h-0 h-7 px-2 text-xs disabled:opacity-50"
                            title="Re-extract & re-embed from archived source"
                          >
                            <RefreshCw className="h-3 w-3 shrink-0" />
                          </button>
                        )}
                      </>
                    )}

                    <button
                      type="button"
                      disabled={busy}
                      onClick={() => handleDelete(doc)}
                      className="notion-btn-utility min-h-0 h-7 px-2 text-xs text-red-600 dark:text-red-400 hover:border-red-500/40 disabled:opacity-50"
                      title="Delete document permanently"
                    >
                      <Trash2 className="h-3 w-3 shrink-0" />
                    </button>
                  </div>
                )}
              </div>
            );
          })}
        </div>
      )}

      {/* Test KB Retrieval Panel ($0 LLM Cost, ROOT_ADMIN only) */}
      {isRootAdmin && (
        <div className="p-4 sm:p-5 border-t border-hairline bg-canvas-soft/30 space-y-3">
          <div className="flex items-center justify-between gap-2">
            <div className="space-y-0.5">
              <span className="text-xs font-semibold text-ink inline-flex items-center gap-1.5">
                <Search className="h-3.5 w-3.5 text-primary" />
                Test Retrieval as {instituteName}
              </span>
              <p className="text-[11px] text-ink-muted">
                Previews the exact top-4 chunks Mark AI retrieves for this institute (1 embedding call, $0 LLM cost).
              </p>
            </div>
          </div>

          <form onSubmit={handlePreviewSearch} className="flex flex-col sm:flex-row gap-2">
            <input
              type="text"
              value={previewQuery}
              onChange={(e) => setPreviewQuery(e.target.value)}
              placeholder={`e.g. "Explain Le Chatelier's principle" or "revaluation window rules"`}
              className="flex-1 h-9 px-3 rounded-xs border border-hairline bg-surface text-xs text-ink placeholder:text-ink-faint focus:outline-none focus:border-primary"
            />
            <button
              type="submit"
              disabled={!previewQuery.trim() || previewLoading}
              className="notion-btn-utility h-9 px-3.5 text-xs justify-center shrink-0 disabled:opacity-50"
            >
              {previewLoading ? (
                <Loader2 className="h-3.5 w-3.5 animate-spin shrink-0" />
              ) : (
                <Search className="h-3.5 w-3.5 shrink-0" />
              )}
              <span>{previewLoading ? "Searching..." : "Test Retrieval"}</span>
            </button>
          </form>

          {previewHits !== null && (
            <div className="space-y-2">
              {previewHits.length === 0 ? (
                <p className="text-xs text-ink-muted italic">
                  No matching chunks passed the relevance threshold for {instituteName}.
                </p>
              ) : (
                previewHits.map((hit, idx) => (
                  <div
                    key={`${hit.document_id || hit.title}-${idx}`}
                    className="p-3 rounded-md bg-surface border border-hairline space-y-1.5"
                  >
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div className="flex flex-wrap items-center gap-2 min-w-0">
                        <span className="text-xs font-semibold text-ink truncate">
                          {hit.title}
                        </span>
                        {hit.visibility && (
                          <VisibilityBadge
                            visibility={hit.visibility as KbDocVisibility}
                          />
                        )}
                        {hit.page_number != null && (
                          <span className="text-[10px] font-mono text-ink-muted">
                            p. {hit.page_number}
                          </span>
                        )}
                      </div>
                      <span className="text-[10px] font-mono tabular-nums text-primary font-semibold">
                        score {hit.score.toFixed(3)} · cos {hit.cos_sim.toFixed(3)}
                      </span>
                    </div>
                    <p className="text-[11px] text-ink-secondary leading-relaxed line-clamp-3">
                      {hit.content}
                    </p>
                  </div>
                ))
              )}
            </div>
          )}
        </div>
      )}
    </div>
  );
}
