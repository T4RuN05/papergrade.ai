"use client";

import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useQuery, keepPreviousData } from "@tanstack/react-query";
import {
  Megaphone,
  Plus,
  RefreshCw,
  Send,
  Users,
  Bell,
  Check,
  X,
  AlertTriangle,
  Clock,
  ChevronLeft,
  ChevronRight,
  ChevronDown,
  Loader2,
  Trash2,
  Pause,
  Play,
  Ban,
  Eye,
  Inbox,
  Image as ImageIcon,
  Link2,
  CircleSlash,
  MailCheck,
  Smartphone,
  CalendarClock,
} from "lucide-react";
import { useBreadcrumbs } from "@/lib/BreadcrumbContext";
import { useToast } from "@/lib/ToastContext";
import { API_BASE, getAuthHeaders, safeJson, parseErrorDetail } from "@/lib/api";
import { AppleSelect, Skeleton } from "@/components/ui";

// ---------------------------------------------------------------------------
// Types
// ---------------------------------------------------------------------------

type Audience = {
  roles: string[];
  branch_ids: string[];
  batch_ids: string[];
  condition?: string;
};

type Campaign = {
  id: string;
  name: string;
  category: string;
  tier: string;
  surface?: string;
  dismiss_policy?: string;
  action_type?: string;
  banner_priority?: number;
  banner_ends_at?: string | null;
  status: string;
  title: string;
  body: string;
  image_url: string | null;
  link_url: string | null;
  audience: Audience;
  audience_count: number | null;
  schedule_at: string | null;
  timezone: string;
  sent_count: number;
  skipped_count: number;
  failed_count: number;
  approved_by: string | null;
  approved_at: string | null;
  started_at: string | null;
  completed_at: string | null;
  created_at: string;
  updated_at: string;
};

type Recipient = {
  user_id: string;
  name: string | null;
  email: string | null;
  role: string | null;
  status: string;
  push_status: string | null;
  skip_reason: string | null;
  sent_at: string | null;
  notification_id: string | null;
};

type Funnel = {
  by_status: Record<string, number>;
  skip_reasons: Record<string, number>;
  inbox_rows: number;
  read: number;
  read_rate: number;
  banner_delivered?: number;
  banner_seen?: number;
  banner_clicked?: number;
  banner_dismissed?: number;
  banner_snoozed?: number;
  banner_completed?: number;
  total_dismiss_events?: number;
};

type BranchRow = { id: string; name: string; code?: string };
type BatchRow = { id: string; name: string; branch_id: string };

type MediaItem = {
  id: string;
  url: string;
  filename: string;
  content_type: string;
  size_bytes: number;
  width: number | null;
  height: number | null;
  created_at: string;
};

type Draft = {
  id?: string;
  name: string;
  category: string;
  surface: string;
  dismiss_policy: string;
  action_type: string;
  banner_priority: number;
  banner_ends_at: string;
  title: string;
  body: string;
  image_url: string;
  link_url: string;
  audience: Audience;
  schedule_at: string;
};

const CATEGORIES: { value: string; label: string }[] = [
  { value: "PRODUCT_UPDATE", label: "Product update" },
  { value: "EXAM_REMINDER", label: "Exam reminder" },
  { value: "RESULT_PUBLISHED", label: "Result published" },
  { value: "MAINTENANCE", label: "Maintenance" },
  { value: "ONBOARDING", label: "Onboarding" },
  { value: "ANNOUNCEMENT", label: "Announcement" },
];

const SURFACES: { value: string; label: string; hint: string }[] = [
  { value: "STANDARD", label: "In-app + push", hint: "Bell inbox row and device push." },
  { value: "BANNER", label: "App-open banner", hint: "Banner only. No bell row, no push." },
  { value: "BOTH", label: "Banner + in-app + push", hint: "Everywhere, once." },
];

const ROLE_OPTIONS = [
  { value: "STUDENT", label: "Students" },
  { value: "TEACHER", label: "Teachers" },
  { value: "BRANCH_MANAGER", label: "Branch managers" },
  { value: "INSTITUTE_DIRECTOR", label: "Institute directors" },
];

const STATUS_STYLE: Record<string, string> = {
  DRAFT: "bg-canvas-soft text-ink-muted border-hairline",
  SCHEDULED: "bg-blue-50 dark:bg-blue-500/10 text-blue-700 dark:text-blue-300 border-blue-200 dark:border-blue-500/25",
  SENDING: "bg-amber-50 dark:bg-amber-500/10 text-amber-700 dark:text-amber-300 border-amber-200 dark:border-amber-500/25",
  PAUSED: "bg-violet-50 dark:bg-violet-500/10 text-violet-700 dark:text-violet-300 border-violet-200 dark:border-violet-500/25",
  SENT: "bg-emerald-50 dark:bg-emerald-500/10 text-emerald-700 dark:text-emerald-300 border-emerald-200 dark:border-emerald-500/25",
  CANCELLED: "bg-red-50 dark:bg-red-500/10 text-red-700 dark:text-red-300 border-red-200 dark:border-red-500/25",
};

const SKIP_LABEL: Record<string, string> = {
  DUPLICATE: "Duplicate (same type < 24h)",
  CAP_EXCEEDED: "Frequency cap reached",
  USER_INACTIVE: "Inactive account",
  NO_SUBSCRIPTION: "No push device",
  QUIET_HOURS: "Quiet hours",
};

const IMAGE_SPECS = [
  { platform: "Android (Chrome)", size: "1024 × 512", ratio: "2:1", note: "Large image" },
  { platform: "Desktop (Chrome / Edge / Firefox)", size: "1024 × 512", ratio: "2:1", note: "Large image" },
  { platform: "macOS (Safari)", size: "1024 × 512", ratio: "2:1", note: "Large image" },
  { platform: "iPhone / iPad (Safari)", size: "Not shown", ratio: "—", note: "Title + body only" },
];

const MAX_IMAGE_BYTES = 3 * 1024 * 1024;

function emptyDraft(): Draft {
  return {
    name: "",
    category: "ANNOUNCEMENT",
    surface: "STANDARD",
    dismiss_policy: "PERMANENT",
    action_type: "LINK",
    banner_priority: 40,
    banner_ends_at: "",
    title: "",
    body: "",
    image_url: "",
    link_url: "",
    audience: { roles: ["STUDENT"], branch_ids: [], batch_ids: [], condition: "ALL" },
    schedule_at: "",
  };
}

