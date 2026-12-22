"use client";

import React, { useMemo, useState, useRef, useEffect, useCallback } from "react";
import { AnimatedNumber, FeatureCard, Skeleton } from "@/components/ui";
import {
  StreakCelebrationOverlay,
  getHighestReachedMilestone,
} from "@/components/student/StreakCelebrationOverlay";

export type AttendanceStatus = "published" | "pending" | "absent" | "live";

export interface AttendanceNode {
  key: string;
  examId: string;
  title: string;
  subject: string;
  subjectCode: string;
  dateMs: number;
  shortDate: string;
  fullDate: string;
  status: AttendanceStatus;
  marks?: number | null;
  maxMarks?: number | null;
  percentage?: number | null;
  raw?: any;
}

export interface TestAttendanceTimelineProps {
  submissions: any[];
  activeWindows?: any[];
  userId?: string | null;
  readOnly?: boolean;
  showSubjectFilter?: boolean;
  embedded?: boolean;
  externalSubject?: string;
  isLoading?: boolean;
  autoCelebrate?: boolean;
  onInspectSubmission?: (sub: any) => void;
  onScrollToLiveExam?: (examId: string) => void;
  onRequestAttendanceTab?: () => void;
}

function isAbsentSubmission(s: any): boolean {
  if (!s) return false;
  return (
    s.is_absent === true ||
    s.submission_status === "ABSENT" ||
    s.status === "ABSENT" ||
    String(s.id || "").startsWith("absent_")
  );
}

function isPublishedSubmission(s: any): boolean {
  return (
    s.publication_status === "PUBLISHED" ||
    (s.publication_status !== "UNPUBLISHED" &&
      Boolean(s.exam_is_published || s.is_published))
  );
}

/**
 * Shared chronological consecutive-published streak calculator (stops at any ABSENT exam).
 * Dedupes by exam_id preferring real submissions over synthetic absent rows.
 */
export function computePublishedStreak(submissions: any[]): number {
  const byExam = new Map<string, any>();
  for (const s of submissions || []) {
    if (!s || s.submission_status === "SUPERSEDED") continue;
    const examId = String(s.exam_id || s.id || "");
    if (!examId) continue;
    const prev = byExam.get(examId);
    if (!prev || (isAbsentSubmission(prev) && !isAbsentSubmission(s))) {
      byExam.set(examId, s);
    }
  }
  const rows = Array.from(byExam.values())
    .filter((s) => isAbsentSubmission(s) || isPublishedSubmission(s))
    .map((s) => {
      const rawDate = s.exam_date || s.exam_created_at || s.created_at;
      const ms = rawDate ? new Date(rawDate).getTime() : 0;
      return {
        absent: isAbsentSubmission(s),
        dateMs: Number.isFinite(ms) ? ms : 0,
      };
    })
    .sort((a, b) => a.dateMs - b.dateMs);

  let count = 0;
  for (let i = rows.length - 1; i >= 0; i--) {
    if (rows[i].absent) break;
    count += 1;
  }
  return count;
}

function toSubjectCode(subject: string): string {
  const clean = (subject || "").trim();
  if (!clean) return "EXM";
  const lower = clean.toLowerCase();
  if (lower.startsWith("phys")) return "PHY";
  if (lower.startsWith("chem")) return "CHM";
  if (lower.startsWith("math")) return "MTH";
  if (lower.startsWith("bio")) return "BIO";
  return clean.slice(0, 3).toUpperCase();
}

function formatShortDate(ms: number): string {
  if (!ms || Number.isNaN(ms)) return "—";
  const d = new Date(ms);
  if (Number.isNaN(d.getTime())) return "—";
  return d.toLocaleDateString("en-IN", { day: "numeric", month: "short" });
}

function formatFullDate(ms: number): string {
  if (!ms || Number.isNaN(ms)) return "—";
  const d = new Date(ms);
  if (Number.isNaN(d.getTime())) return "—";
  return d.toLocaleDateString("en-IN", {
    day: "numeric",
    month: "short",
    year: "numeric",
  });
}

