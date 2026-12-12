"use client";

import React, { useLayoutEffect, useMemo, useRef, useState } from "react";
import { ChevronDown } from "lucide-react";
import { FeatureCard, Skeleton } from "@/components/ui";

interface AiBriefingCardProps {
  title: string;
  overview: {
    headline?: string;
    bullets?: string[];
  } | null;
  loading?: boolean;
}

const COLLAPSED_HEIGHT_PX = 44;

export const AiBriefingCard = React.memo(function AiBriefingCard({
  title,
  overview,
  loading = false,
}: AiBriefingCardProps) {
  const [expanded, setExpanded] = useState(false);
  const innerRef = useRef<HTMLDivElement | null>(null);
  const [contentHeight, setContentHeight] = useState<number>(COLLAPSED_HEIGHT_PX);

  const bullets = useMemo(() => overview?.bullets || [], [overview?.bullets]);

  useLayoutEffect(() => {
    const node = innerRef.current;
    if (!node) return;
    const measure = () => {
      const h = node.scrollHeight;
      if (h > 0) setContentHeight(h);
    };
    measure();
    if (typeof ResizeObserver === "undefined") return;
    const ro = new ResizeObserver(measure);
    ro.observe(node);
    return () => ro.disconnect();
  }, [bullets]);

  if (!overview && !loading) return null;

  if (!overview && loading) {
    return (
      <FeatureCard className="relative overflow-hidden p-4 space-y-2.5">
        <div className="flex items-center gap-2 text-xs font-semibold text-primary">
          <img
            src="/mark-logo.png"
            alt="Mark"
            className="h-4 w-4 object-contain shrink-0 block -translate-y-[0.5px]"
          />
          <span>{title}</span>
        </div>
        <Skeleton className="h-4 w-4/5 rounded" />
        <Skeleton className="h-3 w-full rounded" />
        <Skeleton className="h-3 w-2/3 rounded" />
      </FeatureCard>
    );
  }

  return (
    <FeatureCard
      onClick={() => bullets.length > 0 && setExpanded((prev) => !prev)}
      className={`relative overflow-hidden px-4 pt-4 ${
        bullets.length === 0 ? "pb-4" : "pb-0"
      } transition-colors duration-200 [contain:layout_style_paint] ${
        bullets.length > 0 ? "cursor-pointer select-none hover:border-primary/40" : ""
      }`}
    >
      <style jsx>{`
        @keyframes markBriefingFadeIn {
          from {
            opacity: 0;
            transform: translateY(4px);
          }
          to {
            opacity: 1;
            transform: translateY(0);
          }
        }
      `}</style>

      {/* Always-visible compact summary bar (like Gmail Gemini card) */}
      <div className="flex items-start justify-between gap-3">
        <div className="space-y-1.5 min-w-0 flex-1">
          <div className="flex items-center gap-2 text-xs font-semibold text-primary">
            <img
              src="/mark-logo.png"
              alt="Mark"
              className="h-4 w-4 object-contain shrink-0 block -translate-y-[0.5px]"
            />
            <span>{title}</span>
          </div>
          {overview?.headline && (
            <p
              className="text-sm font-semibold text-ink leading-snug"
              style={{
                animation: "markBriefingFadeIn 0.28s cubic-bezier(0.16, 1, 0.3, 1) forwards",
              }}
            >
              {overview.headline}
            </p>
          )}
        </div>
        {bullets.length > 0 && (
          <ChevronDown
            className={`h-4 w-4 text-ink-muted shrink-0 mt-0.5 transition-transform duration-250 ease-[cubic-bezier(0.16,1,0.3,1)] will-change-transform ${
              expanded ? "rotate-180" : "rotate-0"
            }`}
          />
        )}
      </div>

      {/* Height-animated bullet drawer: smooth 60fps with fixed outer padding (no layout thrash) */}
      {bullets.length > 0 && (
        <div
          className="overflow-hidden transition-[height] duration-250 ease-[cubic-bezier(0.16,1,0.3,1)] will-change-[height]"
          style={{ height: expanded ? `${contentHeight}px` : `${COLLAPSED_HEIGHT_PX}px` }}
        >
          <div ref={innerRef} className="pt-2.5 pb-4">
            <ul className="text-xs text-ink-secondary space-y-1.5 list-disc pl-4 border-t border-hairline pt-2.5">
              {bullets.map((b, i) => (
                <li
                  key={i}
                  style={{
                    animation: "markBriefingFadeIn 0.28s cubic-bezier(0.16, 1, 0.3, 1) both",
                    animationDelay: `${Math.min(i * 0.05, 0.2)}s`,
                  }}
                >
                  {b}
                </li>
              ))}
            </ul>
          </div>
        </div>
      )}

      {/* Subtle bottom fade when collapsed */}
      {bullets.length > 0 && (
        <div
          aria-hidden="true"
          className={`pointer-events-none absolute inset-x-0 bottom-0 h-7 bg-gradient-to-t from-surface/95 via-surface/50 to-transparent transition-opacity duration-200 ${
            expanded ? "opacity-0" : "opacity-100"
          }`}
        />
      )}
    </FeatureCard>
  );
});
