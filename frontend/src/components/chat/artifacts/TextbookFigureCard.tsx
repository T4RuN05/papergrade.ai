"use client";

import React, { useState } from "react";
import { createPortal } from "react-dom";
import { Maximize2, X } from "lucide-react";
import type { TextbookFigureData } from "./types";

export default function TextbookFigureCard({ data }: { data: TextbookFigureData }) {
  const [zoomOpen, setZoomOpen] = useState(false);

  return (
    <>
      <div className="space-y-2">
        <button
          type="button"
          onClick={() => setZoomOpen(true)}
          className="group relative block w-full overflow-hidden rounded border border-black/[0.08] bg-white p-2 text-left transition hover:border-black/20 dark:border-white/[0.1] dark:bg-white"
          title="Tap to enlarge diagram"
        >
          {/* eslint-disable-next-line @next/next/img-element */}
          <img
            src={data.image_url}
            alt={data.caption || data.fig_label}
            loading="lazy"
            className="mx-auto max-h-[220px] w-auto object-contain"
          />
          <span className="absolute right-2 top-2 inline-flex items-center gap-1 rounded bg-black/70 px-1.5 py-0.5 text-[10px] font-medium text-white opacity-80 transition group-hover:opacity-100">
            <Maximize2 className="h-2.5 w-2.5" />
            Zoom
          </span>
        </button>
        {data.caption ? (
          <p className="text-[11px] leading-snug text-[#4B4B48] dark:text-[#C8C7C4]">
            <span className="font-semibold text-[#191919] dark:text-[#F6F5F4]">{data.fig_label}:</span>{" "}
            {data.caption}
          </p>
        ) : null}
      </div>

      {zoomOpen && typeof document !== "undefined"
        ? createPortal(
            <div
              className="fixed inset-0 z-[9999] flex items-center justify-center bg-black/80 p-4"
              onClick={() => setZoomOpen(false)}
            >
              <div
                className="relative max-h-[90dvh] w-full max-w-[92vw] sm:w-auto overflow-auto rounded-xl bg-white p-4 shadow-2xl"
                onClick={(e) => e.stopPropagation()}
              >
                <button
                  type="button"
                  onClick={() => setZoomOpen(false)}
                  className="sticky float-right top-0 z-10 rounded-full bg-black/10 p-1.5 text-[#191919] hover:bg-black/20"
                  aria-label="Close diagram preview"
                >
                  <X className="h-4 w-4" />
                </button>
                {/* eslint-disable-next-line @next/next/img-element */}
                <img
                  src={data.image_url}
                  alt={data.caption || data.fig_label}
                  className="mx-auto max-h-[72dvh] w-full max-w-full object-contain"
                />
                <p className="mt-2.5 text-center text-xs leading-relaxed text-[#37352F]">
                  <span className="font-semibold">{data.fig_label}</span>
                  {data.caption ? `: ${data.caption}` : ""} — {data.book_title} (Page{" "}
                  {data.printed_page ?? data.pdf_page})
                </p>
              </div>
            </div>,
            document.body
          )
        : null}
    </>
  );
}
