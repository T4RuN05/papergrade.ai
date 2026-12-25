"use client";

import React, { useState } from "react";
import { Play, ExternalLink, ChevronUp, Clock } from "lucide-react";
import { DocVideoRef } from "@/lib/helpDocsData";

function formatTimestamp(sec: number): string {
  const s = Math.max(0, Math.floor(sec));
  const m = Math.floor(s / 60);
  const r = s % 60;
  return `${String(m).padStart(2, "0")}:${String(r).padStart(2, "0")}`;
}

export interface HelpVideoCardProps {
  video: DocVideoRef;
}

/**
 * Uncluttered Notion-style inline YouTube walkthrough card.
 * Renders as a lightweight collapsed facade by default (zero iframe cost on mobile PWA)
 * and expands into a timestamped youtube-nocookie.com 16:9 embed when tapped.
 */
export function HelpVideoCard({ video }: HelpVideoCardProps) {
  const [expanded, setExpanded] = useState(false);
  const [activeStart, setActiveStart] = useState(video.startSec);

  const thumbUrl = `https://i.ytimg.com/vi/${video.youtubeId}/hqdefault.jpg`;
  const externalUrl = `https://youtu.be/${video.youtubeId}?t=${activeStart}`;
  const embedUrl = `https://www.youtube-nocookie.com/embed/${video.youtubeId}?start=${activeStart}&rel=0&modestbranding=1&autoplay=1`;

  const handleJump = (startSec: number) => {
    setActiveStart(startSec);
    setExpanded(true);
  };

  return (
    <div className="rounded-lg border border-hairline bg-surface shadow-notion-card overflow-hidden">
      {/* Compact Header / Collapsed Facade */}
      <div className="p-3.5 sm:p-4">
        <div className="flex items-center gap-3 sm:gap-3.5">
          {!expanded && (
            <button
              type="button"
              onClick={() => setExpanded(true)}
              aria-label={`Play video: ${video.label}`}
              className="relative group w-28 sm:w-40 aspect-video rounded-md overflow-hidden border border-hairline bg-canvas-soft shrink-0 cursor-pointer focus:outline-none focus-visible:ring-2 focus-visible:ring-primary"
            >
              {/* eslint-disable-next-line @next/next/no-img-element */}
              <img
                src={thumbUrl}
                alt={video.label}
                loading="lazy"
                className="w-full h-full object-cover transition-transform duration-300 group-hover:scale-[1.03]"
              />
              <div className="absolute inset-0 bg-black/20 group-hover:bg-black/30 transition-colors flex items-center justify-center">
                <span className="h-8 w-11 sm:h-9 sm:w-12 rounded-lg bg-[#dc2626]/95 text-white flex items-center justify-center shadow-md transition-transform group-hover:scale-105">
                  <Play className="h-3.5 w-3.5 sm:h-4 sm:w-4 fill-current ml-0.5" />
                </span>
              </div>
              <span className="absolute bottom-1 right-1 sm:bottom-1.5 sm:right-1.5 px-1.5 py-0.5 rounded bg-black/80 text-white font-mono text-[10px] font-semibold tabular-nums">
                {formatTimestamp(activeStart)}
              </span>
            </button>
          )}

          <div className="flex-1 min-w-0 space-y-1.5">
            <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
              <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-xs bg-red-500/10 text-red-600 dark:text-red-400 text-[11px] font-semibold whitespace-nowrap">
                <Play className="h-2.5 w-2.5 fill-current shrink-0" />
                <span>Video Walkthrough</span>
              </span>
              <span className="inline-flex items-center gap-1 text-[11px] font-mono text-ink-muted tabular-nums whitespace-nowrap">
                <Clock className="h-3 w-3 text-ink-faint shrink-0" />
                <span className="sm:hidden">{formatTimestamp(activeStart)}</span>
                <span className="hidden sm:inline">Starts at {formatTimestamp(activeStart)}</span>
              </span>
            </div>

            <p className="text-[13px] sm:text-sm font-semibold text-ink leading-snug">
              {video.label}
            </p>

            {/* Desktop inline actions */}
            <div className="hidden sm:flex flex-wrap items-center gap-2 pt-0.5">
              <button
                type="button"
                onClick={() => setExpanded((prev) => !prev)}
                className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-md text-xs font-semibold bg-primary text-on-primary hover:bg-primary-active transition-colors cursor-pointer"
              >
                {expanded ? (
                  <>
                    <ChevronUp className="h-3.5 w-3.5" />
                    <span>Hide video</span>
                  </>
                ) : (
                  <>
                    <Play className="h-3 w-3 fill-current" />
                    <span>Watch here</span>
                  </>
                )}
              </button>

              <a
                href={externalUrl}
                target="_blank"
                rel="noopener noreferrer"
                className="inline-flex items-center gap-1 px-2.5 py-1 rounded-md text-xs font-medium text-ink-secondary hover:text-ink border border-hairline bg-canvas-soft hover:bg-canvas transition-colors"
              >
                <span>YouTube</span>
                <ExternalLink className="h-3 w-3 text-ink-muted" />
              </a>
            </div>
          </div>
        </div>

        {/* Mobile full-width balanced 2-column action row */}
        <div className="grid grid-cols-2 gap-2 mt-3 pt-2.5 border-t border-hairline/70 sm:hidden">
          <button
            type="button"
            onClick={() => setExpanded((prev) => !prev)}
            className="inline-flex items-center justify-center gap-1.5 min-h-9 px-3 py-1.5 rounded-md text-xs font-semibold bg-primary text-on-primary hover:bg-primary-active transition-colors cursor-pointer"
          >
            {expanded ? (
              <>
                <ChevronUp className="h-3.5 w-3.5" />
                <span>Hide video</span>
              </>
            ) : (
              <>
                <Play className="h-3 w-3 fill-current" />
                <span>Watch here</span>
              </>
            )}
          </button>

          <a
            href={externalUrl}
            target="_blank"
            rel="noopener noreferrer"
            className="inline-flex items-center justify-center gap-1 min-h-9 px-3 py-1.5 rounded-md text-xs font-medium text-ink-secondary hover:text-ink border border-hairline bg-canvas-soft hover:bg-canvas transition-colors"
          >
            <span>YouTube</span>
            <ExternalLink className="h-3 w-3 text-ink-muted" />
          </a>
        </div>
      </div>

      {/* Sub-chapter Timestamp Jump Chips (always visible when >1 sub-chapter) */}
      {video.chapters && video.chapters.length > 1 && (
        <div className="px-3.5 sm:px-4 pb-3 flex flex-wrap items-center gap-1.5 border-t border-hairline/70 pt-2.5 bg-canvas-soft/40">
          <span className="text-[11px] font-medium text-ink-muted mr-1">
            Jump to:
          </span>
          {video.chapters.map((ch) => {
            const isCurrent = expanded && activeStart === ch.startSec;
            return (
              <button
                key={`${ch.label}-${ch.startSec}`}
                type="button"
                onClick={() => handleJump(ch.startSec)}
                className={`inline-flex items-center gap-1.5 px-2 py-0.5 rounded-sm text-[11px] font-medium transition-colors cursor-pointer border ${
                  isCurrent
                    ? "bg-primary/[0.1] border-primary/40 text-primary font-semibold"
                    : "bg-surface border-hairline text-ink-secondary hover:text-ink hover:border-ink-faint"
                }`}
              >
                <span className="font-mono text-[10px] tabular-nums text-primary">
                  {formatTimestamp(ch.startSec)}
                </span>
                <span>{ch.label}</span>
              </button>
            );
          })}
        </div>
      )}

      {/* Expanded 16:9 Lazy YouTube Embed */}
      {expanded && (
        <div className="border-t border-hairline bg-black">
          <div className="relative w-full aspect-video">
            <iframe
              key={`${video.youtubeId}-${activeStart}`}
              src={embedUrl}
              title={video.label}
              allow="accelerometer; autoplay; clipboard-write; encrypted-media; gyroscope; picture-in-picture; web-share"
              allowFullScreen
              className="absolute inset-0 w-full h-full border-0"
            />
          </div>
        </div>
      )}
    </div>
  );
}
