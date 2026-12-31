"use client";

import React, { Suspense, useEffect, useMemo, useState } from "react";
import { useSearchParams, useRouter } from "next/navigation";
import {
  BookOpen,
  Download,
  FileText,
  Library,
  Search,
  Loader2,
  AlertCircle,
} from "lucide-react";
import { useStudentResources, useEffectiveInstituteSettings } from "@/lib/queries";
import { api } from "@/lib/api";
import { useToast } from "@/lib/ToastContext";
import { Skeleton } from "@/components/ui";
import { VerticalPdfReaderModal } from "@/components/resources/VerticalPdfReaderModal";
import type { StudentResourceItem } from "@/lib/types";

const CATEGORY_TABS = [
  { id: "ALL", label: "All" },
  { id: "TEXTBOOK", label: "Textbooks" },
  { id: "NOTES", label: "Notes" },
  { id: "FORMULA_SHEET", label: "Formula Sheets" },
  { id: "SYLLABUS", label: "Syllabus" },
] as const;

function formatBytes(bytes: number): string {
  if (!bytes || bytes <= 0) return "—";
  if (bytes >= 1024 * 1024) return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
  return `${Math.max(1, Math.round(bytes / 1024))} KB`;
}

function accentColorForSubject(subject?: string | null): string {
  const s = (subject || "").toLowerCase();
  if (s.includes("phys")) return "bg-sky-500";
  if (s.includes("chem")) return "bg-violet-500";
  if (s.includes("bio")) return "bg-emerald-500";
  if (s.includes("math")) return "bg-amber-500";
  return "bg-primary";
}

function formatCategoryLabel(docType: string): string {
  switch ((docType || "").toUpperCase()) {
    case "TEXTBOOK":
      return "Textbook";
    case "NOTES":
      return "Notes";
    case "FORMULA_SHEET":
      return "Formula Sheet";
    case "SYLLABUS":
      return "Syllabus";
    default:
      return docType || "Resource";
  }
}

