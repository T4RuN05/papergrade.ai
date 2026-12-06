"use client";

import React, { useCallback, useEffect, useMemo, useState } from "react";
import Link from "next/link";
import {
  AlertTriangle,
  BellRing,
  ChevronRight,
  Download,
  GraduationCap,
  Loader2,
  LogOut,
  RefreshCw,
  X,
} from "lucide-react";
import { api, getAuthToken, getStoredUser } from "@/lib/api";
import { useNotifications } from "@/lib/NotificationContext";
import { formatExamDate } from "@/lib/dateFormat";
import { PersonAvatar } from "@/components/PersonAvatar";
import { AnimatedNumber, NumberFlowGroup } from "@/components/ui";
import {
  LostMarksBarChart,
  TrajectoryLineChart,
} from "@/components/analytics/RechartsAnalytics";

function ScoreBar({ value, max, tone = "primary" }: { value?: number | null; max?: number | null; tone?: "primary" | "muted" }) {
  const pct = max && value != null ? Math.max(0, Math.min(100, (Number(value) / Number(max)) * 100)) : 0;
  const [barMounted, setBarMounted] = useState(false);
  useEffect(() => {
    const id = requestAnimationFrame(() => setBarMounted(true));
    return () => cancelAnimationFrame(id);
  }, []);
  return (
    <div className="h-1.5 w-full rounded-full bg-canvas-soft border border-hairline overflow-hidden">
      <div
        className={`h-full rounded-full transition-[width] duration-700 ease-[cubic-bezier(0.22,1,0.36,1)] ${tone === "primary" ? "bg-primary" : "bg-ink-faint"}`}
        style={{ width: `${barMounted ? pct : 0}%` }}
      />
    </div>
  );
}

