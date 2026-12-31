"use client";

import React, { Suspense, useEffect, useMemo, useState, useCallback } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { useQueryClient } from "@tanstack/react-query";
import {
  Cpu,
  Sparkles,
  Clock,
  RotateCcw,
  Mail,
  Lock,
  Save,
  Undo2,
  Loader2,
  AlertCircle,
  CheckCircle2,
  SlidersHorizontal,
  Building2,
  ShieldCheck,
} from "lucide-react";
import { api } from "@/lib/api";
import { queryKeys } from "@/lib/queryKeys";
import { useInstituteSettings } from "@/lib/queries";
import { useTenant } from "@/lib/TenantContext";
import { useToast } from "@/lib/ToastContext";
import { AppleSelect, Skeleton, useConfirm } from "@/components/ui";
import { InstituteKbManager } from "@/components/settings/InstituteKbManager";
import type { InstituteSettingsValues } from "@/lib/types";

type SectionId = "ai-grading" | "mark-ai" | "exams" | "revaluation" | "portals";
type SettingKey = keyof InstituteSettingsValues;

interface SectionMeta {
  id: SectionId;
  label: string;
  shortLabel: string;
  description: string;
  icon: React.ComponentType<{ className?: string }>;
  keys: SettingKey[];
}

const SECTIONS: SectionMeta[] = [
  {
    id: "ai-grading",
    label: "AI Grading & Storage",
    shortLabel: "AI & Storage",
    description:
      "Batch grading routing, default AI model selection, prospective PDF retention TTL, and personal Google Drive backups.",
    icon: Cpu,
    keys: [
      "vertex_batch_enabled",
      "default_evaluation_mode",
      "default_vertex_batch_model",
      "submission_retention_days",
      "byos_google_drive_enabled",
    ],
  },
  {
    id: "mark-ai",
    label: "Mark AI & Knowledge Base",
    shortLabel: "Mark AI & KB",
    description:
      "Control student AI tutor access, response depth, exam-window integrity locking, and syllabus knowledge base retrieval.",
    icon: Sparkles,
    keys: [
      "mark_ai_enabled",
      "mark_ai_default_detail_level",
      "mark_ai_lock_during_exam_window",
      "kb_enabled",
      "kb_max_documents",
      "kb_max_file_size_mb",
    ],
  },
  {
    id: "exams",
    label: "Exams & Onboarding",
    shortLabel: "Exams & QR",
    description:
      "Configure default submission window duration, silent answer-sheet replacement grace time, and live QR onboarding.",
    icon: Clock,
    keys: [
      "default_window_duration_minutes",
      "student_replacement_grace_minutes",
      "qr_onboarding_enabled",
    ],
  },
  {
    id: "revaluation",
    label: "Revaluation & Thresholds",
    shortLabel: "Revaluation",
    description:
      "Manage student revaluation appeals, review windows, and institute-wide passing & distinction grade cutoffs.",
    icon: RotateCcw,
    keys: [
      "revaluation_enabled",
      "revaluation_window_days",
      "pass_percentage",
      "distinction_percentage",
    ],
  },
  {
    id: "portals",
    label: "Portals & Email",
    shortLabel: "Portals & Email",
    description:
      "Enable or disable Parent Portal access, student self-service parent phone updates, and outbound Brevo emails.",
    icon: Mail,
    keys: [
      "parent_portal_enabled",
      "student_can_edit_parent_phone",
      "transactional_emails_enabled",
    ],
  },
];

function formatModelLabel(model: string) {
  if (model === "gemini-3-flash-preview") return "Gemini 3 Flash Preview";
  return "Gemini 3.8 Flash";
}

function ToggleSwitch({
  checked,
  disabled,
  onChange,
  label,
}: {
  checked: boolean;
  disabled?: boolean;
  onChange: (next: boolean) => void;
  label: string;
}) {
  return (
    <button
      type="button"
      role="switch"
      aria-checked={checked}
      aria-label={label}
      disabled={disabled}
      onClick={() => !disabled && onChange(!checked)}
      className={`relative inline-flex h-6 w-11 shrink-0 items-center rounded-full border transition-colors ${
        checked
          ? "bg-primary border-primary"
          : "bg-canvas-soft border-hairline"
      } ${
        disabled ? "opacity-50 cursor-not-allowed" : "cursor-pointer"
      }`}
    >
      <span
        className={`inline-block h-4 w-4 rounded-full bg-white shadow-sm transition-transform ${
          checked ? "translate-x-6" : "translate-x-1"
        }`}
      />
    </button>
  );
}

function SettingRow({
  title,
  description,
  hint,
  isRootOnly,
  isCustomized,
  locked,
  children,
}: {
  title: string;
  description: string;
  hint?: string;
  isRootOnly?: boolean;
  isCustomized?: boolean;
  locked?: boolean;
  children: React.ReactNode;
}) {
  return (
    <div className="p-4 sm:p-5 flex flex-col sm:flex-row sm:items-center justify-between gap-4 border-b border-hairline last:border-b-0">
      <div className="space-y-1 min-w-0 flex-1">
        <div className="flex flex-wrap items-center gap-2">
          <span className="text-sm font-semibold text-ink">{title}</span>
          {locked ? (
            <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[10px] font-semibold bg-canvas-soft border border-hairline text-ink-muted">
              <Lock className="h-2.5 w-2.5 shrink-0" />
              Plan Managed
            </span>
          ) : isRootOnly ? (
            <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[10px] font-medium bg-canvas-soft border border-hairline text-ink-secondary">
              <ShieldCheck className="h-2.5 w-2.5 text-primary shrink-0" />
              Root Control
            </span>
          ) : null}
          {isCustomized && (
            <span className="inline-flex items-center px-1.5 py-0.5 rounded-xs text-[10px] font-medium bg-primary/10 text-primary border border-primary/20">
              Custom
            </span>
          )}
        </div>
        <p className="text-xs text-ink-muted leading-relaxed">{description}</p>
        {hint && <p className="text-[11px] text-ink-faint leading-snug">{hint}</p>}
      </div>
      <div className="shrink-0 sm:min-w-[200px] flex sm:justify-end items-center">
        {children}
      </div>
    </div>
  );
}