function ResourcesContent() {
  const searchParams = useSearchParams();
  const router = useRouter();
  const { toast } = useToast();

  const { data: effSettings } = useEffectiveInstituteSettings(true);
  const kbEnabled = effSettings?.settings?.kb_enabled !== false;

  const { data: resources = [], isLoading, error } = useStudentResources({}, kbEnabled);

  const [search, setSearch] = useState("");
  const [category, setCategory] = useState<string>("ALL");
  const [subject, setSubject] = useState<string>("ALL");
  const [activeDoc, setActiveDoc] = useState<StudentResourceItem | null>(null);
  const [activeInitialPage, setActiveInitialPage] = useState<number>(1);
  const [downloadingId, setDownloadingId] = useState<string | null>(null);

  // Support deep-link from Mark AI citation slide-in: /student/resources?doc=<id>&page=<n>
  const deepDocId = searchParams.get("doc");
  const deepPage = Number.parseInt(searchParams.get("page") || "1", 10);

  useEffect(() => {
    if (!deepDocId || resources.length === 0) return;
    const match = resources.find((r) => r.id === deepDocId);
    if (match && match.file_ext === "pdf") {
      setActiveDoc(match);
      setActiveInitialPage(Number.isFinite(deepPage) && deepPage >= 1 ? deepPage : 1);
    }
  }, [deepDocId, deepPage, resources]);

  const subjects = useMemo(() => {
    const uniq = new Set<string>();
    resources.forEach((r) => {
      if (r.subject && r.subject.trim()) uniq.add(r.subject.trim());
    });
    return ["ALL", ...Array.from(uniq).sort()];
  }, [resources]);

  const filtered = useMemo(() => {
    const q = search.trim().toLowerCase();
    return resources.filter((r) => {
      if (category !== "ALL" && r.doc_type.toUpperCase() !== category) return false;
      if (
        subject !== "ALL" &&
        (r.subject || "").trim().toLowerCase() !== subject.toLowerCase()
      ) {
        return false;
      }
      if (q) {
        const hay = `${r.title} ${r.description || ""} ${r.subject || ""} ${r.doc_type}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });
  }, [resources, search, category, subject]);

  const handleOpenResource = async (resItem: StudentResourceItem) => {
    if (resItem.file_ext === "pdf") {
      setActiveInitialPage(1);
      setActiveDoc(resItem);
      return;
    }
    if (!resItem.allow_download) {
      toast.info("This file format requires download, which is disabled by your institute.");
      return;
    }
    await handleDownload(resItem);
  };

  const handleDownload = async (resItem: StudentResourceItem) => {
    if (downloadingId) return;
    setDownloadingId(resItem.id);
    try {
      await api.downloadResourceBlob(
        resItem.id,
        resItem.file_name || `${resItem.title}.${resItem.file_ext || "pdf"}`
      );
    } catch (err: any) {
      toast.error(err?.message || "Failed to download resource.", {
        title: "Download Failed",
      });
    } finally {
      setDownloadingId(null);
    }
  };

  const handleCloseReader = () => {
    setActiveDoc(null);
    if (deepDocId) {
      router.replace("/student/resources", { scroll: false });
    }
  };

  return (
    <div className="max-w-6xl mx-auto px-4 sm:px-6 py-6 sm:py-8 space-y-6">
      {/* Header */}
      <div className="flex flex-col sm:flex-row sm:items-end justify-between gap-4 border-b border-hairline pb-5">
        <div className="space-y-1">
          <div className="inline-flex items-center gap-1.5 text-[11px] font-semibold uppercase tracking-wider text-primary">
            <Library className="h-3.5 w-3.5" />
            <span>Study Library</span>
          </div>
          <h1 className="notion-heading-1 text-2xl sm:text-3xl text-ink">
            Study Resources
          </h1>
          <p className="text-xs sm:text-sm text-ink-muted">
            Textbooks, coaching notes, formula sheets, and syllabus documents shared by your institute.
          </p>
        </div>

        <div className="relative w-full sm:w-72 shrink-0">
          <Search className="h-3.5 w-3.5 text-ink-faint absolute left-3 top-1/2 -translate-y-1/2 pointer-events-none" />
          <input
            type="text"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder="Search books, notes, subjects..."
            className="w-full h-9 pl-8 pr-3 rounded-md border border-hairline bg-surface text-xs text-ink placeholder:text-ink-faint focus:outline-none focus:border-primary"
          />
        </div>
      </div>

      {!kbEnabled ? (
        <div className="notion-card p-8 text-center space-y-2">
          <AlertCircle className="h-6 w-6 text-ink-faint mx-auto" />
          <p className="text-sm font-semibold text-ink">Study Resources Disabled</p>
          <p className="text-xs text-ink-muted">
            Your institute has not enabled the Knowledge Base &amp; Study Library yet.
          </p>
        </div>
      ) : (
        <>
          {/* Filter Bar */}
          <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
            <div className="inline-flex items-center gap-1 p-0.5 rounded-md bg-canvas-soft border border-hairline overflow-x-auto no-scrollbar max-w-full">
              {CATEGORY_TABS.map((tab) => (
                <button
                  key={tab.id}
                  type="button"
                  onClick={() => setCategory(tab.id)}
                  className={`px-3 py-1 rounded-sm text-xs font-medium whitespace-nowrap cursor-pointer transition-colors ${
                    category === tab.id
                      ? "bg-surface text-ink border border-hairline shadow-2xs font-semibold"
                      : "text-ink-muted hover:text-ink border border-transparent"
                  }`}
                >
                  {tab.label}
                </button>
              ))}
            </div>

            {subjects.length > 2 && (
              <div className="flex items-center gap-1.5 overflow-x-auto no-scrollbar max-w-full">
                {subjects.map((subj) => (
                  <button
                    key={subj}
                    type="button"
                    onClick={() => setSubject(subj)}
                    className={`px-2.5 py-1 rounded-full text-[11px] font-medium border whitespace-nowrap cursor-pointer transition-colors ${
                      subject === subj
                        ? "bg-primary/10 border-primary/40 text-primary font-semibold"
                        : "bg-surface border-hairline text-ink-muted hover:text-ink"
                    }`}
                  >
                    {subj === "ALL" ? "All Subjects" : subj}
                  </button>
                ))}
              </div>
            )}
          </div>

          {/* Grid */}
          {isLoading ? (
            <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-4">
              {Array.from({ length: 6 }).map((_, i) => (
                <Skeleton key={i} className="h-44 w-full rounded-lg" />
              ))}
            </div>
          ) : error ? (
            <div className="notion-card p-6 text-center space-y-2 border-red-500/30">
              <AlertCircle className="h-5 w-5 text-red-500 mx-auto" />
              <p className="text-sm font-semibold text-ink">Failed to load resources</p>
              <p className="text-xs text-ink-muted">
                {(error as Error)?.message || "Please try refreshing the page."}
              </p>
            </div>
          ) : filtered.length === 0 ? (
            <div className="notion-card p-10 text-center space-y-2">
              <BookOpen className="h-8 w-8 text-ink-faint mx-auto" />
              <p className="text-sm font-semibold text-ink">No resources found</p>
              <p className="text-xs text-ink-muted max-w-sm mx-auto">
                {resources.length === 0
                  ? "Your institute hasn't published any textbooks or notes here yet."
                  : "Try clearing your search or switching subject/category filters."}
              </p>
            </div>
          ) : (
            <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-4">
              {filtered.map((item) => {
                const isPdf = item.file_ext === "pdf";
                const isBusy = downloadingId === item.id;
                return (
                  <article
                    key={item.id}
                    className="notion-card flex flex-col overflow-hidden hover:border-primary/40 transition-colors"
                  >
                    <div className={`h-1 w-full ${accentColorForSubject(item.subject)}`} />
                    <div className="p-4 flex-1 flex flex-col justify-between gap-4">
                      <div className="space-y-2.5">
                        <div className="flex items-center justify-between gap-2">
                          <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[10px] font-semibold bg-canvas-soft border border-hairline text-ink-secondary">
                            {isPdf ? (
                              <BookOpen className="h-2.5 w-2.5 text-primary shrink-0" />
                            ) : (
                              <FileText className="h-2.5 w-2.5 text-ink-muted shrink-0" />
                            )}
                            {formatCategoryLabel(item.doc_type)}
                          </span>
                          <span className="text-[10px] font-mono uppercase text-ink-faint px-1.5 py-0.5 rounded bg-canvas-soft border border-hairline">
                            {item.file_ext}
                          </span>
                        </div>

                        <div className="space-y-1">
                          <h2 className="text-sm font-semibold text-ink leading-snug line-clamp-2">
                            {item.title}
                          </h2>
                          {item.subject && (
                            <p className="text-[11px] font-medium text-primary">
                              {item.subject}
                            </p>
                          )}
                          {item.description && (
                            <p className="text-xs text-ink-muted leading-relaxed line-clamp-2">
                              {item.description}
                            </p>
                          )}
                        </div>
                      </div>

                      <div className="pt-3 border-t border-hairline flex items-center justify-between gap-2">
                        <div className="text-[11px] text-ink-muted font-mono tabular-nums truncate">
                          {item.page_count ? `${item.page_count} pg · ` : ""}
                          {formatBytes(item.file_size_bytes)}
                        </div>

                        <div className="flex items-center gap-1.5 shrink-0">
                          {item.allow_download && (
                            <button
                              type="button"
                              disabled={isBusy}
                              onClick={() => handleDownload(item)}
                              className="notion-btn-utility min-h-0 h-8 px-2.5 text-xs disabled:opacity-50"
                              title="Download file"
                              aria-label={`Download ${item.title}`}
                            >
                              {isBusy ? (
                                <Loader2 className="h-3.5 w-3.5 animate-spin shrink-0" />
                              ) : (
                                <Download className="h-3.5 w-3.5 shrink-0" />
                              )}
                            </button>
                          )}
                          <button
                            type="button"
                            onClick={() => handleOpenResource(item)}
                            className="notion-btn-primary min-h-0 h-8 px-3 text-xs"
                          >
                            {isPdf ? "Read" : "Open"}
                          </button>
                        </div>
                      </div>
                    </div>
                  </article>
                );
              })}
            </div>
          )}
        </>
      )}

      <VerticalPdfReaderModal
        resource={activeDoc}
        initialPage={activeInitialPage}
        onClose={handleCloseReader}
      />
    </div>
  );
}

export default function StudentResourcesPage() {
  return (
    <Suspense
      fallback={
        <div className="max-w-6xl mx-auto px-4 sm:px-6 py-8">
          <Skeleton className="h-10 w-56 mb-6" />
          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-4">
            {Array.from({ length: 6 }).map((_, i) => (
              <Skeleton key={i} className="h-44 w-full rounded-lg" />
            ))}
          </div>
        </div>
      }
    >
      <ResourcesContent />
    </Suspense>
  );
}