export default function ParentPortalPage() {
  const [data, setData] = useState<any>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [studentId, setStudentId] = useState<string | undefined>(undefined);
  const [showInstallCard, setShowInstallCard] = useState(true);
  const [userName, setUserName] = useState<string>("");

  const { permission, requestPermission } = useNotifications();

  useEffect(() => {
    if (!getAuthToken()) {
      window.location.replace("/parent/login");
      return;
    }
    const stored = getStoredUser();
    if (stored?.role && stored.role !== "PARENT") {
      window.location.replace(stored.role === "STUDENT" ? "/student/portal" : "/overview");
      return;
    }
    setUserName(stored?.full_name || "");
  }, []);

  const [portalTab, setPortalTab] = useState<"overview" | "results" | "analytics">(() => {
    if (typeof window !== "undefined") {
      const q = new URLSearchParams(window.location.search).get("tab");
      if (q === "overview" || q === "results" || q === "analytics") return q;
      const saved = sessionStorage.getItem("parent_portal_tab");
      if (saved === "overview" || saved === "results" || saved === "analytics") return saved;
    }
    return "overview";
  });
  const selectTab = useCallback((next: "overview" | "results" | "analytics") => {
    setPortalTab(next);
    if (typeof navigator !== "undefined" && typeof navigator.vibrate === "function") {
      try {
        navigator.vibrate(10);
      } catch {}
    }
    if (typeof window !== "undefined") {
      sessionStorage.setItem("parent_portal_tab", next);
      const url = new URL(window.location.href);
      url.searchParams.set("tab", next);
      window.history.replaceState({}, "", url.toString());
    }
  }, []);
  const [visibleCount, setVisibleCount] = useState(10);
  const loadMoreRef = React.useRef<HTMLDivElement | null>(null);
  const [parentAnalytics, setParentAnalytics] = useState<any>(null);
  const [analyticsError, setAnalyticsError] = useState<string | null>(null);
  const [parentAi, setParentAi] = useState<any>(null);
  const [parentLang, setParentLang] = useState<"en" | "hi" | "mr">("en");
  const touchStartRef = React.useRef<{ x: number; y: number } | null>(null);

  useEffect(() => {
    if (!studentId || portalTab !== "analytics") return;
    api
      .getAiOverview({ scope_type: "PARENT_EXAM", scope_id: studentId, lang: parentLang })
      .then(setParentAi)
      .catch(() => null);
  }, [studentId, portalTab, parentLang]);

  const tabIndex = portalTab === "overview" ? 0 : portalTab === "results" ? 1 : 2;
  const handleTouchStart = (e: React.TouchEvent) => {
    const t = e.touches[0];
    if (t) touchStartRef.current = { x: t.clientX, y: t.clientY };
  };
  const handleTouchEnd = (e: React.TouchEvent) => {
    if (!touchStartRef.current) return;
    const t = e.changedTouches[0];
    if (!t) return;
    const dx = t.clientX - touchStartRef.current.x;
    const dy = t.clientY - touchStartRef.current.y;
    touchStartRef.current = null;
    if (Math.abs(dx) < 48 || Math.abs(dx) < Math.abs(dy) * 1.2) return;
    const order: Array<"overview" | "results" | "analytics"> = ["overview", "results", "analytics"];
    const nextIdx = dx < 0 ? Math.min(2, tabIndex + 1) : Math.max(0, tabIndex - 1);
    selectTab(order[nextIdx]);
  };

  const load = useCallback(async (sid?: string) => {
    setLoading(true);
    setError(null);
    try {
      const res = await api.getParentPortalState(sid);
      setData(res);
      const activeId = res?.active_student?.id;
      if (activeId) {
        setStudentId(activeId);
        setAnalyticsError(null);
        api
          .getParentAnalytics(activeId)
          .then(setParentAnalytics)
          .catch((e: any) => {
            setAnalyticsError(e?.message || "Could not load analytics.");
            return null;
          });
      }
    } catch (err: any) {
      const msg = err?.message || "Could not load the parent portal.";
      if (err?.status === 401 || /unauthor/i.test(msg)) {
        window.location.replace("/parent/login");
        return;
      }
      setError(msg);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    load(studentId);
    // Run once on mount; switching children reloads explicitly.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const kpis = data?.summary_kpis || {};
  const linked: any[] = data?.linked_students || [];
  const recent: any[] = data?.recent_exams || [];

  useEffect(() => {
    if (portalTab !== "results" || visibleCount >= recent.length) return;
    const el = loadMoreRef.current;
    if (!el || typeof IntersectionObserver === "undefined") return;
    const obs = new IntersectionObserver(
      (entries) => {
        if (entries[0]?.isIntersecting) {
          setVisibleCount((c) => Math.min(recent.length, c + 10));
        }
      },
      { rootMargin: "120px" }
    );
    obs.observe(el);
    return () => obs.disconnect();
  }, [portalTab, visibleCount, recent.length]);
  const trends: any[] = data?.subject_trends || [];

  const averageText = useMemo(
    () => (kpis.overall_average_pct != null ? `${Number(kpis.overall_average_pct).toFixed(1)}%` : "—"),
    [kpis.overall_average_pct]
  );
  const batchAverageText = useMemo(
    () => (kpis.batch_average_pct != null ? `${Number(kpis.batch_average_pct).toFixed(1)}%` : "—"),
    [kpis.batch_average_pct]
  );

  const handleSignOut = () => {
    api.logout();
    window.location.replace("/parent/login");
  };

  const handleChildChange = (value: string) => {
    setStudentId(value);
    load(value);
  };

  return (
    <div className="max-w-4xl mx-auto px-4 sm:px-6 py-6 sm:py-9 space-y-5">
      {/* Header */}
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
        <div className="min-w-0">
          <div className="flex items-center gap-2 text-[11px] font-mono uppercase tracking-wider text-ink-muted font-semibold">
            <GraduationCap className="h-3.5 w-3.5" />
            <span>Parent Portal</span>
          </div>
          <div className="flex items-center gap-2.5 mt-1 min-w-0">
            <PersonAvatar
              name={data?.active_student?.full_name}
              src={data?.active_student?.avatar_url}
              size={38}
            />
            <h1 className="notion-heading-2 text-xl sm:text-2xl text-ink truncate">
              {data?.active_student?.full_name || "Your child's results"}
            </h1>
          </div>
          <p className="text-xs text-ink-muted mt-2">
            {[data?.active_student?.batch_name, data?.active_student?.branch_name].filter(Boolean).join(" · ") ||
              "Read-only academic view"}
            {userName ? ` · ${userName}` : ""}
          </p>
        </div>
      </div>

      {linked.length > 1 && (
        <div className="flex items-center gap-2 overflow-x-auto pb-0.5 -mx-1 px-1">
          {linked.map((s: any) => {
            const isActive = (studentId || data?.active_student?.id) === s.id;
            return (
              <button
                key={s.id}
                type="button"
                onClick={() => handleChildChange(s.id)}
                className={`inline-flex items-center gap-2 rounded-full border px-2 py-1 text-xs font-medium whitespace-nowrap transition-colors ${
                  isActive
                    ? "border-primary bg-primary/5 text-ink"
                    : "border-hairline bg-surface text-ink-secondary hover:text-ink"
                }`}
              >
                <PersonAvatar name={s.full_name} src={s.avatar_url} size={22} />
                <span>{s.full_name}</span>
              </button>
            );
          })}
        </div>
      )}

      {/* PWA / alert banner */}
      {showInstallCard && permission !== "granted" && (
        <div className="rounded-lg border border-hairline bg-surface p-3.5 flex items-start gap-3">
          <div className="h-8 w-8 rounded-full bg-primary/10 border border-primary/20 flex items-center justify-center text-primary shrink-0">
            <BellRing className="h-4 w-4" />
          </div>
          <div className="min-w-0 flex-1">
            <p className="text-xs font-semibold text-ink">Get instant marks on your phone</p>
            <p className="text-[11px] text-ink-muted leading-relaxed mt-0.5">
              Install PaperGrade on your home screen and enable alerts so you know the moment a result is published.
            </p>
            <button
              type="button"
              onClick={() => requestPermission()}
              className="mt-2 text-[11px] font-semibold text-primary hover:underline"
            >
              Enable alerts
            </button>
          </div>
          <button type="button" onClick={() => setShowInstallCard(false)} className="p-1 text-ink-faint hover:text-ink" aria-label="Dismiss">
            <X className="h-3.5 w-3.5" />
          </button>
        </div>
      )}

      {error && (
        <div className="rounded-lg border border-red-200 bg-red-50 px-4 py-3 text-xs text-red-700 dark:border-[#4a2222] dark:bg-[#2a1313] dark:text-[#f28b82] flex items-center gap-2">
          <AlertTriangle className="h-4 w-4 shrink-0" />
          <span className="flex-1">{error}</span>
          <button type="button" onClick={() => load(studentId)} className="font-semibold hover:underline">
            Retry
          </button>
        </div>
      )}

      {/* 3-Tab Sliding Pill Switcher (Notion Design Theme) */}
      <div className="relative grid grid-cols-3 rounded-lg border border-hairline bg-canvas-soft p-1">
        <div
          className="absolute top-1 bottom-1 left-1 w-[calc((100%-0.5rem)/3)] rounded-md bg-surface border border-hairline shadow-xs transition-transform duration-300 ease-[cubic-bezier(0.22,1,0.36,1)]"
          style={{ transform: `translate3d(${tabIndex * 100}%, 0, 0)` }}
          aria-hidden="true"
        />
        {(
          [
            { id: "overview", label: "Overview" },
            { id: "results", label: "Results" },
            { id: "analytics", label: "Analytics" },
          ] as const
        ).map((t) => (
          <button
            key={t.id}
            type="button"
            onClick={() => selectTab(t.id)}
            className={`relative z-10 py-1.5 text-xs font-medium text-center transition-colors ${
              portalTab === t.id ? "text-ink font-semibold" : "text-ink-muted hover:text-ink"
            }`}
          >
            {t.label}
          </button>
        ))}
      </div>

      {/* Swipeable 3-Pane Horizontal Track */}
      <div
        className="overflow-hidden"
        onTouchStart={handleTouchStart}
        onTouchEnd={handleTouchEnd}
      >
        <div
          className="flex w-[300%] transition-transform duration-300 ease-[cubic-bezier(0.22,1,0.36,1)] will-change-transform items-start"
          style={{ transform: `translate3d(-${tabIndex * 33.333333}%, 0, 0)` }}
        >
          {/* PANE 1: OVERVIEW */}
          <div className={`w-1/3 shrink-0 space-y-4 pr-1 ${portalTab !== "overview" ? "max-h-0 overflow-hidden" : ""}`}>

      {/* KPI strip */}
      <NumberFlowGroup>
        <div className="grid grid-cols-2 sm:grid-cols-4 gap-2.5">
          <div className="notion-card rounded-lg p-3.5">
            <p className="text-[11px] text-ink-muted font-medium">Overall average</p>
            <p className="font-mono tabular-nums text-lg font-semibold text-ink mt-1">
              {kpis.average_pct != null ? (
                <AnimatedNumber value={Number(kpis.average_pct)} format={{ maximumFractionDigits: 1 }} suffix="%" />
              ) : (
                "—"
              )}
            </p>
            <p className="text-[10.5px] text-ink-muted mt-0.5">Batch {batchAverageText}</p>
          </div>
          <div className="notion-card rounded-lg p-3.5">
            <p className="text-[11px] text-ink-muted font-medium">Tests submitted</p>
            <p className="font-mono tabular-nums text-lg font-semibold text-ink mt-1">
              {loading && !data ? "—" : <AnimatedNumber value={Number(kpis.exams_submitted ?? 0)} />}
            </p>
            <p className="text-[10.5px] text-ink-muted mt-0.5">of {kpis.exams_conducted ?? 0} conducted</p>
          </div>
          <div className="notion-card rounded-lg p-3.5">
            <p className="text-[11px] text-ink-muted font-medium">Tests missed</p>
            <p
              className={`font-mono tabular-nums text-lg font-semibold mt-1 ${
                (kpis.exams_missed || 0) > 0 ? "text-rose-600 dark:text-rose-400" : "text-ink"
              }`}
            >
              {loading && !data ? "—" : <AnimatedNumber value={Number(kpis.exams_missed ?? 0)} />}
            </p>
            <p className="text-[10.5px] text-ink-muted mt-0.5">within published exams</p>
          </div>
          <div className="notion-card rounded-lg p-3.5">
            <p className="text-[11px] text-ink-muted font-medium">Subjects tracked</p>
            <p className="font-mono tabular-nums text-lg font-semibold text-ink mt-1">
              <AnimatedNumber value={trends.length} />
            </p>
            <p className="text-[10.5px] text-ink-muted mt-0.5">published so far</p>
          </div>
        </div>
      </NumberFlowGroup>

      {/* Subject trends */}
      {trends.length > 0 && (
        <div className="notion-card rounded-lg p-4 space-y-3">
          <div className="flex items-center justify-between">
            <h2 className="text-xs font-semibold text-ink">Subject-wise performance</h2>
            <span className="text-[10.5px] text-ink-muted">Child vs batch average</span>
          </div>
          <div className="space-y-2.5">
            {trends.map((trend: any) => {
              const latest = [...(trend.points || [])].reverse().find((p: any) => p.student_pct != null);
              return (
                <div key={trend.subject} className="space-y-1">
                  <div className="flex items-center justify-between text-[11px]">
                    <span className="text-ink font-medium truncate">{trend.subject}</span>
                    <span className="font-mono tabular-nums text-ink-secondary shrink-0">
                      {latest?.student_pct != null ? `${Number(latest.student_pct).toFixed(1)}%` : "—"}
                      {latest?.batch_avg_pct != null && (
                        <span className="text-ink-faint"> · batch {Number(latest.batch_avg_pct).toFixed(1)}%</span>
                      )}
                    </span>
                  </div>
                  <ScoreBar value={latest?.student_pct} max={100} />
                </div>
              );
            })}
            {visibleCount < recent.length && (
              <div
                ref={loadMoreRef}
                className="py-3 text-center text-[11px] text-ink-muted"
              >
                Loading more results…
              </div>
            )}
          </div>
        </div>
      )}

      {/* PANE 2: RESULTS */}
      </div>
      <div className={`w-1/3 shrink-0 space-y-4 px-0.5 ${portalTab !== "results" ? "max-h-0 overflow-hidden" : ""}`}>
      {/* Published exams */}
      <div className="notion-card rounded-lg p-4 space-y-3">
        <div className="flex items-center justify-between">
          <h2 className="text-xs font-semibold text-ink">Published exams</h2>
          {loading && <Loader2 className="h-3.5 w-3.5 animate-spin text-ink-muted" />}
        </div>

        {loading && !data ? (
          <div className="space-y-2">
            {[1, 2, 3].map((i) => (
              <div key={i} className="h-16 rounded-md border border-hairline bg-canvas-soft animate-pulse" />
            ))}
          </div>
        ) : recent.length === 0 ? (
          <div className="py-8 text-center space-y-1">
            <p className="text-xs font-semibold text-ink">No published results yet</p>
            <p className="text-[11px] text-ink-muted">
              Marks appear here as soon as the branch publishes an exam.
            </p>
          </div>
        ) : (
          <div className="divide-y divide-hairline">
            {recent.slice(0, visibleCount).map((exam: any) => {
              const clickable = Boolean(exam.submission_id) && exam.status === "GRADED";
              const pct = exam.percentage != null ? Number(exam.percentage) : null;
              const days = exam.retention_expires_at
                ? Math.max(
                    0,
                    Math.ceil((new Date(exam.retention_expires_at).getTime() - Date.now()) / 86_400_000)
                  )
                : null;

              const body = (
                <div className="flex items-center justify-between gap-3 py-3">
                  <div className="min-w-0 flex-1">
                    <div className="flex items-center gap-2 flex-wrap">
                      <span className="text-xs font-semibold text-ink truncate">{exam.title}</span>
                      <span
                        className={`text-[10px] font-medium px-1.5 py-0.5 rounded-full border border-hairline ${
                          exam.status === "GRADED"
                            ? "text-emerald-700 dark:text-emerald-300 bg-emerald-50/60 dark:bg-[#10241a]"
                            : exam.status === "MISSED"
                            ? "text-rose-700 dark:text-rose-300 bg-rose-50/60 dark:bg-[#2a1313]"
                            : "text-ink-secondary bg-canvas-soft"
                        }`}
                      >
                        {exam.status === "GRADED" ? "Graded" : exam.status === "MISSED" ? "Missed" : "Pending"}
                      </span>
                    </div>
                    <p className="text-[11px] text-ink-muted mt-0.5 truncate">
                      {exam.subject}
                      {formatExamDate(exam.exam_date) ? ` · ${formatExamDate(exam.exam_date)}` : ""}
                    </p>
                    {days != null && !exam.is_document_purged && (
                      <p className="text-[10.5px] text-amber-700 dark:text-amber-400 mt-0.5">
                        Checked paper available for {days} more {days === 1 ? "day" : "days"}
                      </p>
                    )}
                  </div>

                  <div className="text-right shrink-0">
                    {pct != null ? (
                      <>
                        <div className="font-mono tabular-nums text-sm font-semibold text-ink">
                          {exam.awarded_marks != null ? Number(exam.awarded_marks).toFixed(1) : "—"}
                          <span className="text-ink-muted font-normal text-[11px]"> / {exam.total_marks}</span>
                        </div>
                        <div className="font-mono tabular-nums text-[11px] text-ink-muted">{pct.toFixed(1)}%</div>
                        {exam.batch_average_pct != null && (
                          <div className="text-[10.5px] text-ink-faint">batch {Number(exam.batch_average_pct).toFixed(1)}%</div>
                        )}
                      </>
                    ) : (
                      <span className="text-[11px] text-ink-muted">—</span>
                    )}
                  </div>

                  {clickable && <ChevronRight className="h-4 w-4 text-ink-faint shrink-0" />}
                </div>
              );

              return clickable ? (
                <Link key={exam.exam_id} href={`/parent/submissions/${exam.submission_id}`} className="block hover:bg-canvas-soft/60 transition-colors -mx-2 px-2 rounded-md">
                  {body}
                </Link>
              ) : (
                <div key={exam.exam_id}>{body}</div>
              );
            })}
            {visibleCount < recent.length && (
              <div
                ref={loadMoreRef}
                className="py-3 text-center text-[11px] text-ink-muted"
              >
                Loading more results…
              </div>
            )}
          </div>
        )}
      </div>

      <div className="rounded-lg border border-hairline bg-canvas-soft p-3.5 text-[11px] text-ink-muted flex items-start gap-2">
        <Download className="h-3.5 w-3.5 shrink-0 mt-0.5" />
        <p className="leading-relaxed">
          Parent access is read-only. Revaluation requests and uploads remain with the student account.
          Checked papers are removed 15 days after publication; marks stay in the academic record.
        </p>
      </div>
          </div>

          {/* PANE 3: ANALYTICS */}
          <div className={`w-1/3 shrink-0 space-y-4 pl-1 ${portalTab !== "analytics" ? "max-h-0 overflow-hidden" : ""}`}>
            {analyticsError && (
              <div className="rounded-lg border border-red-200 bg-red-50 px-4 py-3 text-xs text-red-700 dark:border-[#4a2222] dark:bg-[#2a1313] dark:text-[#f28b82]">
                {analyticsError}
              </div>
            )}
            {parentAi && (
              <div className="notion-card rounded-lg p-4 space-y-2">
                <div className="flex items-center justify-between gap-2">
                  <span className="text-xs font-semibold text-primary">AI Briefing</span>
                  <div className="inline-flex rounded-md border border-hairline bg-canvas-soft p-0.5 gap-0.5">
                    {(
                      [
                        { id: "en", label: "EN" },
                        { id: "hi", label: "हिं" },
                        { id: "mr", label: "मरा" },
                      ] as const
                    ).map((l) => (
                      <button
                        key={l.id}
                        type="button"
                        onClick={() => setParentLang(l.id)}
                        className={`px-2 py-0.5 rounded text-[11px] font-medium transition-colors ${
                          parentLang === l.id ? "bg-surface text-ink shadow-xs" : "text-ink-muted hover:text-ink"
                        }`}
                      >
                        {l.label}
                      </button>
                    ))}
                  </div>
                </div>
                <p className="text-sm font-semibold text-ink">{parentAi.headline}</p>
                <ul className="text-xs text-ink-secondary space-y-1 list-disc pl-4">
                  {(parentAi.bullets || []).map((b: string, i: number) => (
                    <li key={i}>{b}</li>
                  ))}
                </ul>
              </div>
            )}
            <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
              <div className="notion-card rounded-lg p-4 space-y-2">
                <div className="flex items-center justify-between">
                  <h2 className="text-xs font-semibold text-ink">Child vs. Batch Average</h2>
                  {parentAnalytics?.pulse && (
                    <span
                      className={`px-2 py-0.5 rounded-full text-[11px] font-semibold ${
                        parentAnalytics.pulse === "IMPROVING"
                          ? "bg-emerald-500/10 text-emerald-600"
                          : parentAnalytics.pulse === "NEEDS_ATTENTION"
                          ? "bg-rose-500/10 text-rose-600"
                          : "bg-primary/10 text-primary"
                      }`}
                    >
                      {parentAnalytics.pulse.replace("_", " ")}
                    </span>
                  )}
                </div>
                {portalTab === "analytics" && (
                  <TrajectoryLineChart
                    data={parentAnalytics?.trajectory || []}
                    showBatchAverage
                  />
                )}
              </div>

              <div className="notion-card rounded-lg p-4 space-y-2">
                <h2 className="text-xs font-semibold text-ink">Where Marks Were Lost</h2>
                {portalTab === "analytics" && (
                  <LostMarksBarChart data={parentAnalytics?.root_cause_bars || []} />
                )}
              </div>
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}