function StreakFlameIcon({ active }: { active: boolean }) {
  return (
    <span
      className={`relative inline-flex items-center justify-center shrink-0 w-7 h-7 ${
        active ? "pg-flame-active" : ""
      }`}
      aria-hidden="true"
    >
      <style jsx>{`
        @keyframes pgFlameFlicker {
          0%,
          100% {
            transform: scaleY(1) scaleX(1) rotate(0deg);
          }
          30% {
            transform: scaleY(1.06) scaleX(0.96) rotate(-1.5deg);
          }
          65% {
            transform: scaleY(0.95) scaleX(1.03) rotate(1.5deg);
          }
        }
        @keyframes pgFlameCore {
          0%,
          100% {
            transform: scale(1);
            opacity: 0.95;
          }
          50% {
            transform: scale(1.08, 0.94);
            opacity: 1;
          }
        }
        @keyframes pgEmberFloat {
          0% {
            transform: translateY(0) scale(1);
            opacity: 0.85;
          }
          70% {
            opacity: 0.5;
          }
          100% {
            transform: translateY(-4px) scale(0.55);
            opacity: 0;
          }
        }
        .pg-flame-body {
          transform-origin: 16px 28px;
          animation: pgFlameFlicker 1.35s ease-in-out infinite;
        }
        .pg-flame-core {
          transform-origin: 16px 27px;
          animation: pgFlameCore 1.05s ease-in-out infinite;
        }
        .pg-ember-1 {
          transform-origin: 10px 8px;
          animation: pgEmberFloat 1.6s ease-out infinite;
        }
        .pg-ember-2 {
          transform-origin: 22px 9px;
          animation: pgEmberFloat 1.9s ease-out 0.45s infinite;
        }
        @media (prefers-reduced-motion: reduce) {
          .pg-flame-body,
          .pg-flame-core,
          .pg-ember-1,
          .pg-ember-2 {
            animation: none;
          }
        }
      `}</style>
      <svg
        viewBox="0 0 32 32"
        width="28"
        height="28"
        className={`block transition-all duration-300 ${
          active ? "" : "grayscale"
        }`}
      >
        <defs>
          <linearGradient id="pgFlameOuter" x1="16" y1="2" x2="16" y2="30" gradientUnits="userSpaceOnUse">
            <stop offset="0%" stopColor={active ? "#ffedd5" : "#a1a1aa"} />
            <stop offset="22%" stopColor={active ? "#f97316" : "#8a8a93"} />
            <stop offset="68%" stopColor={active ? "#ea580c" : "#6b7280"} />
            <stop offset="100%" stopColor={active ? "#9a3412" : "#4b5563"} />
          </linearGradient>
          <linearGradient id="pgFlameMid" x1="16" y1="8" x2="16" y2="29" gradientUnits="userSpaceOnUse">
            <stop offset="0%" stopColor={active ? "#fb923c" : "#d4d4d8"} />
            <stop offset="100%" stopColor={active ? "#ea580c" : "#71717a"} />
          </linearGradient>
          <linearGradient id="pgFlameInner" x1="16" y1="12" x2="16" y2="28" gradientUnits="userSpaceOnUse">
            <stop offset="0%" stopColor={active ? "#fef08a" : "#f4f4f5"} />
            <stop offset="65%" stopColor={active ? "#facc15" : "#d4d4d8"} />
            <stop offset="100%" stopColor={active ? "#fb923c" : "#a1a1aa"} />
          </linearGradient>
        </defs>

        {/* Subtle rising embers when active */}
        {active && (
          <>
            <circle className="pg-ember-1" cx="9.6" cy="8.2" r="1.05" fill="#fb923c" />
            <circle className="pg-ember-2" cx="22.8" cy="9.4" r="0.9" fill="#facc15" />
          </>
        )}

        {/* Outer sculpted flame body with side tongues */}
        <path
          className={active ? "pg-flame-body" : ""}
          d="M16 2.6C16 2.6 19.3 6.3 19.8 9.8C20.2 11.4 19.5 12.6 18.8 13.4C20.5 12.4 21.8 10.6 22.1 9.6C24.7 12.5 26.2 16 26.2 19.7C26.2 25.3 21.7 29.4 16 29.4C10.3 29.4 5.8 25.3 5.8 19.7C5.8 15.6 8 12.1 10.7 9.2C10.7 9.2 11.2 11.6 12.5 12.7C11.9 8.7 14.3 5.1 16 2.6Z"
          fill="url(#pgFlameOuter)"
        />

        {/* Secondary layered flame ridge for depth */}
        <path
          className={active ? "pg-flame-body" : ""}
          d="M16 7.4C16 7.4 18.7 10.8 18.9 13.6C20.1 12.9 21 11.8 21.4 11.2C23.1 13.4 24 16.3 24 19.4C24 24 20.5 27.6 16 27.6C11.5 27.6 8 24 8 19.4C8 16.2 9.4 13.5 11.3 11.5C11.6 12.7 12.3 13.6 13.2 14.1C13 11.2 14.5 9.1 16 7.4Z"
          fill="url(#pgFlameMid)"
          opacity={active ? 0.55 : 0.35}
        />

        {/* Inner glowing core */}
        <path
          className={active ? "pg-flame-core" : ""}
          d="M16 12.3C16 12.3 21.1 16.1 21.1 21.1C21.1 24.9 18.9 27.5 16 27.5C13.1 27.5 10.9 24.9 10.9 21.1C10.9 16.8 14.2 13.9 16 12.3Z"
          fill="url(#pgFlameInner)"
        />

        {/* Crisp specular highlight along left inner rim */}
        <path
          d="M12.2 19.8C12.2 17.6 13.5 15.6 14.8 14.4"
          fill="none"
          stroke={active ? "#fef9c3" : "#f4f4f5"}
          strokeWidth="0.9"
          strokeLinecap="round"
          opacity={active ? 0.7 : 0.4}
        />

        {/* Face: sharp determined brows + confident smile when active; neutral when broken */}
        {active ? (
          <g fill="none" stroke="#1c1917" strokeLinecap="round" strokeLinejoin="round">
            {/* Angled determined brows with clear breathing room above eyes */}
            <path d="M10.7 17.2L13.9 18.6" strokeWidth="1.5" />
            <path d="M21.3 17.2L18.1 18.6" strokeWidth="1.5" />
            {/* Crisp wider-set eyes with tiny glint */}
            <circle cx="12.3" cy="20.9" r="1.1" fill="#1c1917" stroke="none" />
            <circle cx="19.7" cy="20.9" r="1.1" fill="#1c1917" stroke="none" />
            <circle cx="11.95" cy="20.55" r="0.32" fill="#fef9c3" stroke="none" />
            <circle cx="19.35" cy="20.55" r="0.32" fill="#fef9c3" stroke="none" />
            {/* Confident warm smile with clear gap below eyes */}
            <path d="M13.1 24.1Q16 26.5 18.9 24.1" strokeWidth="1.45" />
          </g>
        ) : (
          <g fill="none" stroke="#27272a" strokeLinecap="round" strokeLinejoin="round">
            {/* Flat neutral brows */}
            <path d="M10.8 18.1H13.8" strokeWidth="1.35" />
            <path d="M18.2 18.1H21.2" strokeWidth="1.35" />
            {/* Calm wider-set eyes */}
            <circle cx="12.3" cy="21.0" r="1.0" fill="#27272a" stroke="none" />
            <circle cx="19.7" cy="21.0" r="1.0" fill="#27272a" stroke="none" />
            {/* Straight neutral mouth */}
            <path d="M13.5 24.8H18.5" strokeWidth="1.35" />
          </g>
        )}
      </svg>
    </span>
  );
}