function localDatetimePlusDays(days: number): string {
  const d = new Date(Date.now() + days * 24 * 60 * 60 * 1000);
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

function toLocalDatetimeInput(value: string | null | undefined): string {
  if (!value) return "";
  const d = new Date(value);
  if (Number.isNaN(d.getTime())) return "";
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

function fmtDate(value: string | null | undefined): string {
  if (!value) return "—";
  const d = new Date(value);
  if (Number.isNaN(d.getTime())) return value;
  return d.toLocaleString("en-IN", { dateStyle: "medium", timeStyle: "short" });
}

async function apiFetch<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${API_BASE}${path}`, {
    ...init,
    headers: {
      "Content-Type": "application/json",
      ...getAuthHeaders(),
      ...(init?.headers || {}),
    },
  });
  return safeJson<T>(res, "Request failed");
}

// ---------------------------------------------------------------------------
// Small building blocks
// ---------------------------------------------------------------------------

function StatusPill({ status }: { status: string }) {
  return (
    <span
      className={`inline-flex items-center px-2 py-0.5 rounded-full border text-[11px] font-medium tracking-wide ${
        STATUS_STYLE[status] || STATUS_STYLE.DRAFT
      }`}
    >
      {status}
    </span>
  );
}

function FieldLabel({ children, hint }: { children: React.ReactNode; hint?: string }) {
  return (
    <div className="flex items-baseline justify-between gap-2 mb-1.5">
      <label className="text-xs font-medium text-ink-secondary">{children}</label>
      {hint ? <span className="text-[11px] text-ink-faint">{hint}</span> : null}
    </div>
  );
}

const inputCls =
  "w-full rounded-md border border-hairline bg-surface text-ink text-sm px-3 py-2 outline-none focus:border-primary/60 focus:ring-2 focus:ring-primary/15 placeholder:text-ink-faint transition-colors";

function Checkbox({
  checked,
  onChange,
  label,
}: {
  checked: boolean;
  onChange: (v: boolean) => void;
  label: string;
}) {
  return (
    <button
      type="button"
      onClick={() => onChange(!checked)}
      className={`inline-flex items-center gap-2 px-2.5 py-1.5 rounded-md border text-xs font-medium transition-colors cursor-pointer ${
        checked
          ? "border-primary/40 bg-primary/10 text-ink"
          : "border-hairline bg-surface text-ink-muted hover:text-ink"
      }`}
    >
      <span
        className={`h-3.5 w-3.5 rounded-[3px] border flex items-center justify-center shrink-0 ${
          checked ? "bg-primary border-primary text-on-primary" : "border-hairline"
        }`}
      >
        {checked ? <Check className="h-2.5 w-2.5" /> : null}
      </span>
      {label}
    </button>
  );
}

// ---------------------------------------------------------------------------
// Banner image picker + gallery (R2-backed)
// ---------------------------------------------------------------------------

function MediaPicker({ value, onChange }: { value: string; onChange: (url: string) => void }) {
  const { toast } = useToast();
  const [items, setItems] = useState<MediaItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [uploading, setUploading] = useState(false);
  const [pickerOpen, setPickerOpen] = useState(false);
  const [dims, setDims] = useState<{ w: number; h: number } | null>(null);
  const [deletingId, setDeletingId] = useState<string | null>(null);
  const fileRef = useRef<HTMLInputElement | null>(null);

  const loadGallery = useCallback(async () => {
    try {
      const data = await apiFetch<MediaItem[]>("/api/campaigns/media");
      setItems(Array.isArray(data) ? data : []);
    } catch (err) {
      toast.error(parseErrorDetail(err, "Could not load the image gallery"));
    } finally {
      setLoading(false);
    }
  }, [toast]);

  useEffect(() => {
    loadGallery();
  }, [loadGallery]);

  useEffect(() => {
    const match = items.find((i) => i.url === value);
    if (match?.width && match?.height) setDims({ w: match.width, h: match.height });
  }, [value, items]);

  const selected = items.find((i) => i.url === value) || null;

  const handleUpload = async (file: File) => {
    if (!file.type.startsWith("image/")) {
      toast.error("Please choose a PNG, JPEG or WEBP image.");
      return;
    }
    if (file.size > MAX_IMAGE_BYTES) {
      toast.error("Image is larger than 3 MB. Compress it before uploading.");
      return;
    }
    setUploading(true);
    try {
      const fd = new FormData();
      fd.append("file", file);
      const res = await fetch(`${API_BASE}/api/campaigns/media`, {
        method: "POST",
        headers: getAuthHeaders(),
        body: fd,
      });
      const item = await safeJson<MediaItem>(res, "Upload failed");
      setItems((prev) => [item, ...prev]);
      if (item.width && item.height) setDims({ w: item.width, h: item.height });
      onChange(item.url);
      toast.success("Image uploaded to the gallery");
    } catch (err) {
      toast.error(parseErrorDetail(err, "Could not upload the image"));
    } finally {
      setUploading(false);
      if (fileRef.current) fileRef.current.value = "";
    }
  };

  const handleDelete = async (item: MediaItem) => {
    if (!window.confirm(`Remove "${item.filename}" from the banner gallery?`)) return;
    setDeletingId(item.id);
    try {
      const res = await fetch(`${API_BASE}/api/campaigns/media/${item.id}`, {
        method: "DELETE",
        headers: getAuthHeaders(),
      });
      await safeJson(res, "Delete failed");
      setItems((prev) => prev.filter((i) => i.id !== item.id));
      if (value === item.url) onChange("");
      toast.success("Image removed");
    } catch (err) {
      toast.error(parseErrorDetail(err, "Could not delete the image"));
    } finally {
      setDeletingId(null);
    }
  };

  const ratio = dims ? dims.w / dims.h : null;
  const offRatio = ratio !== null && Math.abs(ratio - 2) > 0.05;

  return (
    <div className="space-y-3">
      <FieldLabel hint="PNG / JPEG / WEBP · under 300 KB recommended">Banner image</FieldLabel>

      <div className="rounded-lg border border-hairline bg-canvas-soft/30 p-3 space-y-3">
        {value ? (
          <div className="space-y-2">
            <div className="rounded-md overflow-hidden border border-hairline bg-black/5">
              {/* eslint-disable-next-line @next/next/no-img-element */}
              <img
                src={value}
                alt="Selected banner"
                className="w-full max-h-52 object-cover"
                onLoad={(e) => {
                  const el = e.currentTarget;
                  if (!selected && el.naturalWidth && el.naturalHeight) {
                    setDims({ w: el.naturalWidth, h: el.naturalHeight });
                  }
                }}
              />
            </div>
            <div className="flex items-center justify-between gap-2 flex-wrap">
              <div className="flex items-center gap-1.5 flex-wrap text-[11px]">
                {dims ? (
                  <span
                    className={`px-2 py-0.5 rounded-full border ${
                      offRatio
                        ? "bg-amber-50 dark:bg-amber-500/10 text-amber-700 dark:text-amber-300 border-amber-200 dark:border-amber-500/25"
                        : "bg-emerald-50 dark:bg-emerald-500/10 text-emerald-700 dark:text-emerald-300 border-emerald-200 dark:border-emerald-500/25"
                    }`}
                  >
                    {dims.w} × {dims.h} ({ratio ? ratio.toFixed(2) : "?"}:1)
                  </span>
                ) : null}
                {selected ? (
                  <span className="text-ink-faint">{(selected.size_bytes / 1024).toFixed(0)} KB</span>
                ) : null}
              </div>
              <div className="flex items-center gap-1.5">
                <button
                  type="button"
                  onClick={() => fileRef.current?.click()}
                  disabled={uploading}
                  className="notion-btn-utility text-xs disabled:opacity-50"
                >
                  {uploading ? <Loader2 className="h-3 w-3 animate-spin" /> : <ImageIcon className="h-3 w-3" />}
                  Replace
                </button>
                <button
                  type="button"
                  onClick={() => onChange("")}
                  className="notion-btn-utility text-xs"
                >
                  <X className="h-3 w-3" /> Remove
                </button>
              </div>
            </div>
            {offRatio ? (
              <p className="text-[11px] text-amber-700 dark:text-amber-300 leading-relaxed">
                This image is not 2:1. Android and desktop push crop it to 2:1 — use 1024 × 512 for a
                clean fit.
              </p>
            ) : null}
          </div>
        ) : (
          <div className="flex flex-col items-center justify-center py-6 text-center gap-2">
            <span className="h-10 w-10 rounded-lg bg-surface border border-hairline flex items-center justify-center">
              <ImageIcon className="h-4 w-4 text-ink-muted" />
            </span>
            <p className="text-xs text-ink-muted">No banner selected. Upload one or reuse from the gallery.</p>
            <div className="flex items-center gap-2">
              <button
                type="button"
                onClick={() => fileRef.current?.click()}
                disabled={uploading}
                className="notion-btn-primary text-xs disabled:opacity-50"
              >
                {uploading ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Plus className="h-3.5 w-3.5" />}
                Upload image
              </button>
              <button
                type="button"
                onClick={() => setPickerOpen((v) => !v)}
                className="notion-btn-utility text-xs"
              >
                <ImageIcon className="h-3.5 w-3.5" /> Gallery ({items.length})
              </button>
            </div>
          </div>
        )}

        <input
          ref={fileRef}
          type="file"
          accept="image/png,image/jpeg,image/webp"
          className="hidden"
          onChange={(e) => {
            const f = e.target.files?.[0];
            if (f) handleUpload(f);
          }}
        />

        <div className="flex items-center justify-between gap-2 border-t border-hairline pt-2">
          <button
            type="button"
            onClick={() => setPickerOpen((v) => !v)}
            className="text-[11px] font-medium text-ink-secondary hover:text-ink inline-flex items-center gap-1"
          >
            {pickerOpen ? <ChevronDown className="h-3 w-3" /> : <ChevronRight className="h-3 w-3" />}
            {pickerOpen ? "Hide gallery" : `Choose from gallery (${items.length})`}
          </button>
          <button
            type="button"
            onClick={() => fileRef.current?.click()}
            disabled={uploading}
            className="text-[11px] font-medium text-primary hover:underline disabled:opacity-50"
          >
            + Add new
          </button>
        </div>

        {pickerOpen ? (
          <div>
            {loading ? (
              <div className="grid grid-cols-3 sm:grid-cols-4 gap-2">
                {[0, 1, 2, 3].map((i) => (
                  <Skeleton key={i} className="aspect-[2/1] w-full rounded-md" />
                ))}
              </div>
            ) : items.length === 0 ? (
              <p className="text-[11px] text-ink-faint py-2">
                The gallery is empty. Upload a banner and it will appear here for future campaigns.
              </p>
            ) : (
              <div className="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-4 gap-2">
                {items.map((item) => {
                  const active = item.url === value;
                  return (
                    <div key={item.id} className="group relative">
                      <button
                        type="button"
                        onClick={() => {
                          onChange(item.url);
                          if (item.width && item.height) setDims({ w: item.width, h: item.height });
                        }}
                        className={`w-full rounded-md overflow-hidden border-2 transition-colors ${
                          active ? "border-primary" : "border-transparent hover:border-hairline"
                        }`}
                        title={`${item.filename}${item.width ? ` · ${item.width}×${item.height}` : ""}`}
                      >
                        {/* eslint-disable-next-line @next/next/no-img-element */}
                        <img
                          src={item.url}
                          alt={item.filename}
                          className="aspect-[2/1] w-full object-cover bg-canvas-soft"
                          loading="lazy"
                        />
                        {active ? (
                          <span className="absolute top-1 left-1 h-4 w-4 rounded-full bg-primary text-on-primary flex items-center justify-center">
                            <Check className="h-2.5 w-2.5" />
                          </span>
                        ) : null}
                      </button>
                      <button
                        type="button"
                        onClick={() => handleDelete(item)}
                        disabled={deletingId === item.id}
                        className="absolute top-1 right-1 h-5 w-5 rounded-md bg-black/55 text-white opacity-0 group-hover:opacity-100 transition-opacity flex items-center justify-center disabled:opacity-50"
                        title="Delete image"
                      >
                        {deletingId === item.id ? (
                          <Loader2 className="h-3 w-3 animate-spin" />
                        ) : (
                          <Trash2 className="h-3 w-3" />
                        )}
                      </button>
                    </div>
                  );
                })}
              </div>
            )}
          </div>
        ) : null}
      </div>

      <div className="rounded-lg border border-hairline overflow-hidden">
        <div className="px-3 py-2 bg-canvas-soft/40 flex items-center gap-1.5">
          <ImageIcon className="h-3.5 w-3.5 text-ink-muted" />
          <span className="text-[11px] font-semibold text-ink-secondary">Recommended dimensions</span>
        </div>
        <table className="w-full text-[11px]">
          <tbody>
            {IMAGE_SPECS.map((s) => (
              <tr key={s.platform} className="border-t border-hairline">
                <td className="px-3 py-1.5 text-ink-secondary">{s.platform}</td>
                <td className="px-3 py-1.5 text-ink font-medium tabular-nums whitespace-nowrap">{s.size}</td>
                <td className="px-3 py-1.5 text-ink-muted whitespace-nowrap">{s.ratio}</td>
                <td className="px-3 py-1.5 text-ink-faint">{s.note}</td>
              </tr>
            ))}
          </tbody>
        </table>
        <p className="px-3 py-2 text-[11px] text-ink-muted leading-relaxed border-t border-hairline bg-canvas-soft/20">
          Use one 2:1 image (1024 × 512 px) for every platform. iPhone/iPad Safari does not render a
          large banner, so keep the title and body meaningful on their own. Keep files under 300 KB for
          fast delivery.
        </p>
      </div>
    </div>
  );
}


// ---------------------------------------------------------------------------
// Push / inbox preview
// ---------------------------------------------------------------------------

function MessagePreview({ draft }: { draft: Draft }) {
  const title = draft.title || "Your notification title";
  const body = draft.body || "Your message body will appear here.";
  return (
    <div className="space-y-4">
      {/* Lock-screen push */}
      <div>
        <p className="notion-eyebrow text-ink-faint mb-2 flex items-center gap-1.5">
          <Smartphone className="h-3 w-3" /> Push preview
        </p>
        <div className="rounded-xl bg-gradient-to-br from-slate-800 to-slate-900 p-3 shadow-inner">
          <div className="flex items-start gap-2.5 rounded-lg bg-white/95 dark:bg-slate-800/95 p-3 shadow">
            <div className="h-8 w-8 rounded-lg bg-primary/15 text-primary flex items-center justify-center shrink-0">
              <Megaphone className="h-4 w-4" />
            </div>
            <div className="min-w-0 flex-1">
              <div className="flex items-center justify-between gap-2">
                <span className="text-[11px] font-semibold text-slate-500 dark:text-slate-300">PaperGrade AI</span>
                <span className="text-[10px] text-slate-400">now</span>
              </div>
              <p className="text-[13px] font-semibold text-slate-900 dark:text-white leading-snug truncate">
                {title}
              </p>
              <p className="text-[12px] text-slate-600 dark:text-slate-300 leading-snug line-clamp-2">{body}</p>
            </div>
          </div>
        </div>
      </div>

      {/* In-app inbox row */}
      <div>
        <p className="notion-eyebrow text-ink-faint mb-2 flex items-center gap-1.5">
          <Inbox className="h-3 w-3" /> In-app inbox row
        </p>
        <div className="notion-card p-3 flex items-start gap-3">
          <span className="mt-1 h-2 w-2 rounded-full bg-primary shrink-0" />
          <div className="min-w-0 flex-1">
            <p className="text-sm font-semibold text-ink leading-snug">{title}</p>
            <p className="text-xs text-ink-muted leading-relaxed line-clamp-3 mt-0.5">{body}</p>
            <div className="flex items-center gap-3 mt-2 text-[11px] text-ink-faint">
              {draft.link_url ? (
                <span className="inline-flex items-center gap-1 text-primary">
                  <Link2 className="h-3 w-3" /> {draft.link_url}
                </span>
              ) : null}
              <span>Just now</span>
            </div>
          </div>
        </div>
      </div>

      {draft.image_url ? (
        <div>
          <p className="notion-eyebrow text-ink-faint mb-2 flex items-center gap-1.5">
            <ImageIcon className="h-3 w-3" /> Attached image
          </p>
          {/* eslint-disable-next-line @next/next/no-img-element */}
          <img
            src={draft.image_url}
            alt="Campaign attachment preview"
            className="w-full rounded-lg border border-hairline object-cover max-h-48"
          />
        </div>
      ) : null}
    </div>
  );
}

// ---------------------------------------------------------------------------
// Audience panel
// ---------------------------------------------------------------------------

type PreviewResult = {
  count: number;
  with_push: number;
  in_app_only: number;
  by_role: Record<string, number>;
  sample: { user_id: string; name: string; role: string; branch_id: string | null }[];
};

function AudiencePicker({
  audience,
  setAudience,
  branches,
  batches,
}: {
  audience: Audience;
  setAudience: (a: Audience) => void;
  branches: BranchRow[];
  batches: BatchRow[];
}) {
  const toggleRole = (role: string) => {
    const has = audience.roles.includes(role);
    setAudience({
      ...audience,
      roles: has ? audience.roles.filter((r) => r !== role) : [...audience.roles, role],
    });
  };
  const toggleBranch = (id: string) => {
    const has = audience.branch_ids.includes(id);
    const branch_ids = has
      ? audience.branch_ids.filter((b) => b !== id)
      : [...audience.branch_ids, id];
    // Drop batch selections that no longer belong to a selected branch.
    const allowed = new Set(
      batches.filter((b) => branch_ids.length === 0 || branch_ids.includes(b.branch_id)).map((b) => b.id)
    );
    setAudience({
      ...audience,
      branch_ids,
      batch_ids: audience.batch_ids.filter((b) => allowed.has(b)),
    });
  };
  const toggleBatch = (id: string) => {
    const has = audience.batch_ids.includes(id);
    setAudience({
      ...audience,
      batch_ids: has ? audience.batch_ids.filter((b) => b !== id) : [...audience.batch_ids, id],
    });
  };

  const visibleBatches = useMemo(
    () =>
      batches.filter(
        (b) => audience.branch_ids.length === 0 || audience.branch_ids.includes(b.branch_id)
      ),
    [batches, audience.branch_ids]
  );

  return (
    <div className="space-y-5">
      <div>
        <FieldLabel>Roles</FieldLabel>
        <div className="flex flex-wrap gap-2">
          {ROLE_OPTIONS.map((r) => (
            <Checkbox
              key={r.value}
              checked={audience.roles.includes(r.value)}
              onChange={() => toggleRole(r.value)}
              label={r.label}
            />
          ))}
        </div>
      </div>

      <div>
        <FieldLabel hint="Leave empty for all branches">Branches</FieldLabel>
        {branches.length === 0 ? (
          <p className="text-xs text-ink-faint">No branches available.</p>
        ) : (
          <div className="flex flex-wrap gap-2 max-h-32 overflow-y-auto">
            {branches.map((b) => (
              <Checkbox
                key={b.id}
                checked={audience.branch_ids.includes(b.id)}
                onChange={() => toggleBranch(b.id)}
                label={b.name}
              />
            ))}
          </div>
        )}
      </div>

      <div>
        <FieldLabel hint="Optional — narrow to specific batches">Batches</FieldLabel>
        {visibleBatches.length === 0 ? (
          <p className="text-xs text-ink-faint">No batches in the selected branches.</p>
        ) : (
          <div className="flex flex-wrap gap-2 max-h-40 overflow-y-auto">
            {visibleBatches.map((b) => (
              <Checkbox
                key={b.id}
                checked={audience.batch_ids.includes(b.id)}
                onChange={() => toggleBatch(b.id)}
                label={b.name}
              />
            ))}
          </div>
        )}
      </div>

      {audience.roles.includes("STUDENT") && (
        <div>
          <FieldLabel hint="Dynamic student eligibility filter">Student condition</FieldLabel>
          <AppleSelect
            className="w-full"
            value={audience.condition || "ALL"}
            onChange={(val) =>
              setAudience({
                ...audience,
                condition: val,
              })
            }
            options={[
              { value: "ALL", label: "All claimed students" },
              {
                value: "MISSING_PARENT_PHONE",
                label: "Missing parent phone (portal & edit enabled)",
              },
              {
                value: "PARENT_NOT_LINKED",
                label: "Parent phone saved, parent not linked yet",
              },
            ]}
          />
        </div>
      )}
    </div>
  );
}

// ---------------------------------------------------------------------------
// Main page
// ---------------------------------------------------------------------------

export default function CampaignsPage() {
  const { setTrail } = useBreadcrumbs();
  const { toast: toastApi } = useToast();

  // Local adapter so call sites can stay `toast(message, "error" | "success")`.
  const toast = useCallback(
    (message: string, level: "success" | "error" = "success") => {
      if (level === "error") toastApi.error(message);
      else toastApi.success(message);
    },
    [toastApi]
  );

  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [campaigns, setCampaigns] = useState<Campaign[]>([]);
  const [counts, setCounts] = useState<Record<string, number>>({});
  const [quietHours, setQuietHours] = useState(false);
  const [nextSendable, setNextSendable] = useState<string | null>(null);

  const [branches, setBranches] = useState<BranchRow[]>([]);
  const [batches, setBatches] = useState<BatchRow[]>([]);

  const [composerOpen, setComposerOpen] = useState(false);
  const [draft, setDraft] = useState<Draft>(emptyDraft());
  const [step, setStep] = useState<0 | 1 | 2>(0);
  const [preview, setPreview] = useState<PreviewResult | null>(null);
  const [previewing, setPreviewing] = useState(false);
  const [saving, setSaving] = useState(false);
  const [actionBusy, setActionBusy] = useState<string | null>(null);

  const [detail, setDetail] = useState<Campaign | null>(null);
  const [funnel, setFunnel] = useState<Funnel | null>(null);
  const [recipients, setRecipients] = useState<Recipient[]>([]);
  const [recipientTotal, setRecipientTotal] = useState(0);
  const [recipientFilter, setRecipientFilter] = useState("");
  const [loadingDetail, setLoadingDetail] = useState(false);

  useEffect(() => {
    setTrail({ group: "Workspace", segments: [{ label: "Notification Campaigns" }] });
  }, [setTrail]);

  // ---- data loading ------------------------------------------------------

  const loadCampaigns = useCallback(
    async (spinner = false) => {
      if (spinner) setRefreshing(true);
      try {
        const data = await apiFetch<{
          campaigns: Campaign[];
          counts: Record<string, number>;
          quiet_hours: boolean;
          next_sendable: string | null;
        }>("/api/campaigns");
        setCampaigns(data.campaigns || []);
        setCounts(data.counts || {});
        setQuietHours(!!data.quiet_hours);
        setNextSendable(data.next_sendable);
      } catch (err) {
        toast(parseErrorDetail(err, "Could not load campaigns"), "error");
      } finally {
        setLoading(false);
        setRefreshing(false);
      }
    },
    [toast]
  );

  const loadTaxonomy = useCallback(async () => {
    try {
      const [br, bt] = await Promise.all([
        apiFetch<BranchRow[]>("/api/tenancy/branches").catch(() => []),
        apiFetch<BatchRow[]>("/api/tenancy/batches").catch(() => []),
      ]);
      setBranches(Array.isArray(br) ? br : []);
      setBatches(Array.isArray(bt) ? bt : []);
    } catch {
      /* non-fatal — audience defaults to all */
    }
  }, []);

  useEffect(() => {
    loadCampaigns();
    loadTaxonomy();
  }, [loadCampaigns, loadTaxonomy]);

  // ---- composer ----------------------------------------------------------

  const openNew = () => {
    setDraft(emptyDraft());
    setPreview(null);
    setStep(0);
    setComposerOpen(true);
    setDetail(null);
  };

  const openExisting = (campaign: Campaign) => {
    setDraft({
      id: campaign.id,
      name: campaign.name,
      category: campaign.category,
      surface: campaign.surface || "STANDARD",
      dismiss_policy: campaign.dismiss_policy || "PERMANENT",
      action_type: campaign.action_type || "LINK",
      banner_priority: campaign.banner_priority ?? 40,
      banner_ends_at: toLocalDatetimeInput(campaign.banner_ends_at),
      title: campaign.title,
      body: campaign.body,
      image_url: campaign.image_url || "",
      link_url: campaign.link_url || "",
      audience: {
        roles: campaign.audience?.roles?.length ? campaign.audience.roles : ["STUDENT"],
        branch_ids: campaign.audience?.branch_ids || [],
        batch_ids: campaign.audience?.batch_ids || [],
        condition: campaign.audience?.condition || "ALL",
      },
      schedule_at: toLocalDatetimeInput(campaign.schedule_at),
    });
    setPreview(null);
    setStep(0);
    setComposerOpen(true);
    setDetail(null);
  };

  const buildPayload = () => ({
    name: draft.name.trim() || "Untitled campaign",
    category: draft.category,
    surface: draft.surface,
    dismiss_policy: draft.dismiss_policy,
    action_type: draft.action_type,
    banner_priority: draft.banner_priority,
    banner_ends_at: draft.banner_ends_at
      ? new Date(draft.banner_ends_at).toISOString()
      : "",
    title: draft.title.trim(),
    body: draft.body.trim(),
    image_url: draft.image_url.trim() || null,
    link_url: draft.link_url.trim() || null,
    audience: draft.audience,
    schedule_at: draft.schedule_at ? new Date(draft.schedule_at).toISOString() : null,
  });

  const ensureSaved = async (): Promise<string> => {
    const payload = buildPayload();
    if (!draft.id) {
      const created = await apiFetch<Campaign>("/api/campaigns", {
        method: "POST",
        body: JSON.stringify(payload),
      });
      setDraft((d) => ({ ...d, id: created.id }));
      return created.id;
    }
    await apiFetch<Campaign>(`/api/campaigns/${draft.id}`, {
      method: "PATCH",
      body: JSON.stringify(payload),
    });
    return draft.id;
  };

  const handlePreview = async () => {
    setPreviewing(true);
    try {
      const id = await ensureSaved();
      const result = await apiFetch<PreviewResult>(`/api/campaigns/${id}/preview-audience`, {
        method: "POST",
        body: JSON.stringify({ audience: draft.audience }),
      });
      setPreview(result);
      await loadCampaigns();
    } catch (err) {
      toast(parseErrorDetail(err, "Could not preview audience"), "error");
    } finally {
      setPreviewing(false);
    }
  };

  const saveDraft = async () => {
    setSaving(true);
    try {
      await ensureSaved();
      toast("Draft saved", "success");
      await loadCampaigns();
    } catch (err) {
      toast(parseErrorDetail(err, "Could not save draft"), "error");
    } finally {
      setSaving(false);
    }
  };

  const validateContent = (): boolean => {
    if (!draft.title.trim()) {
      toast("Add a title before sending", "error");
      return false;
    }
    if (!draft.body.trim()) {
      toast("Add a message body before sending", "error");
      return false;
    }
    if (draft.link_url.trim() && !draft.link_url.trim().startsWith("/")) {
      toast("Deep links must start with '/'", "error");
      return false;
    }
    return true;
  };

  const sendTest = async () => {
    setActionBusy("test");
    try {
      const id = await ensureSaved();
      await apiFetch(`/api/campaigns/${id}/test-send`, { method: "POST" });
    } catch (err) {
      toast(parseErrorDetail(err, "Test send failed"), "error");
    } finally {
      setActionBusy(null);
    }
  };

  const sendNow = async () => {
    if (!validateContent()) return;
    setActionBusy("send");
    try {
      const id = await ensureSaved();
      await apiFetch(`/api/campaigns/${id}/send-now`, { method: "POST" });
      toast(
        quietHours
          ? "Queued — quiet hours active, delivery starts at 07:30 IST"
          : "Campaign queued for delivery",
        "success"
      );
      setComposerOpen(false);
      await loadCampaigns();
      await openDetailById(id);
    } catch (err) {
      toast(parseErrorDetail(err, "Could not send campaign"), "error");
    } finally {
      setActionBusy(null);
    }
  };

  const schedule = async () => {
    if (!validateContent()) return;
    if (!draft.schedule_at) {
      toast("Pick a send time first", "error");
      return;
    }
    setActionBusy("schedule");
    try {
      const id = await ensureSaved();
      await apiFetch(`/api/campaigns/${id}/schedule`, { method: "POST" });
      toast("Campaign scheduled", "success");
      setComposerOpen(false);
      await loadCampaigns();
      await openDetailById(id);
    } catch (err) {
      toast(parseErrorDetail(err, "Could not schedule campaign"), "error");
    } finally {
      setActionBusy(null);
    }
  };

  // ---- detail ------------------------------------------------------------

  const loadDetail = useCallback(
    async (id: string, statusFilter = recipientFilter) => {
      setLoadingDetail(true);
      try {
        const [full, rec] = await Promise.all([
          apiFetch<Campaign & { stats: Funnel }>(`/api/campaigns/${id}`),
          apiFetch<{ total: number; recipients: Recipient[] }>(
            `/api/campaigns/${id}/recipients${statusFilter ? `?status=${statusFilter}` : ""}`
          ),
        ]);
        setDetail(full);
        setFunnel(full.stats);
        setRecipients(rec.recipients || []);
        setRecipientTotal(rec.total || 0);
      } catch (err) {
        toast(parseErrorDetail(err, "Could not load campaign"), "error");
      } finally {
        setLoadingDetail(false);
      }
    },
    [recipientFilter, toast]
  );

  async function openDetailById(id: string) {
    const found = campaigns.find((c) => c.id === id);
    if (found) setDetail(found);
    setRecipientFilter("");
    await loadDetail(id, "");
  }

  const lifecycleAction = async (id: string, action: string) => {
    setActionBusy(action);
    try {
      await apiFetch(`/api/campaigns/${id}/${action}`, { method: "POST" });
      toast(`Campaign ${action}ed`, "success");
      await loadCampaigns();
      await loadDetail(id);
    } catch (err) {
      toast(parseErrorDetail(err, `Could not ${action} campaign`), "error");
    } finally {
      setActionBusy(null);
    }
  };

  const deleteCampaign = async (id: string) => {
    setActionBusy("delete");
    try {
      await apiFetch(`/api/campaigns/${id}`, { method: "DELETE" });
      toast("Campaign deleted", "success");
      setDetail(null);
      await loadCampaigns();
    } catch (err) {
      toast(parseErrorDetail(err, "Could not delete campaign"), "error");
    } finally {
      setActionBusy(null);
    }
  };

  const totalSent = useMemo(
    () => campaigns.reduce((sum, c) => sum + (c.sent_count || 0), 0),
    [campaigns]
  );

  // ---- render ------------------------------------------------------------

  return (
    <div className="max-w-6xl mx-auto space-y-6 pb-16">
      <header className="flex flex-col sm:flex-row sm:items-end justify-between gap-3">
        <div className="space-y-1 min-w-0">
          <p className="notion-eyebrow text-ink-muted">Root Admin · Communication</p>
          <h1 className="notion-heading-2 text-2xl sm:text-[26px] text-ink flex items-center gap-2">
            <Megaphone className="h-6 w-6 text-primary shrink-0" /> Notification Campaigns
          </h1>
          <p className="text-xs sm:text-sm text-ink-muted leading-relaxed max-w-2xl">
            Compose a targeted push + in-app broadcast, preview exactly who will receive it, then
            send with frequency caps, quiet hours and duplicate suppression enforced automatically.
          </p>
        </div>
        <div className="flex items-center gap-2 shrink-0">
          <button
            type="button"
            onClick={() => loadCampaigns(true)}
            disabled={refreshing}
            className="notion-btn-utility justify-center disabled:opacity-50"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${refreshing ? "animate-spin" : ""}`} />
            <span>Refresh</span>
          </button>
          <button type="button" onClick={openNew} className="notion-btn-primary justify-center">
            <Plus className="h-4 w-4" />
            <span>New Campaign</span>
          </button>
        </div>
      </header>

      {quietHours ? (
        <div className="notion-card p-3 flex items-start gap-2.5 border-amber-200 dark:border-amber-500/25 bg-amber-50/60 dark:bg-amber-500/5">
          <Clock className="h-4 w-4 text-amber-600 dark:text-amber-400 mt-0.5 shrink-0" />
          <p className="text-xs text-amber-800 dark:text-amber-200 leading-relaxed">
            <span className="font-semibold">Quiet hours are active.</span> Broadcasts are deferred
            automatically. The next send window opens {fmtDate(nextSendable)}.
          </p>
        </div>
      ) : null}

      {/* Summary strip */}
      <section className="grid grid-cols-2 lg:grid-cols-4 gap-3">
        {[
          { label: "Total campaigns", value: campaigns.length, icon: Megaphone },
          { label: "Scheduled", value: (counts.SCHEDULED || 0) + (counts.SENDING || 0), icon: CalendarClock },
          { label: "Sent", value: counts.SENT || 0, icon: MailCheck },
          { label: "Notifications delivered", value: totalSent, icon: Bell },
        ].map((s) => (
          <div key={s.label} className="notion-card p-3.5 flex flex-col justify-between min-h-[92px]">
            <div className="flex items-center justify-between gap-2">
              <span className="text-xs font-medium text-ink-muted truncate">{s.label}</span>
              <span className="h-6 w-6 rounded-md bg-canvas-soft border border-hairline flex items-center justify-center shrink-0">
                <s.icon className="h-3.5 w-3.5 text-ink-secondary" />
              </span>
            </div>
            <div className="mt-2 text-[22px] font-bold text-ink tabular-nums">
              {loading ? <Skeleton className="h-6 w-10 rounded-md" /> : s.value}
            </div>
          </div>
        ))}
      </section>

      {/* Detail view takes precedence over list when open */}
      {detail ? (
        <CampaignDetail
          campaign={detail}
          funnel={funnel}
          recipients={recipients}
          recipientTotal={recipientTotal}
          recipientFilter={recipientFilter}
          loading={loadingDetail}
          actionBusy={actionBusy}
          onFilter={(status) => {
            setRecipientFilter(status);
            loadDetail(detail.id, status);
          }}
          onClose={() => setDetail(null)}
          onEdit={() => openExisting(detail)}
          onAction={(action) => lifecycleAction(detail.id, action)}
          onDelete={() => deleteCampaign(detail.id)}
        />
      ) : composerOpen ? (
        <Composer
          draft={draft}
          setDraft={setDraft}
          step={step}
          setStep={setStep}
          preview={preview}
          previewing={previewing}
          branches={branches}
          batches={batches}
          saving={saving}
          actionBusy={actionBusy}
          quietHours={quietHours}
          nextSendable={nextSendable}
          onPreview={handlePreview}
          onSaveDraft={saveDraft}
          onTestSend={sendTest}
          onSendNow={sendNow}
          onSchedule={schedule}
          onCancel={() => {
            setComposerOpen(false);
            setPreview(null);
          }}
          isPersisted={!!draft.id}
        />
      ) : (
        <CampaignList
          campaigns={campaigns}
          loading={loading}
          onOpen={openDetailById}
          onCreate={openNew}
        />
      )}

      {!detail && !composerOpen && <LiveStudentBannersSection branches={branches} />}
    </div>
  );
}

