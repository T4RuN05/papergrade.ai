"use client";

import React, { useMemo, useState } from "react";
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

const StreamedWords = React.memo(function StreamedWords({
  text,
  startWordIndex = 0,
  stepSec = 0.032,
}: {
  text: string;
  startWordIndex?: number;
  stepSec?: number;
}) {
  const words = useMemo(() => (text || "").split(/\s+/).filter(Boolean), [text]);
  return (
    <span>
      {words.map((w, i) => (
        <span
          key={i}
          className="inline-block mr-1 opacity-0"
          style={{
            animation: "markBriefingWordIn 0.28s cubic-bezier(0.16, 1, 0.3, 1) forwards",
            animationDelay: `${Math.min((startWordIndex + i) * stepSec, 1.4)}s`,
          }}
        >
          {w}
        </span>
      ))}
    </span>
  );
});

export function AiBriefingCard({ title, overview, loading = false }: AiBriefingCardProps) {
  const [expanded, setExpanded] = useState(false);

  const bullets = useMemo(() => overview?.bullets || [], [overview?.bullets]);
  const bulletOffsets = useMemo(() => {
    let acc = 0;
    return bullets.map((b) => {
      const current = acc;
      acc += (b || "").split(/\s+/).filter(Boolean).length;
      return current;
    });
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
      className={`relative overflow-hidden transition-colors duration-200 ${
        !expanded && bullets.length > 0 ? "px-4 pt-4 pb-0" : "p-4"
      } ${
        bullets.length > 0 ? "cursor-pointer select-none hover:border-primary/40" : ""
      } ${!expanded && bullets.length > 0 ? "shadow-[inset_0_-10px_16px_-14px_rgba(0,0,0,0.2)]" : ""}`}
    >
      <style jsx>{`
        @keyframes markBriefingWordIn {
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
            <p className="text-sm font-semibold text-ink leading-snug">
              <StreamedWords text={overview.headline} startWordIndex={0} stepSec={0.032} />
            </p>
          )}
        </div>
        {bullets.length > 0 && (
          <ChevronDown
            className={`h-4 w-4 text-ink-muted shrink-0 mt-0.5 transition-transform duration-300 ease-[cubic-bezier(0.22,1,0.36,1)] ${
              expanded ? "rotate-180" : "rotate-0"
            }`}
          />
        )}
      </div>

      {/* Bullets always stream immediately inside card; collapsed shows a subtle peek */}
      {bullets.length > 0 && (
        <div
          className={`overflow-hidden transition-[max-height] duration-300 ease-[cubic-bezier(0.22,1,0.36,1)] ${
            expanded ? "max-h-[420px]" : "max-h-[42px]"
          }`}
        >
          <ul className="text-xs text-ink-secondary space-y-1.5 list-disc pl-4 border-t border-hairline mt-2.5 pt-2.5">
            {bullets.map((b, i) => (
              <li key={i}>
                <StreamedWords
                  text={b}
                  startWordIndex={(overview?.headline ? overview.headline.split(/\s+/).filter(Boolean).length : 0) + bulletOffsets[i]}
                  stepSec={0.028}
                />
              </li>
            ))}
          </ul>
        </div>
      )}

      {/* Subtle, low-opacity bottom fade when collapsed */}
      {bullets.length > 0 && (
        <div
          aria-hidden="true"
          className={`pointer-events-none absolute inset-x-0 bottom-0 h-6 bg-gradient-to-t from-black/10 dark:from-black/20 to-transparent transition-opacity duration-300 ${
            expanded ? "opacity-0" : "opacity-100"
          }`}
        />
      )}
    </FeatureCard>
  );
}