export const TestAttendanceTimeline = React.memo(function TestAttendanceTimeline({
  submissions,
  activeWindows = [],
  userId,
  readOnly = false,
  showSubjectFilter = true,
  embedded = false,
  externalSubject,
  isLoading = false,
  autoCelebrate = true,
  onInspectSubmission,
  onScrollToLiveExam,
  onRequestAttendanceTab,
}: TestAttendanceTimelineProps) {
  const standardSubjects = useMemo(
    () => ["Physics", "Chemistry", "Maths", "Biology"],
    []
  );
  const [internalSubject, setSelectedSubject] = useState<string>("ALL");
  const selectedSubject = externalSubject !== undefined ? externalSubject : internalSubject;
  const [selectedKey, setSelectedKey] = useState<string | null>(null);

  const trackRef = useRef<HTMLDivElement>(null);
  const streakPillRef = useRef<HTMLButtonElement>(null);
  const hasAutoTriggeredRef = useRef(false);
  const [celebrationOpen, setCelebrationOpen] = useState(false);
  const [canScrollLeft, setCanScrollLeft] = useState(false);
  const [canScrollRight, setCanScrollRight] = useState(false);

  // Deduplicate keeping any real submission over a synthetic absent row for the same exam
  const allNodes = useMemo<AttendanceNode[]>(() => {
    const byExam = new Map<string, any>();
    for (const s of submissions || []) {
      if (!s || s.submission_status === "SUPERSEDED") continue;
      const examId = String(s.exam_id || s.id || "");
      if (!examId) continue;
      const prev = byExam.get(examId);
      if (!prev) {
        byExam.set(examId, s);
      } else if (isAbsentSubmission(prev) && !isAbsentSubmission(s)) {
        byExam.set(examId, s);
      }
    }

    const list: AttendanceNode[] = [];
    for (const s of Array.from(byExam.values())) {
      const absent = isAbsentSubmission(s);
      const published = !absent && isPublishedSubmission(s);
      const rawDate = s.exam_date || s.exam_created_at || s.created_at;
      const parsedMs = rawDate ? new Date(rawDate).getTime() : 0;
      const dateMs = Number.isFinite(parsedMs) ? parsedMs : 0;
      const subject = String(s.exam_subject || s.subject || "").trim();

      list.push({
        key: String(s.id || s.exam_id),
        examId: String(s.exam_id || s.id),
        title: String(s.exam_title || s.title || "Exam"),
        subject,
        subjectCode: toSubjectCode(subject),
        dateMs,
        shortDate: formatShortDate(dateMs),
        fullDate: formatFullDate(dateMs),
        status: absent ? "absent" : published ? "published" : "pending",
        marks: published && s.total_awarded_marks != null ? Number(s.total_awarded_marks) : null,
        maxMarks: published && s.max_marks != null ? Number(s.max_marks) : null,
        percentage: published && s.percentage != null ? Number(s.percentage) : null,
        raw: s,
      });
    }

    // Add live active exam windows that haven't been submitted yet (Student Portal)
    if (!readOnly && Array.isArray(activeWindows)) {
      for (const w of activeWindows) {
        const ex = w?.exam || w;
        const examId = String(ex?.id || w?.exam_id || "");
        if (!examId) continue;
        const existing = byExam.get(examId);
        if (existing && !isAbsentSubmission(existing)) continue;
        // Replace synthetic absent node if window is actively reopened
        const existingIdx = list.findIndex((n) => n.examId === examId);
        if (existingIdx >= 0) {
          list.splice(existingIdx, 1);
        }
        const subject = String(ex?.subject || "").trim();
        list.push({
          key: `live_${examId}`,
          examId,
          title: String(ex?.title || "Live Exam"),
          subject,
          subjectCode: toSubjectCode(subject),
          dateMs: Date.now(),
          shortDate: "Live",
          fullDate: "Submission window open",
          status: "live",
        });
      }
    }

    list.sort((a, b) => {
      if (a.status === "live" && b.status !== "live") return 1;
      if (b.status === "live" && a.status !== "live") return -1;
      return a.dateMs - b.dateMs;
    });

    return list;
  }, [submissions, activeWindows, readOnly]);

  const allSubjects = useMemo(() => {
    const set = new Set<string>(standardSubjects);
    allNodes.forEach((n) => {
      if (n.subject) {
        const exists = Array.from(set).some(
          (item) => item.toLowerCase() === n.subject.toLowerCase()
        );
        if (!exists) set.add(n.subject);
      }
    });
    return Array.from(set);
  }, [allNodes, standardSubjects]);

  const subjectCounts = useMemo(() => {
    const counts: Record<string, number> = {};
    allNodes.forEach((n) => {
      const k = n.subject.toLowerCase();
      if (k) counts[k] = (counts[k] || 0) + 1;
    });
    return counts;
  }, [allNodes]);

  const visibleNodes = useMemo(() => {
    if (selectedSubject === "ALL") return allNodes;
    return allNodes.filter(
      (n) => n.subject.toLowerCase() === selectedSubject.toLowerCase()
    );
  }, [allNodes, selectedSubject]);

  // Metrics exclude live nodes until window closes or student submits
  const conductedNodes = useMemo(
    () => visibleNodes.filter((n) => n.status !== "live"),
    [visibleNodes]
  );
  const attendedCount = useMemo(
    () => conductedNodes.filter((n) => n.status !== "absent").length,
    [conductedNodes]
  );
  const totalCount = conductedNodes.length;
  const attendancePct = totalCount > 0 ? Math.round((attendedCount / totalCount) * 1000) / 10 : null;

  const streak = useMemo(() => {
    let count = 0;
    for (let i = conductedNodes.length - 1; i >= 0; i--) {
      if (conductedNodes[i].status === "absent") break;
      count += 1;
    }
    return count;
  }, [conductedNodes]);

  // Published-only streak drives milestone celebration (never triggers on pending/live exams)
  const publishedStreak = useMemo(() => {
    const published = conductedNodes.filter((n) => n.status !== "pending");
    let count = 0;
    for (let i = published.length - 1; i >= 0; i--) {
      if (published[i].status === "absent") break;
      count += 1;
    }
    return count;
  }, [conductedNodes]);

  const activeWindowsCount = Array.isArray(activeWindows) ? activeWindows.length : 0;

  // Auto-celebrate milestone strictly outside live submission windows, once per tier
  useEffect(() => {
    if (
      !autoCelebrate ||
      hasAutoTriggeredRef.current ||
      readOnly ||
      isLoading ||
      selectedSubject !== "ALL" ||
      activeWindowsCount > 0 ||
      typeof window === "undefined"
    ) {
      return;
    }
    const key = `pg_streak_celebrated_${userId || "anon"}`;
    let last = 0;
    try {
      last = parseInt(localStorage.getItem(key) || "0", 10) || 0;
    } catch {
      return;
    }
    if (publishedStreak === 0) {
      if (last !== 0) {
        try {
          localStorage.setItem(key, "0");
        } catch {}
      }
      return;
    }
    const reached = getHighestReachedMilestone(publishedStreak);
    if (reached > last) {
      const t = setTimeout(() => {
        hasAutoTriggeredRef.current = true;
        if (onRequestAttendanceTab) onRequestAttendanceTab();
        requestAnimationFrame(() => setCelebrationOpen(true));
      }, 650);
      return () => clearTimeout(t);
    }
  }, [autoCelebrate, readOnly, isLoading, selectedSubject, activeWindowsCount, userId, publishedStreak, onRequestAttendanceTab]);

  const handleCelebrationComplete = useCallback(() => {
    setCelebrationOpen(false);
    if (typeof window === "undefined") return;
    const key = `pg_streak_celebrated_${userId || "anon"}`;
    const reached = getHighestReachedMilestone(publishedStreak);
    if (reached > 0) {
      try {
        localStorage.setItem(key, String(reached));
      } catch {}
    }
  }, [userId, publishedStreak]);

  const hasLiveNode = useMemo(
    () => visibleNodes.some((n) => n.status === "live"),
    [visibleNodes]
  );

  // Default selection: latest node in the filtered timeline
  const activeNode = useMemo(() => {
    if (visibleNodes.length === 0) return null;
    return (
      visibleNodes.find((n) => n.key === selectedKey) ||
      visibleNodes[visibleNodes.length - 1]
    );
  }, [visibleNodes, selectedKey]);

  const updateScrollShadows = useCallback(() => {
    const el = trackRef.current;
    if (!el) return;
    setCanScrollLeft(el.scrollLeft > 4);
    setCanScrollRight(el.scrollLeft + el.clientWidth < el.scrollWidth - 4);
  }, []);

  useEffect(() => {
    const el = trackRef.current;
    if (!el) return;
    const scrollToLatest = () => {
      el.scrollLeft = Math.max(0, el.scrollWidth - el.clientWidth);
      updateScrollShadows();
    };
    scrollToLatest();
    const raf1 = requestAnimationFrame(() => {
      scrollToLatest();
      requestAnimationFrame(scrollToLatest);
    });
    const timer = setTimeout(scrollToLatest, 120);
    const ro = typeof ResizeObserver !== "undefined" ? new ResizeObserver(updateScrollShadows) : null;
    ro?.observe(el);
    return () => {
      cancelAnimationFrame(raf1);
      clearTimeout(timer);
      ro?.disconnect();
    };
  }, [isLoading, visibleNodes.length, selectedSubject, updateScrollShadows]);

  const handleTrackKeyDown = useCallback(
    (e: React.KeyboardEvent<HTMLDivElement>) => {
      if (visibleNodes.length === 0) return;
      const curIdx = activeNode
        ? visibleNodes.findIndex((n) => n.key === activeNode.key)
        : visibleNodes.length - 1;
      if (e.key === "ArrowLeft" && curIdx > 0) {
        e.preventDefault();
        setSelectedKey(visibleNodes[curIdx - 1].key);
      } else if (e.key === "ArrowRight" && curIdx < visibleNodes.length - 1) {
        e.preventDefault();
        setSelectedKey(visibleNodes[curIdx + 1].key);
      }
    },
    [visibleNodes, activeNode]
  );

  if (isLoading) {
    const skelContent = (
      <div className="space-y-4">
        <div className="flex items-center justify-between gap-3">
          <div className="flex items-baseline gap-2">
            <Skeleton className="h-7 w-16 rounded-md" />
            <Skeleton className="h-3.5 w-20 rounded-xs" />
          </div>
          <Skeleton className="h-8 w-14 rounded-full" />
        </div>
        {showSubjectFilter && !embedded && (
          <div className="flex items-center gap-1.5">
            <Skeleton className="h-6 w-12 rounded-full" />
            <Skeleton className="h-6 w-16 rounded-full" />
            <Skeleton className="h-6 w-20 rounded-full" />
          </div>
        )}
        <div className="flex items-center gap-6 py-2 px-1">
          {[0, 1, 2, 3].map((i) => (
            <div key={i} className="flex flex-col items-center gap-1.5">
              <Skeleton className="h-3 w-3 rounded-full" />
              <Skeleton className="h-2.5 w-9 rounded-xs" />
              <Skeleton className="h-2 w-6 rounded-xs" />
            </div>
          ))}
        </div>
        <Skeleton className="h-14 w-full rounded-lg" />
        <div className="flex items-center gap-4">
          <Skeleton className="h-2.5 w-16 rounded-xs" />
          <Skeleton className="h-2.5 w-14 rounded-xs" />
          <Skeleton className="h-2.5 w-14 rounded-xs" />
        </div>
      </div>
    );
    return embedded ? skelContent : <FeatureCard className="p-4 sm:p-5">{skelContent}</FeatureCard>;
  }

  const cardBody = (
    <div className={`space-y-4 ${embedded ? "" : "cascade-fast"} pg-attendance-mount`}>
      <style jsx>{`
        @keyframes pgAttendanceCardIn {
          from {
            opacity: 0;
            transform: translate3d(0, 8px, 0);
          }
          to {
            opacity: 1;
            transform: translate3d(0, 0, 0);
          }
        }
        @keyframes pgLineSweep {
          from {
            clip-path: inset(0 100% 0 0);
          }
          to {
            clip-path: inset(0 0% 0 0);
          }
        }
        @keyframes pgNodePop {
          0% {
            opacity: 0;
            transform: scale(0.4);
          }
          65% {
            opacity: 1;
            transform: scale(1.12);
          }
          100% {
            opacity: 1;
            transform: scale(1);
          }
        }
        .pg-attendance-mount {
          animation: pgAttendanceCardIn 380ms cubic-bezier(0.2, 0.8, 0.25, 1) both;
        }
        .pg-track-sweep {
          animation: pgLineSweep 1900ms cubic-bezier(0.45, 0.05, 0.2, 1) both;
        }
        .pg-node-pop {
          animation: pgNodePop 520ms cubic-bezier(0.22, 1, 0.36, 1) both;
        }
        @media (prefers-reduced-motion: reduce) {
          .pg-attendance-mount,
          .pg-track-sweep,
          .pg-node-pop {
            animation: none;
          }
        }
      `}</style>
      {/* Header: Rate + Animated Streak Flame */}
      <div className="flex items-center justify-between gap-3">
        <div className="flex items-baseline gap-2 min-w-0">
          <span className="notion-heading-3 text-[22px] text-ink tabular-nums">
            {attendancePct !== null ? (
              <AnimatedNumber
                value={attendancePct}
                format={{ maximumFractionDigits: 1 }}
                suffix="%"
              />
            ) : (
              "—"
            )}
          </span>
          <span className="text-xs font-medium text-ink-muted tabular-nums">
            {totalCount > 0 ? `${attendedCount} / ${totalCount} exams` : "No exams yet"}
          </span>
        </div>

        <button
          ref={streakPillRef}
          type="button"
          onClick={() => {
            if (!readOnly && streak > 0) setCelebrationOpen(true);
          }}
          className={`inline-flex items-center gap-1 pr-2.5 pl-1 py-0.5 rounded-full border text-xs font-semibold tabular-nums transition-colors ${
            !readOnly && streak > 0 ? "cursor-pointer hover:border-orange-500/45" : "cursor-default"
          } ${
            streak > 0
              ? "bg-orange-500/10 border-orange-500/25 text-orange-700 dark:text-orange-400"
              : "bg-canvas-soft border-hairline text-ink-muted"
          }`}
          title={
            streak > 0
              ? `${streak} consecutive exam${streak === 1 ? "" : "s"} attended`
              : "Streak reset — latest exam was missed"
          }
        >
          <StreakFlameIcon active={streak > 0} />
          <AnimatedNumber value={streak} format={{ maximumFractionDigits: 0 }} />
        </button>
      </div>

      {/* Subject Filter Pills */}
      {showSubjectFilter && !embedded && allNodes.length > 0 && (
        <div className="flex items-center gap-1.5 overflow-x-auto no-scrollbar pb-0.5">
          <button
            type="button"
            onClick={() => {
              setSelectedSubject("ALL");
              setSelectedKey(null);
            }}
            className={`px-2.5 py-1 rounded-full text-[11px] font-medium border whitespace-nowrap transition-colors cursor-pointer ${
              selectedSubject === "ALL"
                ? "bg-primary text-white border-primary"
                : "bg-canvas-soft text-ink-secondary border-hairline hover:text-ink"
            }`}
          >
            All <span className="opacity-70 font-mono">{allNodes.length}</span>
          </button>
          {allSubjects.map((sub) => {
            const count = subjectCounts[sub.toLowerCase()] || 0;
            if (count === 0) return null;
            const isActive = selectedSubject.toLowerCase() === sub.toLowerCase();
            return (
              <button
                key={sub}
                type="button"
                onClick={() => {
                  setSelectedSubject(sub);
                  setSelectedKey(null);
                }}
                className={`px-2.5 py-1 rounded-full text-[11px] font-medium border whitespace-nowrap transition-colors cursor-pointer ${
                  isActive
                    ? "bg-primary text-white border-primary"
                    : "bg-canvas-soft text-ink-secondary border-hairline hover:text-ink"
                }`}
              >
                {sub} <span className="opacity-70 font-mono">{count}</span>
              </button>
            );
          })}
        </div>
      )}

      {/* Horizontal Dynamic Timeline Track */}
      {visibleNodes.length === 0 ? (
        <div className="py-6 text-center text-xs text-ink-muted border border-dashed border-hairline rounded-lg">
          No tests recorded for this filter.
        </div>
      ) : (
        <div className="relative">
          {/* Left / Right fade masks when overflowing */}
          {canScrollLeft && (
            <div
              aria-hidden="true"
              className="pointer-events-none absolute left-0 top-0 bottom-0 w-7 z-10 bg-gradient-to-r from-surface to-transparent"
            />
          )}
          {canScrollRight && (
            <div
              aria-hidden="true"
              className="pointer-events-none absolute right-0 top-0 bottom-0 w-7 z-10 bg-gradient-to-l from-surface to-transparent"
            />
          )}

          <div
            ref={trackRef}
            onScroll={updateScrollShadows}
            onKeyDown={handleTrackKeyDown}
            tabIndex={0}
            role="listbox"
            aria-label="Test attendance timeline"
            className="overflow-x-auto no-scrollbar py-2 px-1 outline-none focus-visible:ring-1 focus-visible:ring-primary/40 rounded-md"
          >
            <div
              key={`${selectedSubject}-${visibleNodes.length}`}
              className="pg-track-sweep flex items-start w-max min-w-full"
            >
              {visibleNodes.map((node, idx) => {
                const isSelected = activeNode?.key === node.key;
                const prev = idx > 0 ? visibleNodes[idx - 1] : null;
                const leftDashed =
                  prev &&
                  (prev.status === "absent" ||
                    node.status === "absent" ||
                    node.status === "live");
                const next =
                  idx < visibleNodes.length - 1 ? visibleNodes[idx + 1] : null;
                const rightDashed =
                  next &&
                  (next.status === "absent" ||
                    node.status === "absent" ||
                    next.status === "live");
                const nodeSweepDelay =
                  visibleNodes.length > 1
                    ? Math.round((idx / (visibleNodes.length - 1)) * 1350)
                    : 140;

                return (
                  <button
                    key={node.key}
                    type="button"
                    role="option"
                    aria-selected={isSelected}
                    onClick={() => setSelectedKey(node.key)}
                    onMouseEnter={() => setSelectedKey(node.key)}
                    className="group relative flex flex-col items-center shrink-0 min-w-[66px] sm:min-w-[74px] focus:outline-none cursor-pointer"
                  >
                    {/* Connector Row + Node Dot */}
                    <div className="relative flex items-center justify-center w-full h-7">
                      {/* Left connector */}
                      {idx > 0 && (
                        <span
                          aria-hidden="true"
                          className={`absolute left-0 right-1/2 top-1/2 -translate-y-1/2 ${
                            leftDashed
                              ? "border-t-2 border-dashed border-zinc-400/75 dark:border-zinc-500/80"
                              : "h-[2px] bg-emerald-500/70 dark:bg-emerald-400/70"
                          }`}
                        />
                      )}
                      {/* Right connector */}
                      {idx < visibleNodes.length - 1 && (
                        <span
                          aria-hidden="true"
                          className={`absolute left-1/2 right-0 top-1/2 -translate-y-1/2 ${
                            rightDashed
                              ? "border-t-2 border-dashed border-zinc-400/75 dark:border-zinc-500/80"
                              : "h-[2px] bg-emerald-500/70 dark:bg-emerald-400/70"
                          }`}
                        />
                      )}

                      {/* Node dot */}
                      <span
                        style={{ animationDelay: `${nodeSweepDelay}ms` }}
                        className={`pg-node-pop relative z-10 flex items-center justify-center transition-transform duration-150 ${
                          isSelected ? "scale-125" : "group-hover:scale-110"
                        }`}
                      >
                        {node.status === "live" && (
                          <span
                            aria-hidden="true"
                            className="absolute inset-0 rounded-full bg-emerald-500/40 animate-ping"
                          />
                        )}
                        {node.status === "absent" ? (
                          <span
                            className={`flex items-center justify-center w-3.5 h-3.5 rounded-full bg-rose-500 text-white ${
                              isSelected ? "ring-2 ring-rose-500/30 ring-offset-2 ring-offset-surface" : ""
                            }`}
                          >
                            <svg viewBox="0 0 10 10" width="7" height="7" aria-hidden="true">
                              <path
                                d="M2.5 2.5L7.5 7.5M7.5 2.5L2.5 7.5"
                                stroke="currentColor"
                                strokeWidth="1.6"
                                strokeLinecap="round"
                              />
                            </svg>
                          </span>
                        ) : node.status === "published" ? (
                          <span
                            className={`w-3 h-3 rounded-full bg-emerald-500 ${
                              isSelected ? "ring-2 ring-emerald-500/30 ring-offset-2 ring-offset-surface" : ""
                            }`}
                          />
                        ) : node.status === "live" ? (
                          <span
                            className={`w-3 h-3 rounded-full bg-emerald-500 border-2 border-surface ${
                              isSelected ? "ring-2 ring-emerald-500/40 ring-offset-2 ring-offset-surface" : ""
                            }`}
                          />
                        ) : (
                          <span
                            className={`w-3 h-3 rounded-full bg-amber-500 ${
                              isSelected ? "ring-2 ring-amber-500/30 ring-offset-2 ring-offset-surface" : ""
                            }`}
                          />
                        )}
                      </span>
                    </div>

                    {/* Short date + Subject code */}
                    <span
                      className={`mt-1 text-[10.5px] leading-tight tabular-nums whitespace-nowrap transition-colors ${
                        isSelected
                          ? "font-semibold text-ink"
                          : node.status === "live"
                          ? "font-semibold text-emerald-600 dark:text-emerald-400"
                          : "text-ink-muted"
                      }`}
                    >
                      {node.shortDate}
                    </span>
                    <span className="mt-0.5 text-[9.5px] font-mono uppercase tracking-wide text-ink-faint">
                      {node.subjectCode}
                    </span>
                  </button>
                );
              })}
            </div>
          </div>
        </div>
      )}

      {/* Compact Selected Node Detail Strip */}
      {activeNode && (
        <div className="flex items-center justify-between gap-3 px-3 py-2.5 rounded-lg bg-canvas-soft border border-hairline">
          <div className="min-w-0 flex-1">
            <div className="flex items-center gap-2 min-w-0">
              <span className="text-xs font-semibold text-ink truncate">
                {activeNode.title}
              </span>
              <span className="text-[11px] text-ink-muted whitespace-nowrap shrink-0">
                {activeNode.fullDate}
              </span>
            </div>
            <div className="mt-0.5 text-[11px] text-ink-muted">
              {activeNode.status === "published" && (
                <span>
                  <span className="text-emerald-600 dark:text-emerald-400 font-medium">
                    Present · Published
                  </span>
                  {activeNode.marks != null && activeNode.maxMarks != null && (
                    <span className="ml-1.5 font-mono tabular-nums text-ink-secondary">
                      {activeNode.marks}/{activeNode.maxMarks}
                      {activeNode.percentage != null ? ` (${Math.round(activeNode.percentage * 10) / 10}%)` : ""}
                    </span>
                  )}
                </span>
              )}
              {activeNode.status === "pending" && (
                <span className="text-amber-600 dark:text-amber-400 font-medium">
                  Present · Pending review
                </span>
              )}
              {activeNode.status === "absent" && (
                <span className="text-rose-600 dark:text-rose-400 font-medium">
                  Absent
                </span>
              )}
              {activeNode.status === "live" && (
                <span className="text-emerald-600 dark:text-emerald-400 font-medium">
                  Window open
                </span>
              )}
            </div>
          </div>

          {activeNode.status === "published" && onInspectSubmission && activeNode.raw && (
            <button
              type="button"
              onClick={() => onInspectSubmission(activeNode.raw)}
              className="notion-btn-utility px-2.5 py-1 text-[11px] shrink-0"
            >
              View →
            </button>
          )}
          {activeNode.status === "live" && !readOnly && onScrollToLiveExam && (
            <button
              type="button"
              onClick={() => onScrollToLiveExam(activeNode.examId)}
              className="notion-btn-primary px-2.5 py-1 text-[11px] shrink-0"
            >
              Upload →
            </button>
          )}
        </div>
      )}

      {/* Minimal Inline Legend */}
      <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-[10.5px] text-ink-muted">
        <span className="inline-flex items-center gap-1.5">
          <span className="w-2 h-2 rounded-full bg-emerald-500" />
          Published
        </span>
        <span className="inline-flex items-center gap-1.5">
          <span className="w-2 h-2 rounded-full bg-amber-500" />
          Pending
        </span>
        <span className="inline-flex items-center gap-1.5">
          <span className="w-2 h-2 rounded-full bg-rose-500" />
          Absent
        </span>
        {hasLiveNode && (
          <span className="inline-flex items-center gap-1.5">
            <span className="w-2 h-2 rounded-full bg-emerald-500 ring-2 ring-emerald-500/30" />
            Live
          </span>
        )}
      </div>

      {!readOnly && (
        <StreakCelebrationOverlay
          isOpen={celebrationOpen}
          streak={streak}
          targetRef={streakPillRef}
          onComplete={handleCelebrationComplete}
        />
      )}
    </div>
  );

  return embedded ? cardBody : <FeatureCard className="p-4 sm:p-5">{cardBody}</FeatureCard>;
});
