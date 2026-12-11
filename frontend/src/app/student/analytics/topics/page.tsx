"use client";

import React, { useEffect, useState } from "react";
import { TopicRevisionCard } from "@/components/analytics/TopicRevisionCard";
import { PageBackBar } from "@/components/ui";

export default function StudentTopicsPage() {
  const [initialView, setInitialView] = useState<"attention" | "mastered">(() => {
    if (typeof window === "undefined") return "attention";
    const v = new URLSearchParams(window.location.search).get("view");
    return v === "mastered" ? "mastered" : "attention";
  });

  useEffect(() => {
    const v = new URLSearchParams(window.location.search).get("view");
    if (v === "mastered" || v === "attention") {
      setInitialView(v);
    }
  }, []);

  return (
    <div className="min-h-screen bg-canvas-soft text-ink pb-20">
      <div className="max-w-5xl mx-auto px-4 sm:px-6 pt-5 sm:pt-8 space-y-5">
        <PageBackBar backHref="/student/analytics" backLabel="Back to Analytics" />

        <header className="space-y-1">
          <p className="notion-eyebrow">Topic Intelligence</p>
          <h1 className="notion-heading-2 text-ink">Topics Mastery &amp; Attention</h1>
          <p className="text-xs sm:text-sm text-ink-muted max-w-2xl leading-relaxed">
            Switch between topics that need revision and concepts where you scored solid mastery across your published exams.
          </p>
        </header>

        <TopicRevisionCard key={initialView} mode="student" initialView={initialView} />
      </div>
    </div>
  );
}