type LiveBannerAuditRow = {
  banner_id: string;
  campaign_id: string;
  campaign_name: string;
  dismiss_policy: string;
  action_type: string;
  banner_ends_at: string | null;
  priority: number;
  title: string;
  message: string;
  student_id: string;
  student_name: string;
  roll_number: string;
  user_id: string;
  institute_id: string;
  institute_name: string;
  branch_id: string;
  branch_name: string;
  batch_id: string;
  batch_name: string;
  status: "PENDING" | "SEEN" | "SNOOZED" | "DISMISSED" | "COMPLETED" | string;
  seen_at: string | null;
  clicked_at: string | null;
  completed_at: string | null;
  last_dismissed_at: string | null;
  dismiss_count: number;
  dismissed: boolean;
  link_url: string | null;
  created_at: string | null;
};

type LiveBannerBranchSummary = {
  branch_id: string;
  branch_name: string;
  institute_name: string;
  targeted: number;
  seen: number;
  snoozed: number;
  dismissed: number;
  completed: number;
  pending: number;
};

function LiveStudentBannersSection({ branches }: { branches: BranchRow[] }) {
  const sectionRef = useRef<HTMLElement | null>(null);
  const [branchFilter, setBranchFilter] = useState("");
  const [statusFilter, setStatusFilter] = useState("");
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(25);

  const { data, isLoading, isFetching, refetch } = useQuery<{
    total: number;
    active_campaigns: number;
    targeted_count: number;
    seen_count: number;
    snoozed_count: number;
    dismissed_count: number;
    completed_count: number;
    pending_count: number;
    by_branch: LiveBannerBranchSummary[];
    banners: LiveBannerAuditRow[];
  }>({
    queryKey: ["live-student-banners", branchFilter, statusFilter, page, pageSize],
    queryFn: async () => {
      const qs = new URLSearchParams();
      if (branchFilter) qs.set("branch_id", branchFilter);
      if (statusFilter) qs.set("status", statusFilter);
      qs.set("limit", String(pageSize));
      qs.set("offset", String((page - 1) * pageSize));
      return apiFetch(`/api/campaigns/live-student-banners?${qs.toString()}`);
    },
    placeholderData: keepPreviousData,
    staleTime: 30_000,
  });

  const rows = data?.banners || [];
  const byBranch = data?.by_branch || [];
  const counts = {
    total: data?.total || 0,
    active_campaigns: data?.active_campaigns || 0,
    targeted_count: data?.targeted_count || 0,
    seen_count: data?.seen_count || 0,
    snoozed_count: data?.snoozed_count || 0,
    dismissed_count: data?.dismissed_count || 0,
    completed_count: data?.completed_count || 0,
    pending_count: data?.pending_count || 0,
  };
  const loading = isLoading;

  const totalPages = Math.max(1, Math.ceil(counts.total / pageSize));
  const startIdx = counts.total === 0 ? 0 : (page - 1) * pageSize + 1;
  const endIdx = Math.min(counts.total, page * pageSize);

  const goToPage = (nextPage: number) => {
    setPage(nextPage);
    sectionRef.current?.scrollIntoView({ behavior: "smooth", block: "start" });
  };

  return (
    <section ref={sectionRef} className="notion-card p-4 sm:p-5 space-y-4 scroll-mt-20">
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
        <div>
          <h2 className="text-sm font-semibold text-ink">
            Active Banner Campaigns Telemetry ({counts.active_campaigns})
          </h2>
          <p className="text-xs text-ink-muted mt-0.5">
            Live impression, snooze, dismissal, and completion metrics for active app-open banner campaigns.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2 text-xs">
          <AppleSelect
            size="sm"
            value={branchFilter}
            onChange={(val) => {
              setBranchFilter(val);
              setPage(1);
            }}
            aria-label="Filter by branch"
            options={[
              { value: "", label: "All Branches" },
              ...branches.map((b) => ({ value: b.id, label: b.name })),
            ]}
          />
          <AppleSelect
            size="sm"
            value={statusFilter}
            onChange={(val) => {
              setStatusFilter(val);
              setPage(1);
            }}
            aria-label="Filter by status"
            options={[
              { value: "", label: `All Statuses (${counts.targeted_count})` },
              { value: "PENDING", label: `Pending (${counts.pending_count})` },
              { value: "SEEN", label: `Seen (${counts.seen_count})` },
              { value: "SNOOZED", label: `Snoozed (${counts.snoozed_count})` },
              { value: "DISMISSED", label: `Dismissed (${counts.dismissed_count})` },
              { value: "COMPLETED", label: `Completed (${counts.completed_count})` },
            ]}
          />
          <button
            type="button"
            onClick={() => refetch()}
            disabled={isFetching}
            className="notion-btn-utility h-8 px-2.5 text-xs"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${isFetching ? "animate-spin" : ""}`} />
          </button>
        </div>
      </div>

      {byBranch.length > 0 && (
        <div className="grid grid-cols-1 sm:grid-cols-3 gap-2.5">
          {byBranch.map((b) => (
            <div key={b.branch_id} className="rounded-lg border border-hairline bg-canvas-soft/50 p-3 text-xs space-y-1">
              <div className="font-semibold text-ink truncate">
                {b.institute_name} · {b.branch_name}
              </div>
              <div className="flex flex-wrap gap-x-2.5 gap-y-1 text-[11px] text-ink-muted tabular-nums">
                <span>Targeted: <strong className="text-ink">{b.targeted}</strong></span>
                <span>Seen: <strong className="text-ink">{b.seen}</strong></span>
                <span>Snoozed: <strong className="text-ink">{b.snoozed}</strong></span>
                <span>Dismissed: <strong className="text-ink">{b.dismissed}</strong></span>
                <span>Completed: <strong className="text-emerald-600 dark:text-emerald-400">{b.completed}</strong></span>
              </div>
            </div>
          ))}
        </div>
      )}

      {loading ? (
        <div className="space-y-2">
          {[0, 1, 2].map((i) => (
            <Skeleton key={i} className="h-14 w-full rounded-lg" />
          ))}
        </div>
      ) : rows.length === 0 ? (
        <div className="text-xs text-ink-muted py-6 text-center">
          No active banner campaign recipients match the selected filters.
        </div>
      ) : (
        <div className="overflow-x-auto rounded-lg border border-hairline">
          <table className="w-full text-left text-xs">
            <thead className="bg-canvas-soft text-[11px] text-ink-muted border-b border-hairline">
              <tr>
                <th className="py-2 px-3 font-medium">Student</th>
                <th className="py-2 px-3 font-medium">Branch / Batch</th>
                <th className="py-2 px-3 font-medium">Campaign &amp; Policy</th>
                <th className="py-2 px-3 font-medium">Banner</th>
                <th className="py-2 px-3 font-medium">Status</th>
                <th className="py-2 px-3 font-medium">Seen / Dismissed</th>
                <th className="py-2 px-3 font-medium">Expires</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-hairline">
              {rows.map((r) => (
                <tr key={`${r.banner_id}-${r.user_id}`} className="hover:bg-canvas-soft/40 align-top">
                  <td className="py-2.5 px-3 whitespace-nowrap">
                    <div className="font-medium text-ink">{r.student_name}</div>
                    <div className="text-[11px] font-mono text-ink-muted">{r.roll_number}</div>
                  </td>
                  <td className="py-2.5 px-3 whitespace-nowrap">
                    <div className="text-ink">{r.branch_name}</div>
                    <div className="text-[11px] text-ink-muted">{r.batch_name} · {r.institute_name}</div>
                  </td>
                  <td className="py-2.5 px-3 whitespace-nowrap">
                    <div className="font-medium text-ink truncate max-w-[160px]">{r.campaign_name}</div>
                    <div className="text-[10px] font-mono text-ink-muted mt-0.5">
                      {r.dismiss_policy} · {r.action_type}
                    </div>
                  </td>
                  <td className="py-2.5 px-3 max-w-xs">
                    <div className="font-medium text-ink">{r.title}</div>
                    <div className="text-[11px] text-ink-muted line-clamp-2">{r.message}</div>
                  </td>
                  <td className="py-2.5 px-3 whitespace-nowrap">
                    <span
                      className={`inline-flex items-center px-2 py-0.5 rounded-full text-[10px] font-medium border ${
                        r.status === "COMPLETED"
                          ? "bg-emerald-500/10 text-emerald-600 border-emerald-500/25"
                          : r.status === "DISMISSED"
                          ? "bg-canvas-soft text-ink-muted border-hairline"
                          : r.status === "SNOOZED"
                          ? "bg-amber-500/10 text-amber-600 border-amber-500/25"
                          : r.status === "SEEN"
                          ? "bg-blue-500/10 text-blue-600 border-blue-500/25"
                          : "bg-canvas-soft text-ink border-hairline"
                      }`}
                    >
                      {r.status}
                    </span>
                    {r.dismiss_count > 0 && (
                      <div className="text-[10px] text-ink-muted mt-1 tabular-nums">
                        {r.dismiss_count}× dismissed
                      </div>
                    )}
                  </td>
                  <td className="py-2.5 px-3 whitespace-nowrap text-[11px] text-ink-muted tabular-nums">
                    <div>Seen: {r.seen_at ? fmtDate(r.seen_at) : "—"}</div>
                    <div>Last off: {r.last_dismissed_at ? fmtDate(r.last_dismissed_at) : "—"}</div>
                  </td>
                  <td className="py-2.5 px-3 whitespace-nowrap text-[11px] text-ink-muted tabular-nums">
                    {r.banner_ends_at ? fmtDate(r.banner_ends_at) : "No expiry"}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {counts.total > 0 && (
        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2 pt-1 text-xs text-ink-muted">
          <div className="flex items-center gap-2 tabular-nums">
            <span>
              Showing <strong className="text-ink">{startIdx}–{endIdx}</strong> of{" "}
              <strong className="text-ink">{counts.total}</strong>
            </span>
            <AppleSelect
              size="sm"
              value={String(pageSize)}
              onChange={(val) => {
                setPageSize(Number(val));
                setPage(1);
              }}
              aria-label="Rows per page"
              options={[
                { value: "10", label: "10 / page" },
                { value: "25", label: "25 / page" },
                { value: "50", label: "50 / page" },
                { value: "100", label: "100 / page" },
              ]}
            />
          </div>
          <div className="flex items-center gap-1.5 tabular-nums">
            <button
              type="button"
              onClick={() => goToPage(Math.max(1, page - 1))}
              disabled={page <= 1 || isFetching}
              className="notion-btn-utility h-7 px-2 text-xs disabled:opacity-40 inline-flex items-center gap-1"
            >
              <ChevronLeft className="h-3.5 w-3.5" />
              Prev
            </button>
            <span className="px-2 text-ink">
              Page {page} of {totalPages}
            </span>
            <button
              type="button"
              onClick={() => goToPage(Math.min(totalPages, page + 1))}
              disabled={page >= totalPages || isFetching}
              className="notion-btn-utility h-7 px-2 text-xs disabled:opacity-40 inline-flex items-center gap-1"
            >
              Next
              <ChevronRight className="h-3.5 w-3.5" />
            </button>
          </div>
        </div>
      )}
    </section>
  );
}

// ---------------------------------------------------------------------------
// List
// ---------------------------------------------------------------------------

function CampaignList({
  campaigns,
  loading,
  onOpen,
  onCreate,
}: {
  campaigns: Campaign[];
  loading: boolean;
  onOpen: (id: string) => void;
  onCreate: () => void;
}) {
  if (loading) {
    return (
      <div className="space-y-2">
        {[0, 1, 2].map((i) => (
          <Skeleton key={i} className="h-20 w-full rounded-xl" />
        ))}
      </div>
    );
  }

  if (campaigns.length === 0) {
    return (
      <div className="notion-card p-10 flex flex-col items-center text-center gap-3">
        <span className="h-12 w-12 rounded-full bg-canvas-soft border border-hairline flex items-center justify-center">
          <Megaphone className="h-5 w-5 text-ink-muted" />
        </span>
        <div className="space-y-1">
          <p className="text-sm font-semibold text-ink">No campaigns yet</p>
          <p className="text-xs text-ink-muted max-w-sm">
            Build your first broadcast: pick an audience, write the message, preview who gets it,
            then send.
          </p>
        </div>
        <button type="button" onClick={onCreate} className="notion-btn-primary mt-1">
          <Plus className="h-4 w-4" /> Create campaign
        </button>
      </div>
    );
  }

  return (
    <div className="notion-card divide-y divide-hairline overflow-hidden">
      {campaigns.map((c) => (
        <button
          key={c.id}
          type="button"
          onClick={() => onOpen(c.id)}
          className="w-full text-left px-4 py-3.5 hover:bg-canvas-soft/60 transition-colors flex items-center gap-3 group"
        >
          <span className="h-9 w-9 rounded-lg bg-canvas-soft border border-hairline flex items-center justify-center shrink-0">
            <Megaphone className="h-4 w-4 text-ink-secondary" />
          </span>
          <div className="min-w-0 flex-1">
            <div className="flex items-center gap-2 flex-wrap">
              <span className="text-sm font-semibold text-ink truncate">{c.name}</span>
              <StatusPill status={c.status} />
              {c.surface && c.surface !== "STANDARD" ? (
                <span className="rounded-full border border-hairline bg-canvas-soft px-2 py-0.5 text-[10px] font-medium text-ink-muted">
                  {c.surface === "BANNER" ? "Banner" : "Banner + push"}
                </span>
              ) : null}
            </div>
            <p className="text-xs text-ink-muted truncate mt-0.5">
              {c.title || "No title yet"}
            </p>
            <div className="flex items-center gap-3 mt-1 text-[11px] text-ink-faint flex-wrap">
              <span className="inline-flex items-center gap-1">
                <Users className="h-3 w-3" /> {c.audience_count ?? "—"} audience
              </span>
              <span className="inline-flex items-center gap-1">
                <Check className="h-3 w-3" /> {c.sent_count} delivered
              </span>
              {c.skipped_count > 0 ? (
                <span className="inline-flex items-center gap-1">
                  <CircleSlash className="h-3 w-3" /> {c.skipped_count} skipped
                </span>
              ) : null}
              <span className="inline-flex items-center gap-1">
                <Clock className="h-3 w-3" />
                {c.status === "SCHEDULED" ? fmtDate(c.schedule_at) : fmtDate(c.created_at)}
              </span>
            </div>
          </div>
          <ChevronRight className="h-4 w-4 text-ink-faint group-hover:text-ink-muted shrink-0" />
        </button>
      ))}
    </div>
  );
}

// ---------------------------------------------------------------------------
// Composer
// ---------------------------------------------------------------------------

function Composer({
  draft,
  setDraft,
  step,
  setStep,
  preview,
  previewing,
  branches,
  batches,
  saving,
  actionBusy,
  quietHours,
  nextSendable,
  onPreview,
  onSaveDraft,
  onTestSend,
  onSendNow,
  onSchedule,
  onCancel,
  isPersisted,
}: {
  draft: Draft;
  setDraft: React.Dispatch<React.SetStateAction<Draft>>;
  step: 0 | 1 | 2;
  setStep: (s: 0 | 1 | 2) => void;
  preview: PreviewResult | null;
  previewing: boolean;
  branches: BranchRow[];
  batches: BatchRow[];
  saving: boolean;
  actionBusy: string | null;
  quietHours: boolean;
  nextSendable: string | null;
  onPreview: () => void;
  onSaveDraft: () => void;
  onTestSend: () => void;
  onSendNow: () => void;
  onSchedule: () => void;
  onCancel: () => void;
  isPersisted: boolean;
}) {
  const steps = ["Audience", "Message", "Review"];

  return (
    <div className="notion-card overflow-hidden">
      <div className="flex items-center justify-between gap-3 px-4 py-3 border-b border-hairline bg-canvas-soft/40">
        <div className="flex items-center gap-1.5 flex-wrap">
          {steps.map((label, i) => {
            const active = i === step;
            const done = i < step;
            return (
              <button
                key={label}
                type="button"
                onClick={() => setStep(i as 0 | 1 | 2)}
                className={`inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full text-xs font-medium transition-colors ${
                  active
                    ? "bg-primary/10 text-primary border border-primary/30"
                    : done
                    ? "text-ink-secondary hover:bg-canvas-soft"
                    : "text-ink-faint hover:text-ink-muted"
                }`}
              >
                <span
                  className={`h-4 w-4 rounded-full flex items-center justify-center text-[10px] ${
                    active ? "bg-primary text-on-primary" : done ? "bg-emerald-500 text-white" : "bg-canvas-soft border border-hairline"
                  }`}
                >
                  {done ? <Check className="h-2.5 w-2.5" /> : i + 1}
                </span>
                {label}
              </button>
            );
          })}
        </div>
        <button
          type="button"
          onClick={onCancel}
          className="h-7 w-7 rounded-md hover:bg-canvas-soft flex items-center justify-center text-ink-muted shrink-0"
          aria-label="Close composer"
        >
          <X className="h-4 w-4" />
        </button>
      </div>

      <div className="grid lg:grid-cols-[1fr_320px] gap-0">
        <div className="p-4 sm:p-5 min-w-0 space-y-5">
          {step === 0 && (
            <>
              <AudiencePicker
                audience={draft.audience}
                setAudience={(audience) => setDraft((d) => ({ ...d, audience }))}
                branches={branches}
                batches={batches}
              />
              <div className="flex flex-col sm:flex-row sm:items-center gap-2 pt-1">
                <button
                  type="button"
                  onClick={onPreview}
                  disabled={previewing}
                  className="notion-btn-utility disabled:opacity-50"
                >
                  {previewing ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Eye className="h-3.5 w-3.5" />}
                  Preview audience
                </button>
                <button type="button" onClick={() => setStep(1)} className="notion-btn-primary">
                  Continue <ChevronRight className="h-4 w-4" />
                </button>
              </div>

              {preview ? (
                <div className="rounded-lg border border-hairline bg-canvas-soft/40 p-3.5 space-y-2">
                  <p className="text-xs font-semibold text-ink flex items-center gap-1.5">
                    <Users className="h-3.5 w-3.5" /> {preview.count} recipients
                  </p>
                  <div className="flex items-center gap-2 flex-wrap text-[11px]">
                    <span className="px-2 py-0.5 rounded-full bg-surface border border-hairline text-ink-secondary">
                      {preview.with_push} with push
                    </span>
                    <span className="px-2 py-0.5 rounded-full bg-surface border border-hairline text-ink-secondary">
                      {preview.in_app_only} in-app only
                    </span>
                    {Object.entries(preview.by_role || {}).map(([role, n]) => (
                      <span key={role} className="px-2 py-0.5 rounded-full bg-surface border border-hairline text-ink-muted">
                        {role}: {n}
                      </span>
                    ))}
                  </div>
                  {preview.sample?.length ? (
                    <div>
                      <p className="text-[11px] text-ink-faint mb-1">Sample recipients</p>
                      <div className="flex flex-wrap gap-1.5">
                        {preview.sample.slice(0, 12).map((s) => (
                          <span
                            key={s.user_id}
                            className="text-[11px] px-2 py-0.5 rounded-md bg-surface border border-hairline text-ink-secondary"
                          >
                            {s.name}
                          </span>
                        ))}
                      </div>
                    </div>
                  ) : null}
                </div>
              ) : null}
            </>
          )}

          {step === 1 && (
            <>
              <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-hairline bg-canvas-soft/40 p-2.5 text-xs">
                <span className="text-ink-muted">Quick preset:</span>
                <button
                  type="button"
                  onClick={() =>
                    setDraft((d) => ({
                      ...d,
                      name: d.name || "Parent Phone Reminder (7-Day)",
                      category: "ONBOARDING",
                      surface: "BANNER",
                      dismiss_policy: "PER_SESSION",
                      action_type: "EDIT_PARENT_PHONE",
                      banner_priority: 75,
                      banner_ends_at: localDatetimePlusDays(7),
                      title: "Add your parent's number",
                      body: "No parent mobile is on file yet. Add it so your parent can sign in to the read-only Parent Portal.",
                      link_url: "/help/parent/parent-sign-in-and-linking",
                      audience: {
                        ...d.audience,
                        roles: ["STUDENT"],
                        condition: "MISSING_PARENT_PHONE",
                      },
                    }))
                  }
                  className="notion-btn-utility h-7 px-2.5 text-xs"
                >
                  Parent Phone Reminder (7-Day)
                </button>
              </div>
              <div className="grid sm:grid-cols-2 gap-3">
                <div>
                  <FieldLabel hint="Internal only">Campaign name</FieldLabel>
                  <input
                    className={inputCls}
                    value={draft.name}
                    maxLength={120}
                    placeholder="e.g. Drive backup launch"
                    onChange={(e) => setDraft((d) => ({ ...d, name: e.target.value }))}
                  />
                </div>
                <div>
                  <FieldLabel>Category</FieldLabel>
                  <AppleSelect
                    className="w-full"
                    value={draft.category}
                    onChange={(val) => setDraft((d) => ({ ...d, category: val }))}
                    options={CATEGORIES.map((c) => ({
                      value: c.value,
                      label: c.label,
                    }))}
                  />
                </div>
              </div>

              <div>
                <FieldLabel hint="Where it appears">Delivery surface</FieldLabel>
                <AppleSelect
                  className="w-full"
                  value={draft.surface}
                  onChange={(val) =>
                    setDraft((d) => ({ ...d, surface: val }))
                  }
                  options={SURFACES.map((s) => ({
                    value: s.value,
                    label: s.label,
                    sublabel: s.hint,
                  }))}
                />
                <p className="mt-1 text-[11px] text-ink-muted">
                  {SURFACES.find((s) => s.value === draft.surface)?.hint}
                </p>
              </div>

              {draft.surface !== "STANDARD" && (
                <div className="space-y-3">
                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                    <div>
                      <FieldLabel hint="How dismissal behaves">Dismissal policy</FieldLabel>
                      <AppleSelect
                        className="w-full"
                        value={draft.dismiss_policy}
                        onChange={(val) =>
                          setDraft((d) => ({ ...d, dismiss_policy: val }))
                        }
                        options={[
                          { value: "PERMANENT", label: "Dismiss permanently" },
                          {
                            value: "PER_SESSION",
                            label: "Remind each new session (requires expiry)",
                          },
                        ]}
                      />
                    </div>
                    <div>
                      <FieldLabel hint="Interactive CTA mode">Banner action</FieldLabel>
                      <AppleSelect
                        className="w-full"
                        value={draft.action_type}
                        onChange={(val) =>
                          setDraft((d) => ({ ...d, action_type: val }))
                        }
                        options={[
                          { value: "LINK", label: "Standard link button" },
                          {
                            value: "EDIT_PARENT_PHONE",
                            label: "In-app parent phone editor",
                          },
                        ]}
                      />
                    </div>
                  </div>
                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                    <div>
                      <FieldLabel hint="0-100, higher shows first">Banner priority</FieldLabel>
                      <input
                        type="number"
                        min={0}
                        max={100}
                        className={inputCls}
                        value={draft.banner_priority}
                        onChange={(e) =>
                          setDraft((d) => ({
                            ...d,
                            banner_priority: Number(e.target.value) || 0,
                          }))
                        }
                      />
                    </div>
                    <div>
                      <FieldLabel
                        hint={
                          draft.dismiss_policy === "PER_SESSION"
                            ? "Required for per-session"
                            : "Optional"
                        }
                      >
                        Stop showing after
                      </FieldLabel>
                      <input
                        type="datetime-local"
                        className={inputCls}
                        value={draft.banner_ends_at}
                        onChange={(e) =>
                          setDraft((d) => ({ ...d, banner_ends_at: e.target.value }))
                        }
                      />
                    </div>
                  </div>
                </div>
              )}

              <div>
                <FieldLabel hint={`${draft.title.length}/80`}>Title</FieldLabel>
                <input
                  className={inputCls}
                  value={draft.title}
                  maxLength={80}
                  placeholder="PaperGrade just got faster"
                  onChange={(e) => setDraft((d) => ({ ...d, title: e.target.value }))}
                />
              </div>

              <div>
                <FieldLabel hint={`${draft.body.length}/240`}>Message</FieldLabel>
                <textarea
                  className={`${inputCls} min-h-[96px] resize-y`}
                  value={draft.body}
                  maxLength={240}
                  placeholder="A short, specific sentence students will understand in one glance."
                  onChange={(e) => setDraft((d) => ({ ...d, body: e.target.value }))}
                />
              </div>

              <MediaPicker
                value={draft.image_url}
                onChange={(url) => setDraft((d) => ({ ...d, image_url: url }))}
              />

              <div>
                <FieldLabel hint="Internal path">Deep link</FieldLabel>
                <input
                  className={inputCls}
                  value={draft.link_url}
                  placeholder="/settings#google-drive"
                  onChange={(e) => setDraft((d) => ({ ...d, link_url: e.target.value }))}
                />
              </div>

              <div className="flex items-center gap-2 pt-1">
                <button type="button" onClick={() => setStep(0)} className="notion-btn-utility">
                  Back
                </button>
                <button type="button" onClick={() => setStep(2)} className="notion-btn-primary">
                  Review <ChevronRight className="h-4 w-4" />
                </button>
              </div>
            </>
          )}

          {step === 2 && (
            <ReviewStep
              draft={draft}
              setDraft={setDraft}
              preview={preview}
              quietHours={quietHours}
              nextSendable={nextSendable}
              actionBusy={actionBusy}
              saving={saving}
              isPersisted={isPersisted}
              onBack={() => setStep(1)}
              onSaveDraft={onSaveDraft}
              onTestSend={onTestSend}
              onSendNow={onSendNow}
              onSchedule={onSchedule}
            />
          )}
        </div>

        {/* Live preview rail */}
        <aside className="border-t lg:border-t-0 lg:border-l border-hairline p-4 bg-canvas-soft/20 min-w-0">
          <MessagePreview draft={draft} />
        </aside>
      </div>
    </div>
  );
}

// ---------------------------------------------------------------------------
// Review step
// ---------------------------------------------------------------------------

function ReviewStep({
  draft,
  setDraft,
  preview,
  quietHours,
  nextSendable,
  actionBusy,
  saving,
  isPersisted,
  onBack,
  onSaveDraft,
  onTestSend,
  onSendNow,
  onSchedule,
}: {
  draft: Draft;
  setDraft: React.Dispatch<React.SetStateAction<Draft>>;
  preview: PreviewResult | null;
  quietHours: boolean;
  nextSendable: string | null;
  actionBusy: string | null;
  saving: boolean;
  isPersisted: boolean;
  onBack: () => void;
  onSaveDraft: () => void;
  onTestSend: () => void;
  onSendNow: () => void;
  onSchedule: () => void;
}) {
  const warnings: string[] = [];
  if (preview && preview.in_app_only > 0) {
    warnings.push(
      `${preview.in_app_only} of ${preview.count} recipients have no push device — they will still get the in-app notification.`
    );
  }
  if (quietHours) {
    warnings.push(`Quiet hours are active. Sending now will deliver at ${fmtDate(nextSendable)}.`);
  }

  return (
    <div className="space-y-4">
      <div className="rounded-lg border border-hairline p-3.5 space-y-2">
        <div className="flex items-center justify-between gap-2">
          <span className="text-xs font-medium text-ink-muted">Audience</span>
          <span className="text-sm font-semibold text-ink tabular-nums">
            {preview ? `${preview.count} recipients` : "Not previewed"}
          </span>
        </div>
        <div className="flex items-center justify-between gap-2">
          <span className="text-xs font-medium text-ink-muted">Channels</span>
          <span className="text-xs text-ink-secondary inline-flex items-center gap-1.5">
            <Bell className="h-3 w-3" />
            {draft.surface === "BANNER"
              ? "App-open banner only"
              : draft.surface === "BOTH"
                ? "Banner + in-app + Web push"
                : "In-app + Web push"}
          </span>
        </div>
        <div className="flex items-center justify-between gap-2">
          <span className="text-xs font-medium text-ink-muted">Category</span>
          <span className="text-xs text-ink-secondary">
            {CATEGORIES.find((c) => c.value === draft.category)?.label || draft.category}
          </span>
        </div>
      </div>

      {preview && preview.count === 0 ? (
        <div className="rounded-lg border border-amber-200 dark:border-amber-500/25 bg-amber-50/60 dark:bg-amber-500/5 p-3 flex items-start gap-2">
          <AlertTriangle className="h-4 w-4 text-amber-600 dark:text-amber-400 mt-0.5 shrink-0" />
          <p className="text-xs text-amber-800 dark:text-amber-200">
            The audience is empty. Go back and widen the segment before sending.
          </p>
        </div>
      ) : null}

      {warnings.map((w) => (
        <div
          key={w}
          className="rounded-lg border border-hairline bg-canvas-soft/40 p-2.5 flex items-start gap-2"
        >
          <AlertTriangle className="h-3.5 w-3.5 text-ink-muted mt-0.5 shrink-0" />
          <p className="text-[11px] text-ink-muted leading-relaxed">{w}</p>
        </div>
      ))}

      <div>
        <FieldLabel hint="Optional — leave empty to send immediately">Schedule for later</FieldLabel>
        <input
          type="datetime-local"
          className={inputCls}
          value={draft.schedule_at}
          onChange={(e) => setDraft((d) => ({ ...d, schedule_at: e.target.value }))}
        />
      </div>

      <div className="flex flex-wrap items-center gap-2 pt-1">
        <button type="button" onClick={onBack} className="notion-btn-utility">
          Back
        </button>
        <button type="button" onClick={onSaveDraft} disabled={saving} className="notion-btn-utility disabled:opacity-50">
          {saving ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Check className="h-3.5 w-3.5" />}
          {isPersisted ? "Save changes" : "Save draft"}
        </button>
        <button
          type="button"
          onClick={onTestSend}
          disabled={actionBusy === "test"}
          className="notion-btn-utility disabled:opacity-50"
        >
          {actionBusy === "test" ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Send className="h-3.5 w-3.5" />}
          Test to myself
        </button>
        <div className="flex-1" />
        {draft.schedule_at ? (
          <button
            type="button"
            onClick={onSchedule}
            disabled={actionBusy === "schedule" || !preview || preview.count === 0}
            className="notion-btn-primary disabled:opacity-50"
          >
            {actionBusy === "schedule" ? <Loader2 className="h-4 w-4 animate-spin" /> : <CalendarClock className="h-4 w-4" />}
            Schedule
          </button>
        ) : (
          <button
            type="button"
            onClick={onSendNow}
            disabled={actionBusy === "send" || !preview || preview.count === 0}
            className="notion-btn-primary disabled:opacity-50"
          >
            {actionBusy === "send" ? <Loader2 className="h-4 w-4 animate-spin" /> : <Send className="h-4 w-4" />}
            Send now
          </button>
        )}
      </div>
    </div>
  );
}

// ---------------------------------------------------------------------------
// Detail + ledger
// ---------------------------------------------------------------------------

function CampaignDetail({
  campaign,
  funnel,
  recipients,
  recipientTotal,
  recipientFilter,
  loading,
  actionBusy,
  onFilter,
  onClose,
  onEdit,
  onAction,
  onDelete,
}: {
  campaign: Campaign;
  funnel: Funnel | null;
  recipients: Recipient[];
  recipientTotal: number;
  recipientFilter: string;
  loading: boolean;
  actionBusy: string | null;
  onFilter: (status: string) => void;
  onClose: () => void;
  onEdit: () => void;
  onAction: (action: string) => void;
  onDelete: () => void;
}) {
  const statusFilters = ["", "PENDING", "BANNER_READY", "INAPP_WRITTEN", "PUSH_SENT", "SKIPPED", "FAILED"];
  const editable = campaign.status === "DRAFT";
  const bannerMode = (campaign.surface || "STANDARD") !== "STANDARD";
  const canEndBannerEarly =
    campaign.status === "SENT" &&
    bannerMode &&
    (!campaign.banner_ends_at || new Date(campaign.banner_ends_at).getTime() > Date.now());

  return (
    <div className="space-y-4">
      <div className="flex items-center gap-2">
        <button type="button" onClick={onClose} className="notion-btn-utility">
          <ChevronRight className="h-3.5 w-3.5 rotate-180" /> All campaigns
        </button>
      </div>

      <div className="notion-card p-4 sm:p-5 space-y-4">
        <div className="flex items-start justify-between gap-3 flex-wrap">
          <div className="min-w-0">
            <div className="flex items-center gap-2 flex-wrap">
              <h2 className="notion-heading-3 text-lg text-ink truncate">{campaign.name}</h2>
              <StatusPill status={campaign.status} />
            </div>
            <p className="text-xs text-ink-muted mt-1">
              {CATEGORIES.find((c) => c.value === campaign.category)?.label || campaign.category} ·{" "}
              {campaign.audience_count ?? 0} audience · created {fmtDate(campaign.created_at)}
            </p>
          </div>
          <div className="flex items-center gap-2 flex-wrap">
            {editable ? (
              <button type="button" onClick={onEdit} className="notion-btn-utility">
                Edit
              </button>
            ) : null}
            {campaign.status === "SCHEDULED" ? (
              <button type="button" onClick={() => onAction("pause")} disabled={actionBusy === "pause"} className="notion-btn-utility">
                <Pause className="h-3.5 w-3.5" /> Pause
              </button>
            ) : null}
            {campaign.status === "PAUSED" ? (
              <button type="button" onClick={() => onAction("resume")} disabled={actionBusy === "resume"} className="notion-btn-utility">
                <Play className="h-3.5 w-3.5" /> Resume
              </button>
            ) : null}
            {["DRAFT", "SCHEDULED", "PAUSED", "SENDING"].includes(campaign.status) ? (
              <button type="button" onClick={() => onAction("cancel")} disabled={actionBusy === "cancel"} className="notion-btn-utility">
                <Ban className="h-3.5 w-3.5" /> Cancel
              </button>
            ) : null}
            {canEndBannerEarly ? (
              <button type="button" onClick={() => onAction("cancel")} disabled={actionBusy === "cancel"} className="notion-btn-utility">
                <Ban className="h-3.5 w-3.5" /> End banner
              </button>
            ) : null}
            {["DRAFT", "CANCELLED"].includes(campaign.status) ? (
              <button
                type="button"
                onClick={onDelete}
                disabled={actionBusy === "delete"}
                className="notion-btn-danger"
              >
                <Trash2 className="h-3.5 w-3.5" /> Delete
              </button>
            ) : null}
          </div>
        </div>

        <div className="rounded-lg border border-hairline bg-canvas-soft/30 p-3">
          <p className="text-sm font-semibold text-ink">{campaign.title || "No title"}</p>
          <p className="text-xs text-ink-muted mt-0.5 whitespace-pre-wrap">{campaign.body || "No message body"}</p>
          {campaign.link_url ? (
            <p className="text-[11px] text-primary mt-1.5 inline-flex items-center gap-1">
              <Link2 className="h-3 w-3" /> {campaign.link_url}
            </p>
          ) : null}
        </div>

        {funnel ? (
          <div className={`grid grid-cols-2 gap-2 ${bannerMode ? "sm:grid-cols-3 lg:grid-cols-6" : "sm:grid-cols-4"}`}>
            {[
              ...(bannerMode
                ? [
                    { label: "Banner delivered", value: funnel.banner_delivered || 0 },
                    { label: "Seen", value: funnel.banner_seen || 0 },
                    { label: "Clicked", value: funnel.banner_clicked || 0 },
                    { label: "Snoozed", value: funnel.banner_snoozed || 0 },
                    { label: "Dismissed", value: funnel.banner_dismissed || 0 },
                    { label: "Completed", value: funnel.banner_completed || 0 },
                  ]
                : []),
              { label: "Inbox rows", value: funnel.inbox_rows },
              { label: "Read", value: funnel.read },
              { label: "Read rate", value: `${Math.round((funnel.read_rate || 0) * 100)}%` },
              { label: "Push sent", value: funnel.by_status?.PUSH_SENT || 0 },
            ].map((m) => (
              <div key={m.label} className="rounded-lg border border-hairline p-2.5">
                <p className="text-[11px] text-ink-muted">{m.label}</p>
                <p className="text-lg font-bold text-ink tabular-nums">{m.value}</p>
              </div>
            ))}
          </div>
        ) : null}

        {funnel && Object.keys(funnel.skip_reasons || {}).length > 0 ? (
          <div className="flex items-center gap-2 flex-wrap">
            <span className="text-[11px] text-ink-muted inline-flex items-center gap-1">
              <CircleSlash className="h-3 w-3" /> Skip reasons:
            </span>
            {Object.entries(funnel.skip_reasons).map(([reason, n]) => (
              <span key={reason} className="text-[11px] px-2 py-0.5 rounded-full bg-canvas-soft border border-hairline text-ink-secondary">
                {SKIP_LABEL[reason] || reason}: {n}
              </span>
            ))}
          </div>
        ) : null}
      </div>

      <div className="notion-card overflow-hidden">
        <div className="flex items-center justify-between gap-2 px-4 py-3 border-b border-hairline bg-canvas-soft/40 flex-wrap">
          <div className="flex items-center gap-2">
            <Users className="h-4 w-4 text-ink-muted" />
            <span className="text-sm font-semibold text-ink">Recipients</span>
            <span className="text-xs text-ink-muted tabular-nums">{recipientTotal}</span>
          </div>
          <div className="flex items-center gap-1 flex-wrap">
            {statusFilters.map((s) => (
              <button
                key={s || "all"}
                type="button"
                onClick={() => onFilter(s)}
                className={`px-2 py-0.5 rounded-full text-[11px] font-medium border transition-colors ${
                  recipientFilter === s
                    ? "bg-primary/10 text-primary border-primary/30"
                    : "bg-surface text-ink-muted border-hairline hover:text-ink"
                }`}
              >
                {s || "All"}
              </button>
            ))}
          </div>
        </div>

        {loading ? (
          <div className="p-4 space-y-2">
            {[0, 1, 2].map((i) => (
              <Skeleton key={i} className="h-10 w-full rounded-md" />
            ))}
          </div>
        ) : recipients.length === 0 ? (
          <div className="p-8 text-center text-xs text-ink-muted">No recipients in this view.</div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead>
                <tr className="text-left text-[11px] uppercase tracking-wide text-ink-faint border-b border-hairline">
                  <th className="px-4 py-2 font-medium">Recipient</th>
                  <th className="px-4 py-2 font-medium">Status</th>
                  <th className="px-4 py-2 font-medium">Push</th>
                  <th className="px-4 py-2 font-medium">Skip reason</th>
                  <th className="px-4 py-2 font-medium">Sent</th>
                </tr>
              </thead>
              <tbody>
                {recipients.map((r) => (
                  <tr key={r.user_id} className="border-b border-hairline last:border-0">
                    <td className="px-4 py-2.5">
                      <div className="min-w-0">
                        <p className="text-ink font-medium truncate">{r.name || r.user_id}</p>
                        <p className="text-[11px] text-ink-faint truncate">
                          {r.email || r.user_id} {r.role ? `· ${r.role}` : ""}
                        </p>
                      </div>
                    </td>
                    <td className="px-4 py-2.5">
                      <span className="text-[11px] px-2 py-0.5 rounded-full bg-canvas-soft border border-hairline text-ink-secondary">
                        {r.status}
                      </span>
                    </td>
                    <td className="px-4 py-2.5 text-[11px] text-ink-muted">{r.push_status || "—"}</td>
                    <td className="px-4 py-2.5 text-[11px] text-ink-muted">
                      {r.skip_reason ? SKIP_LABEL[r.skip_reason] || r.skip_reason : "—"}
                    </td>
                    <td className="px-4 py-2.5 text-[11px] text-ink-muted whitespace-nowrap">
                      {r.sent_at ? fmtDate(r.sent_at) : "—"}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  );
}
