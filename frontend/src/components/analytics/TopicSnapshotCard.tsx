"use client";

import React from "react";
import Link from "next/link";
import { AlertCircle, ArrowRight, BookOpen, CheckCircle2 } from "lucide-react";
import { FeatureCard, Skeleton } from "@/components/ui";
import {
  useCohortTopics,
  useExecutiveTopics,
  useParentTopics,
  useStudentTopics,
} from "@/lib/queries";

interface TopicSnapshotCardProps {
  mode: "student" | "parent" | "cohort" | "executive";
  href: string;
  studentId?: string;
  branchId?: string;
  instituteId?: string;
}

export const TopicSnapshotCard = React.memo(function TopicSnapshotCard({
  mode,
  href,
  studentId,
  branchId,
  instituteId,
}: TopicSnapshotCardProps) {
  const stuQ = useStudentTopics(undefined, undefined, mode === "student");
  const parQ = useParentTopics(studentId, undefined, undefined, mode === "parent");
  const cohQ = useCohortTopics({ branchId, enabled: mode === "cohort" && Boolean(branchId) });
  const exeQ = useExecutiveTopics(instituteId, undefined, mode === "executive");

  const activeQ =
    mode === "student" ? stuQ : mode === "parent" ? parQ : mode === "cohort" ? cohQ : exeQ;
  const data = activeQ.data ?? null;

  const attentionList: any[] = Array.isArray(data?.topics) ? data.topics : [];
  const masteredList: any[] = Array.isArray(data?.mastered_topics) ? data.mastered_topics : [];
  const topAttention = attentionList.slice(0, 2);
  const topMastered = masteredList.slice(0, 2);

  const sep = href.includes("?") ? "&" : "?";
  const attentionHref = `${href}${sep}view=attention`;
  const masteredHref = `${href}${sep}view=mastered`;

  return (
    <FeatureCard className="p-4 space-y-3.5">
      <div className="flex items-start justify-between gap-2.5 flex-wrap">
        <div className="space-y-0.5 min-w-0">
          <div className="flex items-center gap-2 text-xs font-semibold text-ink">
            <BookOpen className="h-4 w-4 text-primary shrink-0" />
            <span>
              {mode === "cohort"
                ? "Cohort Topic Mastery Snapshot"
                : mode === "executive"
                ? "Cross-Branch Topic Mastery"
                : "Topic Mastery Snapshot"}
            </span>
          </div>
          <p className="text-[11px] text-ink-muted leading-relaxed">
            Topics needing attention vs. solid mastery across your published exams.
          </p>
        </div>

        {!activeQ.isPending && (
          <div className="flex items-center gap-1.5 flex-wrap text-[11px]">
            <Link
              href={attentionHref}
              className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full border border-rose-500/20 bg-rose-500/10 text-rose-700 dark:text-rose-300 font-medium whitespace-nowrap hover:opacity-85 transition-opacity"
            >
              <AlertCircle className="h-3 w-3 shrink-0" />
              <span className="font-mono tabular-nums">{attentionList.length}</span>
              <span>Need Attention</span>
            </Link>
            <Link
              href={masteredHref}
              className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full border border-emerald-500/20 bg-emerald-500/10 text-emerald-700 dark:text-emerald-300 font-medium whitespace-nowrap hover:opacity-85 transition-opacity"
            >
              <CheckCircle2 className="h-3 w-3 shrink-0" />
              <span className="font-mono tabular-nums">{masteredList.length}</span>
              <span>Solid Mastery</span>
            </Link>
          </div>
        )}
      </div>

      {activeQ.isPending ? (
        <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
          <Skeleton className="h-24 w-full rounded-lg" />
          <Skeleton className="h-24 w-full rounded-lg" />
        </div>
      ) : attentionList.length === 0 && masteredList.length === 0 ? (
        <p className="text-xs text-ink-muted py-3 text-center">
          Topic-level mastery breakdown will appear once question topics are tagged.
        </p>
      ) : (
        <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
          <Link
            href={attentionHref}
            className="block rounded-lg border border-hairline bg-canvas-soft/60 hover:bg-canvas-soft p-3 space-y-2 transition-colors"
          >
            <div className="flex items-center justify-between text-[11px] font-semibold text-ink">
              <span className="flex items-center gap-1.5">
                <span className="h-2 w-2 rounded-full bg-rose-500 shrink-0" />
                Top Attention Topics
              </span>
              <span className="font-mono text-ink-muted">{attentionList.length}</span>
            </div>
            {topAttention.length === 0 ? (
              <p className="text-[11px] text-ink-muted">No topic gaps flagged.</p>
            ) : (
              <div className="space-y-1.5">
                {topAttention.map((t, i) => {
                  const pct =
                    t.avg_mastery_pct ?? t.overall_mastery_pct ?? t.mastery_pct ?? 0;
                  return (
                    <div key={i} className="flex items-center justify-between gap-2 text-xs">
                      <span className="truncate text-ink-secondary font-medium">
                        {t.subject ? `${t.subject}: ` : ""}
                        {t.chapter_name}
                      </span>
                      <span className="font-mono tabular-nums text-[11px] text-rose-600 dark:text-rose-400 shrink-0">
                        {pct}%
                      </span>
                    </div>
                  );
                })}
              </div>
            )}
          </Link>

          <Link
            href={masteredHref}
            className="block rounded-lg border border-hairline bg-canvas-soft/60 hover:bg-canvas-soft p-3 space-y-2 transition-colors"
          >
            <div className="flex items-center justify-between text-[11px] font-semibold text-ink">
              <span className="flex items-center gap-1.5">
                <span className="h-2 w-2 rounded-full bg-emerald-500 shrink-0" />
                Solid Mastery Topics
              </span>
              <span className="font-mono text-ink-muted">{masteredList.length}</span>
            </div>
            {topMastered.length === 0 ? (
              <p className="text-[11px] text-ink-muted">
                No topics above mastery threshold yet.
              </p>
            ) : (
              <div className="space-y-1.5">
                {topMastered.map((t, i) => {
                  const pct =
                    t.avg_mastery_pct ?? t.overall_mastery_pct ?? t.mastery_pct ?? 0;
                  return (
                    <div key={i} className="flex items-center justify-between gap-2 text-xs">
                      <span className="truncate text-ink-secondary font-medium">
                        {t.subject ? `${t.subject}: ` : ""}
                        {t.chapter_name}
                      </span>
                      <span className="font-mono tabular-nums text-[11px] text-emerald-600 dark:text-emerald-400 shrink-0">
                        {pct}%
                      </span>
                    </div>
                  );
                })}
              </div>
            )}
          </Link>
        </div>
      )}

      <Link
        href={href}
        className="w-full inline-flex items-center justify-center gap-1.5 px-3.5 py-2 rounded-lg border border-hairline bg-surface hover:bg-canvas-soft text-xs font-semibold text-primary transition-colors"
      >
        <span>Open Topic Intelligence</span>
        <ArrowRight className="h-3.5 w-3.5" />
      </Link>
    </FeatureCard>
  );
});