function InstituteSettingsContent() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const queryClient = useQueryClient();
  const { toast } = useToast();
  const { confirm } = useConfirm();
  const {
    currentUser,
    institutes,
    selectedInstitute,
    isRootAdmin,
    isInstituteDirector,
    isMounted,
  } = useTenant();

  const [activeSection, setActiveSection] = useState<SectionId>("ai-grading");
  const [draft, setDraft] = useState<InstituteSettingsValues | null>(null);
  const [saving, setSaving] = useState(false);
  const [resettingSection, setResettingSection] = useState<SectionId | null>(null);

  const queryInstituteId = searchParams.get("institute_id");

  const activeInstituteId = useMemo(() => {
    if (!isMounted) return "";
    if (isRootAdmin) {
      if (queryInstituteId) return queryInstituteId;
      if (selectedInstitute?.id) return selectedInstitute.id;
      return institutes[0]?.id || "";
    }
    if (isInstituteDirector) {
      return currentUser?.institute_id || selectedInstitute?.id || "";
    }
    return "";
  }, [
    isMounted,
    isRootAdmin,
    isInstituteDirector,
    queryInstituteId,
    selectedInstitute?.id,
    institutes,
    currentUser?.institute_id,
  ]);

  const canAccess = isRootAdmin || isInstituteDirector;

  const {
    data: settingsRes,
    isLoading,
    isError,
    error,
    refetch,
  } = useInstituteSettings(activeInstituteId, isMounted && canAccess && Boolean(activeInstituteId));

  // Sync draft whenever fresh server payload loads for the active institute
  useEffect(() => {
    if (settingsRes?.settings) {
      setDraft({ ...settingsRes.settings });
    }
  }, [settingsRes]);

  const rootOnlySet = useMemo(
    () => new Set(settingsRes?.root_only_keys || []),
    [settingsRes?.root_only_keys]
  );

  const dirtyKeys = useMemo(() => {
    if (!draft || !settingsRes?.settings) return [] as SettingKey[];
    const server = settingsRes.settings;
    return (Object.keys(server) as SettingKey[]).filter(
      (k) => draft[k] !== server[k]
    );
  }, [draft, settingsRes?.settings]);

  const isDirty = dirtyKeys.length > 0;

  const validationError = useMemo(() => {
    if (!draft) return null;
    if (
      !Number.isFinite(draft.submission_retention_days) ||
      draft.submission_retention_days < 7 ||
      draft.submission_retention_days > 730
    ) {
      return "Submission retention TTL must be between 7 and 730 days.";
    }
    if (
      !Number.isFinite(draft.kb_max_documents) ||
      draft.kb_max_documents < 1 ||
      draft.kb_max_documents > 200
    ) {
      return "Max private KB documents must be between 1 and 200.";
    }
    if (
      !Number.isFinite(draft.kb_max_file_size_mb) ||
      draft.kb_max_file_size_mb < 1 ||
      draft.kb_max_file_size_mb > 50
    ) {
      return "Max KB file size must be between 1 and 50 MB.";
    }
    if (
      !Number.isFinite(draft.default_window_duration_minutes) ||
      draft.default_window_duration_minutes < 5 ||
      draft.default_window_duration_minutes > 240
    ) {
      return "Default submission window duration must be between 5 and 240 minutes.";
    }
    if (
      !Number.isFinite(draft.student_replacement_grace_minutes) ||
      draft.student_replacement_grace_minutes < 0 ||
      draft.student_replacement_grace_minutes > 60
    ) {
      return "Replacement grace window must be between 0 and 60 minutes.";
    }
    if (
      !Number.isFinite(draft.revaluation_window_days) ||
      draft.revaluation_window_days < 1 ||
      draft.revaluation_window_days > 60
    ) {
      return "Revaluation window must be between 1 and 60 days.";
    }
    if (
      !Number.isFinite(draft.pass_percentage) ||
      draft.pass_percentage < 10 ||
      draft.pass_percentage > 90
    ) {
      return "Pass percentage must be between 10% and 90%.";
    }
    if (
      !Number.isFinite(draft.distinction_percentage) ||
      draft.distinction_percentage < 50 ||
      draft.distinction_percentage > 100
    ) {
      return "Distinction percentage must be between 50% and 100%.";
    }
    if (draft.distinction_percentage <= draft.pass_percentage) {
      return "Distinction percentage must be strictly greater than pass percentage.";
    }
    return null;
  }, [draft]);

  const setField = useCallback(
    <K extends SettingKey>(key: K, value: InstituteSettingsValues[K]) => {
      setDraft((prev) => (prev ? { ...prev, [key]: value } : prev));
    },
    []
  );

  const isLocked = useCallback(
    (key: SettingKey) => !isRootAdmin && rootOnlySet.has(key),
    [isRootAdmin, rootOnlySet]
  );

  const isCustomized = useCallback(
    (key: SettingKey) => {
      if (!settingsRes?.overrides) return false;
      return Object.prototype.hasOwnProperty.call(settingsRes.overrides, key);
    },
    [settingsRes?.overrides]
  );

  const handleSwitchInstitute = async (nextId: string) => {
    if (!nextId || nextId === activeInstituteId) return;
    if (isDirty) {
      const ok = await confirm({
        title: "Discard Unsaved Changes?",
        message: `You have ${dirtyKeys.length} unsaved setting change${dirtyKeys.length === 1 ? "" : "s"}. Switch institutes and discard them?`,
        confirmText: "Discard & Switch",
        variant: "danger",
      });
      if (!ok) return;
    }
    setDraft(null);
    router.replace(`/admin/institute-settings?institute_id=${encodeURIComponent(nextId)}`);
  };

  const handleDiscard = () => {
    if (settingsRes?.settings) {
      setDraft({ ...settingsRes.settings });
    }
  };

  const handleSave = async () => {
    if (!draft || !settingsRes || !isDirty || saving) return;
    if (validationError) {
      toast.error(validationError, { title: "Invalid Setting" });
      return;
    }

    const patch: Partial<InstituteSettingsValues> = {};
    for (const k of dirtyKeys) {
      if (isLocked(k)) continue;
      (patch as Record<string, unknown>)[k] = draft[k];
    }

    if (Object.keys(patch).length === 0) return;

    setSaving(true);
    try {
      const updated = await api.updateInstituteSettings(activeInstituteId, patch);
      queryClient.setQueryData(
        queryKeys.instituteSettings.detail(activeInstituteId),
        updated
      );
      queryClient.invalidateQueries({ queryKey: queryKeys.instituteSettings.effective() });
      queryClient.invalidateQueries({ queryKey: queryKeys.exams.all() });
      setDraft({ ...updated.settings });
      toast.success(
        `Saved ${Object.keys(patch).length} setting${Object.keys(patch).length === 1 ? "" : "s"} for ${updated.institute.name}.`,
        { title: "Settings Saved" }
      );
    } catch (err: any) {
      toast.error(err?.message || "Failed to save institute settings.", {
        title: "Save Failed",
      });
    } finally {
      setSaving(false);
    }
  };

  const handleResetSection = async (section: SectionMeta) => {
    if (!settingsRes || resettingSection) return;
    const resettableKeys = section.keys.filter((k) => !isLocked(k));
    if (resettableKeys.length === 0) return;

    const ok = await confirm({
      title: `Reset ${section.label}?`,
      message: isRootAdmin
        ? `Reset all ${resettableKeys.length} settings in "${section.label}" back to platform defaults for ${settingsRes.institute.name}?`
        : `Reset the ${resettableKeys.length} editable operational settings in "${section.label}" back to defaults? Plan-managed settings stay unchanged.`,
      confirmText: "Reset to Defaults",
      variant: "danger",
    });
    if (!ok) return;

    setResettingSection(section.id);
    try {
      const updated = await api.resetInstituteSettings(
        activeInstituteId,
        resettableKeys
      );
      queryClient.setQueryData(
        queryKeys.instituteSettings.detail(activeInstituteId),
        updated
      );
      queryClient.invalidateQueries({ queryKey: queryKeys.instituteSettings.effective() });
      queryClient.invalidateQueries({ queryKey: queryKeys.exams.all() });
      setDraft({ ...updated.settings });
      toast.success(`Reset "${section.label}" to platform defaults.`, {
        title: "Section Reset",
      });
    } catch (err: any) {
      toast.error(err?.message || "Failed to reset section.", {
        title: "Reset Failed",
      });
    } finally {
      setResettingSection(null);
    }
  };

  if (!isMounted) {
    return (
      <div className="max-w-6xl mx-auto space-y-6 pb-24">
        <Skeleton className="h-16 w-full rounded-lg" />
        <Skeleton className="h-20 w-full rounded-lg" />
        <Skeleton className="h-96 w-full rounded-lg" />
      </div>
    );
  }

  if (!canAccess) {
    return (
      <div className="max-w-lg mx-auto py-16">
        <div className="notion-card p-8 text-center space-y-3">
          <Lock className="h-8 w-8 text-ink-faint mx-auto" />
          <h1 className="notion-heading-3 text-lg text-ink">Access Restricted</h1>
          <p className="text-xs text-ink-muted leading-relaxed">
            Institute settings can only be managed by Root Administrators or an Institute&apos;s Director.
          </p>
        </div>
      </div>
    );
  }

  const currentSection =
    SECTIONS.find((s) => s.id === activeSection) || SECTIONS[0];
  const resettableKeysInCurrent = currentSection.keys.filter((k) => !isLocked(k));

  return (
    <div className="max-w-6xl mx-auto space-y-6 pb-28">
      {/* Header */}
      <header className="pb-4 border-b border-hairline flex flex-col sm:flex-row sm:items-end justify-between gap-4">
        <div className="space-y-1.5 min-w-0">
          <div className="flex flex-wrap items-center gap-2 text-xs text-ink-muted">
            <span className="notion-eyebrow text-ink-secondary inline-flex items-center gap-1.5">
              <SlidersHorizontal className="h-3.5 w-3.5 text-primary" />
              Configuration
            </span>
            {settingsRes?.institute && (
              <>
                <span className="text-ink-faint">•</span>
                <span className="font-mono text-[11px] text-ink-secondary">
                  {settingsRes.institute.code}
                </span>
              </>
            )}
          </div>
          <h1 className="notion-heading-2 text-2xl sm:text-[26px] text-ink">
            Institute Settings
          </h1>
          <p className="text-xs sm:text-sm text-ink-muted leading-relaxed">
            {isRootAdmin
              ? "Configure plan entitlements, AI grading routing, retention TTL, and academic policy per institute."
              : "Manage operational policies for your institute. Plan-gated controls are managed by PaperGrade AI."}
          </p>
        </div>

        {/* Institute Switcher (Root Admin) or Locked Badge (Director) */}
        <div className="w-full sm:w-72 shrink-0">
          {isRootAdmin && institutes.length > 0 ? (
            <div>
              <label className="block text-[11px] font-medium text-ink-muted mb-1">
                Active Institute
              </label>
              <AppleSelect
                value={activeInstituteId}
                onChange={handleSwitchInstitute}
                disabled={saving}
                options={institutes.map((inst) => ({
                  value: inst.id,
                  label: `${inst.name} (${inst.code})`,
                }))}
                className="w-full"
              />
            </div>
          ) : (
            <div className="inline-flex items-center gap-2 px-3 py-2 rounded-md bg-canvas-soft border border-hairline text-xs text-ink w-full sm:w-auto justify-center sm:justify-start">
              <Building2 className="h-3.5 w-3.5 text-primary shrink-0" />
              <span className="font-semibold truncate">
                {settingsRes?.institute?.name || selectedInstitute?.name || "Your Institute"}
              </span>
            </div>
          )}
        </div>
      </header>

      {/* Error State */}
      {isError && (
        <div className="notion-card p-5 border-red-300/60 dark:border-red-500/30 flex items-start gap-3">
          <AlertCircle className="h-5 w-5 text-red-500 shrink-0 mt-0.5" />
          <div className="space-y-2 flex-1">
            <p className="text-sm font-semibold text-ink">
              Could not load institute settings
            </p>
            <p className="text-xs text-ink-muted">
              {(error as any)?.message || "Please verify your permissions and try again."}
            </p>
            <button
              type="button"
              onClick={() => refetch()}
              className="notion-btn-utility text-xs"
            >
              Retry
            </button>
          </div>
        </div>
      )}

      {/* Loading Skeleton */}
      {(isLoading || !draft || !settingsRes) && !isError && (
        <div className="space-y-4">
          <div className="grid grid-cols-2 sm:grid-cols-5 gap-3">
            {[1, 2, 3, 4, 5].map((i) => (
              <Skeleton key={i} className="h-16 w-full rounded-lg" />
            ))}
          </div>
          <Skeleton className="h-80 w-full rounded-lg" />
        </div>
      )}

      {/* Loaded Console */}
      {draft && settingsRes && (
        <>
          {/* Plan Summary Strip */}
          <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-5 gap-2.5 sm:gap-3">
            <div className="notion-card p-3 sm:p-3.5 space-y-1">
              <div className="text-[11px] font-medium text-ink-muted">Batch Model</div>
              <div className="text-xs font-semibold text-ink truncate">
                {formatModelLabel(draft.default_vertex_batch_model)}
              </div>
              <div className="flex items-center gap-1.5 text-[11px] text-ink-secondary">
                <span
                  className={`h-1.5 w-1.5 rounded-full shrink-0 ${
                    settingsRes.effective_vertex_batch_available
                      ? "bg-emerald-500"
                      : "bg-ink-faint"
                  }`}
                />
                <span>
                  {settingsRes.effective_vertex_batch_available ? "Batch Active" : "Realtime Only"}
                </span>
              </div>
            </div>

            <div className="notion-card p-3 sm:p-3.5 space-y-1">
              <div className="text-[11px] font-medium text-ink-muted">Retention TTL</div>
              <div className="text-xs font-semibold text-ink font-mono tabular-nums">
                {draft.submission_retention_days} days
              </div>
              <div className="text-[11px] text-ink-faint truncate">Prospective only</div>
            </div>

            <div className="notion-card p-3 sm:p-3.5 space-y-1">
              <div className="text-[11px] font-medium text-ink-muted">Mark AI</div>
              <div className="flex items-center gap-1.5 text-xs font-semibold text-ink">
                <span
                  className={`h-1.5 w-1.5 rounded-full shrink-0 ${
                    draft.mark_ai_enabled ? "bg-emerald-500" : "bg-amber-500"
                  }`}
                />
                <span>{draft.mark_ai_enabled ? "Enabled" : "Disabled"}</span>
              </div>
              <div className="text-[11px] text-ink-faint truncate">
                {draft.mark_ai_lock_during_exam_window ? "Exam lock on" : "Always open"}
              </div>
            </div>

            <div className="notion-card p-3 sm:p-3.5 space-y-1">
              <div className="text-[11px] font-medium text-ink-muted">Knowledge Base</div>
              <div className="flex items-center gap-1.5 text-xs font-semibold text-ink">
                <span
                  className={`h-1.5 w-1.5 rounded-full shrink-0 ${
                    draft.kb_enabled ? "bg-emerald-500" : "bg-ink-faint"
                  }`}
                />
                <span>{draft.kb_enabled ? "Enabled" : "Disabled"}</span>
              </div>
              <div className="text-[11px] text-ink-faint truncate">RAG citations</div>
            </div>

            <div className="notion-card p-3 sm:p-3.5 space-y-1 max-sm:col-span-2">
              <div className="text-[11px] font-medium text-ink-muted">Parent Portal</div>
              <div className="flex items-center gap-1.5 text-xs font-semibold text-ink">
                <span
                  className={`h-1.5 w-1.5 rounded-full shrink-0 ${
                    draft.parent_portal_enabled ? "bg-emerald-500" : "bg-ink-faint"
                  }`}
                />
                <span>{draft.parent_portal_enabled ? "Enabled" : "Disabled"}</span>
              </div>
              <div className="text-[11px] text-ink-faint truncate">
                {settingsRes.updated_at
                  ? `Updated ${new Date(settingsRes.updated_at).toLocaleDateString()}`
                  : "Using defaults"}
              </div>
            </div>
          </div>

          {/* Main 2-Column Layout */}
          <div className="grid grid-cols-1 lg:grid-cols-12 gap-5 items-start">
            {/* Tabs: Horizontal pills on mobile/tablet, sticky sidebar on lg+ */}
            <nav
              aria-label="Settings Categories"
              className="lg:col-span-3 flex lg:flex-col gap-1.5 overflow-x-auto no-scrollbar pb-1 lg:pb-0 lg:sticky lg:top-20"
            >
              {SECTIONS.map((sec) => {
                const Icon = sec.icon;
                const active = sec.id === activeSection;
                const sectionDirtyCount = sec.keys.filter((k) =>
                  dirtyKeys.includes(k)
                ).length;

                return (
                  <button
                    key={sec.id}
                    type="button"
                    onClick={() => setActiveSection(sec.id)}
                    className={`flex items-center justify-between gap-2.5 px-3 py-2.5 rounded-md text-xs font-medium transition-colors cursor-pointer shrink-0 lg:w-full text-left border ${
                      active
                        ? "bg-surface text-ink border-hairline shadow-2xs font-semibold"
                        : "bg-transparent text-ink-secondary border-transparent hover:bg-canvas-soft hover:text-ink"
                    }`}
                  >
                    <span className="flex items-center gap-2 min-w-0">
                      <Icon
                        className={`h-4 w-4 shrink-0 ${
                          active ? "text-primary" : "text-ink-muted"
                        }`}
                      />
                      <span className="lg:hidden whitespace-nowrap">{sec.shortLabel}</span>
                      <span className="hidden lg:inline truncate">{sec.label}</span>
                    </span>
                    {sectionDirtyCount > 0 && (
                      <span className="px-1.5 py-0.5 rounded-full text-[10px] font-semibold bg-primary text-white tabular-nums shrink-0">
                        {sectionDirtyCount}
                      </span>
                    )}
                  </button>
                );
              })}
            </nav>

            {/* Section Card */}
            <div className="lg:col-span-9 space-y-5">
            <section className="notion-card overflow-hidden">
              <div className="p-4 sm:p-5 border-b border-hairline bg-canvas-soft/40 flex flex-col sm:flex-row sm:items-center justify-between gap-3">
                <div className="space-y-1 min-w-0">
                  <h2 className="notion-heading-3 text-base sm:text-lg text-ink">
                    {currentSection.label}
                  </h2>
                  <p className="text-xs text-ink-muted leading-relaxed">
                    {currentSection.description}
                  </p>
                </div>
                {resettableKeysInCurrent.length > 0 && (
                  <button
                    type="button"
                    onClick={() => handleResetSection(currentSection)}
                    disabled={saving || resettingSection === currentSection.id}
                    className="notion-btn-utility text-xs shrink-0 justify-center disabled:opacity-50"
                  >
                    {resettingSection === currentSection.id ? (
                      <Loader2 className="h-3.5 w-3.5 animate-spin shrink-0" />
                    ) : (
                      <Undo2 className="h-3.5 w-3.5 shrink-0" />
                    )}
                    <span>Reset Section</span>
                  </button>
                )}
              </div>

              {/* Validation Alert */}
              {validationError && (
                <div className="mx-4 sm:mx-5 mt-4 p-3 rounded-md border border-red-300/70 dark:border-red-500/30 bg-surface flex items-start gap-2 text-xs text-red-700 dark:text-red-300">
                  <AlertCircle className="h-4 w-4 shrink-0 mt-0.5" />
                  <span>{validationError}</span>
                </div>
              )}

              <div>
                {activeSection === "ai-grading" && (
                  <>
                    <SettingRow
                      title="Vertex AI Batch Grading"
                      description="Override the server .env allowlist for this institute. Auto inherits VERTEX_BATCH_ALLOWED_INSTITUTES."
                      hint={
                        settingsRes.vertex_batch_infra_ready
                          ? `Effective status: ${settingsRes.effective_vertex_batch_available ? "Available" : "Unavailable"} (Vertex Batch infrastructure configured).`
                          : "Note: Server Vertex Batch credentials/bucket are not configured in this environment."
                      }
                      isRootOnly
                      isCustomized={isCustomized("vertex_batch_enabled")}
                      locked={isLocked("vertex_batch_enabled")}
                    >
                      <div className="inline-flex items-center p-0.5 rounded-md bg-canvas-soft border border-hairline w-full sm:w-auto">
                        {[
                          { label: "Auto (.env)", value: null },
                          { label: "Enabled", value: true },
                          { label: "Disabled", value: false },
                        ].map((opt) => {
                          const selected = draft.vertex_batch_enabled === opt.value;
                          return (
                            <button
                              key={String(opt.value)}
                              type="button"
                              disabled={isLocked("vertex_batch_enabled")}
                              onClick={() => setField("vertex_batch_enabled", opt.value)}
                              className={`flex-1 sm:flex-none px-2.5 py-1.5 rounded-sm text-xs font-medium transition-colors whitespace-nowrap ${
                                selected
                                  ? "bg-surface text-ink border border-hairline shadow-2xs font-semibold"
                                  : "text-ink-muted hover:text-ink border border-transparent"
                              } ${
                                isLocked("vertex_batch_enabled")
                                  ? "opacity-50 cursor-not-allowed"
                                  : "cursor-pointer"
                              }`}
                            >
                              {opt.label}
                            </button>
                          );
                        })}
                      </div>
                    </SettingRow>

                    <SettingRow
                      title="Default Evaluation Mode"
                      description="Initial grading mode assigned when new exams are created for this institute."
                      hint="Falls back to Realtime automatically if Vertex Batch is unavailable."
                      isRootOnly
                      isCustomized={isCustomized("default_evaluation_mode")}
                      locked={isLocked("default_evaluation_mode")}
                    >
                      <AppleSelect
                        value={draft.default_evaluation_mode}
                        disabled={isLocked("default_evaluation_mode")}
                        onChange={(val) =>
                          setField(
                            "default_evaluation_mode",
                            val as "REALTIME" | "VERTEX_BATCH"
                          )
                        }
                        options={[
                          { value: "REALTIME", label: "Realtime Grading" },
                          { value: "VERTEX_BATCH", label: "Vertex Batch (50% off)" },
                        ]}
                        className="w-full sm:w-52"
                      />
                    </SettingRow>

                    <SettingRow
                      title="Default Vertex Batch Model"
                      description="Model pre-selected on new exams and batch evaluations."
                      isRootOnly
                      isCustomized={isCustomized("default_vertex_batch_model")}
                      locked={isLocked("default_vertex_batch_model")}
                    >
                      <AppleSelect
                        value={draft.default_vertex_batch_model}
                        disabled={isLocked("default_vertex_batch_model")}
                        onChange={(val) =>
                          setField(
                            "default_vertex_batch_model",
                            val as "gemini-3.8-flash" | "gemini-3-flash-preview"
                          )
                        }
                        options={[
                          { value: "gemini-3.8-flash", label: "Gemini 3.8 Flash" },
                          {
                            value: "gemini-3-flash-preview",
                            label: "Gemini 3 Flash Preview",
                          },
                        ]}
                        className="w-full sm:w-52"
                      />
                    </SettingRow>

                    <SettingRow
                      title="Submission Retention TTL (Days)"
                      description="Number of days graded PDFs remain stored before automated R2/storage purge."
                      hint="Applies prospectively to newly graded or published papers (7–730 days)."
                      isRootOnly
                      isCustomized={isCustomized("submission_retention_days")}
                      locked={isLocked("submission_retention_days")}
                    >
                      <div className="flex items-center gap-2">
                        <input
                          type="number"
                          min={7}
                          max={730}
                          disabled={isLocked("submission_retention_days")}
                          value={draft.submission_retention_days}
                          onChange={(e) =>
                            setField(
                              "submission_retention_days",
                              Math.round(Number(e.target.value))
                            )
                          }
                          className="w-24 px-3 py-1.5 rounded-xs border border-hairline bg-surface text-sm font-mono text-ink text-right tabular-nums focus:outline-none focus:border-primary disabled:opacity-50"
                        />
                        <span className="text-xs text-ink-muted">days</span>
                      </div>
                    </SettingRow>

                    <SettingRow
                      title="Student Google Drive Backup (BYOS)"
                      description="Allow students to connect their personal Google Drive for automatic backup of graded sheets."
                      isRootOnly
                      isCustomized={isCustomized("byos_google_drive_enabled")}
                      locked={isLocked("byos_google_drive_enabled")}
                    >
                      <ToggleSwitch
                        label="Student Google Drive Backup"
                        checked={draft.byos_google_drive_enabled}
                        disabled={isLocked("byos_google_drive_enabled")}
                        onChange={(v) => setField("byos_google_drive_enabled", v)}
                      />
                    </SettingRow>
                  </>
                )}

                {activeSection === "mark-ai" && (
                  <>
                    <SettingRow
                      title="Mark AI Tutor"
                      description="Enable or disable the floating Mark AI assistant for students and staff in this institute."
                      hint="Root Admins always bypass this gate for diagnostics."
                      isRootOnly
                      isCustomized={isCustomized("mark_ai_enabled")}
                      locked={isLocked("mark_ai_enabled")}
                    >
                      <ToggleSwitch
                        label="Mark AI Tutor"
                        checked={draft.mark_ai_enabled}
                        disabled={isLocked("mark_ai_enabled")}
                        onChange={(v) => setField("mark_ai_enabled", v)}
                      />
                    </SettingRow>

                    <SettingRow
                      title="Default Chat Detail Level"
                      description="Default depth of rubric explanation Mark AI exposes on newly created exams."
                      isCustomized={isCustomized("mark_ai_default_detail_level")}
                      locked={isLocked("mark_ai_default_detail_level")}
                    >
                      <AppleSelect
                        value={draft.mark_ai_default_detail_level}
                        disabled={isLocked("mark_ai_default_detail_level")}
                        onChange={(val) =>
                          setField(
                            "mark_ai_default_detail_level",
                            val as "SCORES_ONLY" | "CRITERIA" | "FULL_RUBRIC"
                          )
                        }
                        options={[
                          { value: "SCORES_ONLY", label: "Scores Only" },
                          { value: "CRITERIA", label: "Criteria Breakdown" },
                          { value: "FULL_RUBRIC", label: "Full Rubric" },
                        ]}
                        className="w-full sm:w-52"
                      />
                    </SettingRow>

                    <SettingRow
                      title="Lock Mark AI During Exam Window"
                      description="Automatically pause Mark AI chat for students while an active submission window is open."
                      isCustomized={isCustomized("mark_ai_lock_during_exam_window")}
                      locked={isLocked("mark_ai_lock_during_exam_window")}
                    >
                      <ToggleSwitch
                        label="Lock Mark AI During Exam Window"
                        checked={draft.mark_ai_lock_during_exam_window}
                        disabled={isLocked("mark_ai_lock_during_exam_window")}
                        onChange={(v) =>
                          setField("mark_ai_lock_during_exam_window", v)
                        }
                      />
                    </SettingRow>

                    <SettingRow
                      title="Knowledge Base Retrieval (RAG)"
                      description="Allow Mark AI to embed queries and cite uploaded syllabus/reference documents."
                      isRootOnly
                      isCustomized={isCustomized("kb_enabled")}
                      locked={isLocked("kb_enabled")}
                    >
                      <ToggleSwitch
                        label="Knowledge Base Retrieval"
                        checked={draft.kb_enabled}
                        disabled={isLocked("kb_enabled")}
                        onChange={(v) => setField("kb_enabled", v)}
                      />
                    </SettingRow>

                    <SettingRow
                      title="Max Private KB Documents"
                      description="Maximum number of institute-private KB files stored for this institute."
                      hint="Range: 1–200 documents (shared library & global policy docs don't count)."
                      isRootOnly
                      isCustomized={isCustomized("kb_max_documents")}
                      locked={isLocked("kb_max_documents")}
                    >
                      <div className="flex items-center gap-2">
                        <input
                          type="number"
                          min={1}
                          max={200}
                          disabled={isLocked("kb_max_documents")}
                          value={draft.kb_max_documents}
                          onChange={(e) =>
                            setField(
                              "kb_max_documents",
                              Math.round(Number(e.target.value))
                            )
                          }
                          className="w-24 px-3 py-1.5 rounded-xs border border-hairline bg-surface text-sm font-mono text-ink text-right tabular-nums focus:outline-none focus:border-primary disabled:opacity-50"
                        />
                        <span className="text-xs text-ink-muted">docs</span>
                      </div>
                    </SettingRow>

                    <SettingRow
                      title="Max KB File Size (MB)"
                      description="Maximum upload size allowed per private KB document."
                      hint="Range: 1–50 MB."
                      isRootOnly
                      isCustomized={isCustomized("kb_max_file_size_mb")}
                      locked={isLocked("kb_max_file_size_mb")}
                    >
                      <div className="flex items-center gap-2">
                        <input
                          type="number"
                          min={1}
                          max={50}
                          disabled={isLocked("kb_max_file_size_mb")}
                          value={draft.kb_max_file_size_mb}
                          onChange={(e) =>
                            setField(
                              "kb_max_file_size_mb",
                              Math.round(Number(e.target.value))
                            )
                          }
                          className="w-24 px-3 py-1.5 rounded-xs border border-hairline bg-surface text-sm font-mono text-ink text-right tabular-nums focus:outline-none focus:border-primary disabled:opacity-50"
                        />
                        <span className="text-xs text-ink-muted">MB</span>
                      </div>
                    </SettingRow>
                  </>
                )}

                {activeSection === "exams" && (
                  <>
                    <SettingRow
                      title="Default Submission Window Duration"
                      description="Pre-selected timer duration when faculty open or reopen an exam submission window."
                      hint="Range: 5–240 minutes."
                      isCustomized={isCustomized("default_window_duration_minutes")}
                      locked={isLocked("default_window_duration_minutes")}
                    >
                      <div className="flex items-center gap-2">
                        <input
                          type="number"
                          min={5}
                          max={240}
                          disabled={isLocked("default_window_duration_minutes")}
                          value={draft.default_window_duration_minutes}
                          onChange={(e) =>
                            setField(
                              "default_window_duration_minutes",
                              Math.round(Number(e.target.value))
                            )
                          }
                          className="w-24 px-3 py-1.5 rounded-xs border border-hairline bg-surface text-sm font-mono text-ink text-right tabular-nums focus:outline-none focus:border-primary disabled:opacity-50"
                        />
                        <span className="text-xs text-ink-muted">mins</span>
                      </div>
                    </SettingRow>

                    <SettingRow
                      title="Silent Replacement Grace Window"
                      description="How long after their initial upload a student can silently replace an answer sheet while the window stays open."
                      hint="Set to 0 to completely disable replacements after initial submission (1–60 mins enables silent grace)."
                      isCustomized={isCustomized("student_replacement_grace_minutes")}
                      locked={isLocked("student_replacement_grace_minutes")}
                    >
                      <div className="flex items-center gap-2">
                        <input
                          type="number"
                          min={0}
                          max={60}
                          disabled={isLocked("student_replacement_grace_minutes")}
                          value={draft.student_replacement_grace_minutes}
                          onChange={(e) =>
                            setField(
                              "student_replacement_grace_minutes",
                              Math.round(Number(e.target.value))
                            )
                          }
                          className="w-24 px-3 py-1.5 rounded-xs border border-hairline bg-surface text-sm font-mono text-ink text-right tabular-nums focus:outline-none focus:border-primary disabled:opacity-50"
                        />
                        <span className="text-xs text-ink-muted">mins</span>
                      </div>
                    </SettingRow>

                    <SettingRow
                      title="QR Batch Self-Onboarding"
                      description="Allow faculty to generate time-limited onboarding QR links for instant student registration."
                      hint="Existing active links can still be viewed or revoked after disabling."
                      isCustomized={isCustomized("qr_onboarding_enabled")}
                      locked={isLocked("qr_onboarding_enabled")}
                    >
                      <ToggleSwitch
                        label="QR Batch Self-Onboarding"
                        checked={draft.qr_onboarding_enabled}
                        disabled={isLocked("qr_onboarding_enabled")}
                        onChange={(v) => setField("qr_onboarding_enabled", v)}
                      />
                    </SettingRow>
                  </>
                )}

                {activeSection === "revaluation" && (
                  <>
                    <SettingRow
                      title="Student Revaluation Appeals"
                      description="Allow students to submit per-question revaluation requests after results are published."
                      isCustomized={isCustomized("revaluation_enabled")}
                      locked={isLocked("revaluation_enabled")}
                    >
                      <ToggleSwitch
                        label="Student Revaluation Appeals"
                        checked={draft.revaluation_enabled}
                        disabled={isLocked("revaluation_enabled")}
                        onChange={(v) => setField("revaluation_enabled", v)}
                      />
                    </SettingRow>

                    <SettingRow
                      title="Revaluation Window (Days)"
                      description="Number of days after result publication during which students can raise an appeal."
                      hint="Range: 1–60 days."
                      isCustomized={isCustomized("revaluation_window_days")}
                      locked={isLocked("revaluation_window_days")}
                    >
                      <div className="flex items-center gap-2">
                        <input
                          type="number"
                          min={1}
                          max={60}
                          disabled={isLocked("revaluation_window_days")}
                          value={draft.revaluation_window_days}
                          onChange={(e) =>
                            setField(
                              "revaluation_window_days",
                              Math.round(Number(e.target.value))
                            )
                          }
                          className="w-24 px-3 py-1.5 rounded-xs border border-hairline bg-surface text-sm font-mono text-ink text-right tabular-nums focus:outline-none focus:border-primary disabled:opacity-50"
                        />
                        <span className="text-xs text-ink-muted">days</span>
                      </div>
                    </SettingRow>

                    <SettingRow
                      title="Pass Percentage Cutoff"
                      description="Minimum score % counted as Passing across analytics snapshots, at-risk lists, and exam filters."
                      hint="Changing this invalidates cached analytics snapshots so stats recompute cleanly (10–90%)."
                      isCustomized={isCustomized("pass_percentage")}
                      locked={isLocked("pass_percentage")}
                    >
                      <div className="flex items-center gap-2">
                        <input
                          type="number"
                          min={10}
                          max={90}
                          step={0.5}
                          disabled={isLocked("pass_percentage")}
                          value={draft.pass_percentage}
                          onChange={(e) =>
                            setField("pass_percentage", Number(e.target.value))
                          }
                          className="w-24 px-3 py-1.5 rounded-xs border border-hairline bg-surface text-sm font-mono text-ink text-right tabular-nums focus:outline-none focus:border-primary disabled:opacity-50"
                        />
                        <span className="text-xs text-ink-muted">%</span>
                      </div>
                    </SettingRow>

                    <SettingRow
                      title="Distinction Percentage Cutoff"
                      description="Minimum score % counted as Distinction across standings, brackets, and mastery indicators."
                      hint="Must be strictly greater than Pass Percentage (50–100%)."
                      isCustomized={isCustomized("distinction_percentage")}
                      locked={isLocked("distinction_percentage")}
                    >
                      <div className="flex items-center gap-2">
                        <input
                          type="number"
                          min={50}
                          max={100}
                          step={0.5}
                          disabled={isLocked("distinction_percentage")}
                          value={draft.distinction_percentage}
                          onChange={(e) =>
                            setField("distinction_percentage", Number(e.target.value))
                          }
                          className="w-24 px-3 py-1.5 rounded-xs border border-hairline bg-surface text-sm font-mono text-ink text-right tabular-nums focus:outline-none focus:border-primary disabled:opacity-50"
                        />
                        <span className="text-xs text-ink-muted">%</span>
                      </div>
                    </SettingRow>
                  </>
                )}

                {activeSection === "portals" && (
                  <>
                    <SettingRow
                      title="Parent Portal Access"
                      description="Enable or disable parent sign-in, lookup, and read-only progress dashboards."
                      hint="Disabling also suppresses the missing parent phone banner for students."
                      isRootOnly
                      isCustomized={isCustomized("parent_portal_enabled")}
                      locked={isLocked("parent_portal_enabled")}
                    >
                      <ToggleSwitch
                        label="Parent Portal Access"
                        checked={draft.parent_portal_enabled}
                        disabled={isLocked("parent_portal_enabled")}
                        onChange={(v) => setField("parent_portal_enabled", v)}
                      />
                    </SettingRow>

                    <SettingRow
                      title="Students Can Edit Parent Phone"
                      description="Allow students to add or update their linked parent mobile number from their own portal."
                      hint="Disabling suppresses the missing parent phone prompt banner."
                      isCustomized={isCustomized("student_can_edit_parent_phone")}
                      locked={isLocked("student_can_edit_parent_phone")}
                    >
                      <ToggleSwitch
                        label="Students Can Edit Parent Phone"
                        checked={draft.student_can_edit_parent_phone}
                        disabled={isLocked("student_can_edit_parent_phone")}
                        onChange={(v) =>
                          setField("student_can_edit_parent_phone", v)
                        }
                      />
                    </SettingRow>

                    <SettingRow
                      title="Transactional Emails (Brevo)"
                      description="Enable outbound OTP verification and security link emails. When off, password resets route straight to Branch Manager approval."
                      isRootOnly
                      isCustomized={isCustomized("transactional_emails_enabled")}
                      locked={isLocked("transactional_emails_enabled")}
                    >
                      <ToggleSwitch
                        label="Transactional Emails"
                        checked={draft.transactional_emails_enabled}
                        disabled={isLocked("transactional_emails_enabled")}
                        onChange={(v) =>
                          setField("transactional_emails_enabled", v)
                        }
                      />
                    </SettingRow>
                  </>
                )}
              </div>

              {/* Audit Metadata Footer */}
              <div className="px-4 sm:px-5 py-3 border-t border-hairline bg-canvas-soft/40 flex flex-wrap items-center justify-between gap-2 text-[11px] text-ink-muted">
                <span className="inline-flex items-center gap-1.5">
                  <CheckCircle2 className="h-3.5 w-3.5 text-emerald-500 shrink-0" />
                  <span>Changes take effect immediately with 60s cache invalidation.</span>
                </span>
                {settingsRes.updated_at && (
                  <span>
                    Last updated{" "}
                    <strong className="font-medium text-ink-secondary">
                      {new Date(settingsRes.updated_at).toLocaleString()}
                    </strong>
                    {settingsRes.updated_by_name
                      ? ` by ${settingsRes.updated_by_name}`
                      : ""}
                  </span>
                )}
              </div>
            </section>

            {activeSection === "mark-ai" && activeInstituteId && (
              <InstituteKbManager
                key={activeInstituteId}
                instituteId={activeInstituteId}
                instituteName={settingsRes.institute.name}
                isRootAdmin={isRootAdmin}
                kbEnabled={draft.kb_enabled}
                maxDocuments={draft.kb_max_documents}
                maxFileSizeMb={draft.kb_max_file_size_mb}
              />
            )}
            </div>
          </div>

          {/* Sticky Bottom Unsaved Changes Bar */}
          {isDirty && (
            <div className="fixed bottom-4 left-4 right-4 md:left-auto md:right-8 z-40 max-w-xl md:ml-auto">
              <div className="notion-card shadow-notion-modal border-primary/40 px-4 py-3 flex flex-wrap items-center justify-between gap-3 bg-surface/95 backdrop-blur-md">
                <div className="flex items-center gap-2 text-xs font-medium text-ink">
                  <span className="h-2 w-2 rounded-full bg-primary shrink-0" />
                  <span className="tabular-nums">
                    {dirtyKeys.length} unsaved change
                    {dirtyKeys.length === 1 ? "" : "s"}
                  </span>
                </div>
                <div className="flex items-center gap-2">
                  <button
                    type="button"
                    onClick={handleDiscard}
                    disabled={saving}
                    className="notion-btn-utility min-h-0 h-8 px-3 text-xs disabled:opacity-50"
                  >
                    Discard
                  </button>
                  <button
                    type="button"
                    onClick={handleSave}
                    disabled={saving || Boolean(validationError)}
                    className="notion-btn-primary min-h-0 h-8 px-3.5 text-xs disabled:opacity-50"
                  >
                    {saving ? (
                      <Loader2 className="h-3.5 w-3.5 animate-spin shrink-0" />
                    ) : (
                      <Save className="h-3.5 w-3.5 shrink-0" />
                    )}
                    <span>{saving ? "Saving..." : "Save Changes"}</span>
                  </button>
                </div>
              </div>
            </div>
          )}
        </>
      )}
    </div>
  );
}

export default function InstituteSettingsPage() {
  return (
    <Suspense
      fallback={
        <div className="max-w-6xl mx-auto space-y-6 pb-24">
          <Skeleton className="h-16 w-full rounded-lg" />
          <Skeleton className="h-20 w-full rounded-lg" />
          <Skeleton className="h-96 w-full rounded-lg" />
        </div>
      }
    >
      <InstituteSettingsContent />
    </Suspense>
  );
}
