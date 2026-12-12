"use client";

import React from "react";

export interface WalkthroughRow {
  element: string;
  meaning: string;
}

export interface HelpWalkthroughTableProps {
  rows: WalkthroughRow[];
  caption?: string;
}

/** Plain-English UI label table matching badges, metrics, and buttons visible in screenshots. */
export function HelpWalkthroughTable({ rows, caption }: HelpWalkthroughTableProps) {
  if (!rows || rows.length === 0) return null;

  return (
    <div className="my-3 rounded-lg border border-hairline bg-surface overflow-hidden shadow-notion-card">
      {caption && (
        <div className="px-3.5 py-2 border-b border-hairline bg-canvas-soft/60 text-[11px] font-semibold text-ink-muted uppercase tracking-wider">
          {caption}
        </div>
      )}
      <div className="overflow-x-auto">
        <table className="w-full text-left border-collapse text-xs">
          <thead>
            <tr className="border-b border-hairline bg-canvas-soft/40 text-ink-muted">
              <th className="py-2 px-3.5 font-semibold w-[36%] sm:w-[34%]">Visible Label / Control</th>
              <th className="py-2 px-3.5 font-semibold">What It Means</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-hairline">
            {rows.map((row, idx) => (
              <tr key={`${row.element}-${idx}`} className="align-top">
                <td className="py-2.5 px-3.5 font-medium text-ink">{row.element}</td>
                <td className="py-2.5 px-3.5 text-ink-secondary leading-relaxed">{row.meaning}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
