"use client";

import React, { useEffect, useState } from "react";
import { TopicRevisionCard } from "@/components/analytics/TopicRevisionCard";
import { useParentPortalState } from "@/lib/queries";
import { PageBackBar } from "@/components/ui";

export default function ParentTopicsPage() {
  const [queryState, setQueryState] = useState<{
    view: "attention" | "mastered";
    studentId?: string;
  }>(() => {
    if (typeof window === "undefined") return { view: "attention" };
    const sp = new URLSearchParams(window.location.search);
    return {
      view: sp.get("view") === "mastered" ? "mastered" : "attention",
      studentId: sp.get("student_id") || undefined,
    };
  });

  useEffect(() => {
    const sp = new URLSearchParams(window.location.search);
    const view = sp.get("view") === "mastered" ? "mastered" : "attention";
    const studentId = sp.get("student_id") || undefined;
    setQueryState({ view, studentId });
  }, []);

  const portalQuery = useParentPortalState(queryState.studentId);
  const activeId = portalQuery.data?.active_student?.id || queryState.studentId;
  const studentName = portalQuery.data?.active_student?.full_name || "";
  const backHref = activeId
    ? `/parent/analytics?student_id=${encodeURIComponent(activeId)}`
    : "/parent/analytics";

  return (
    <div className="min-h-screen bg-canvas-soft text-ink pb-20">
      <div className="max-w-5xl mx-auto px-4 sm:px-6 pt-5 sm:pt-8 space-y-5">
        <PageBackBar backHref={backHref} backLabel="Back to Analytics" />

        <header className="space-y-1">
          <p className="notion-eyebrow">Topic Intelligence</p>
          <h1 className="notion-heading-2 text-ink">
            {studentName ? `${studentName}'s Topic Intelligence` : "Topics Mastery & Attention"}
          </h1>
          <p className="text-xs sm:text-sm text-ink-muted max-w-2xl leading-relaxed">
            Concepts requiring focused revision alongside topics with strong exam mastery.
          </p>
        </header>

        <TopicRevisionCard
          key={queryState.view}
          mode="parent"
          studentId={activeId}
          initialView={queryState.view}
        />
      </div>
    </div>
  );
}
