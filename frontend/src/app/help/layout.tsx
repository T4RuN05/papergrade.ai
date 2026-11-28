import type { Metadata } from "next";
import React from "react";
import { HelpScrollToTopButton } from "@/components/help/HelpScrollToTopButton";

export const metadata: Metadata = {
  title: "User Manual & Help Center",
  description:
    "Step-by-step documentation for students, coaching faculty, branch managers, and institute directors using PaperGrade AI for handwritten exam uploads, rubrics, grading, and revaluations.",
  robots: {
    index: false,
    follow: false,
  },
};

export default function HelpLayout({ children }: { children: React.ReactNode }) {
  return (
    <div className="min-h-[calc(100vh-3.5rem)] bg-canvas-soft text-ink relative">
      {children}
      <HelpScrollToTopButton />
    </div>
  );
}
