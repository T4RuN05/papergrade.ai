import type { Metadata } from "next";
import React from "react";
import { HelpScrollToTopButton } from "@/components/help/HelpScrollToTopButton";

export const metadata: Metadata = {
  title: "User Manual & Help Center",
  description:
    "Step-by-step documentation for students, parents, branch managers, and institute directors using PaperGrade AI for live camera exam uploads, results, academic analytics, and Mark AI.",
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
