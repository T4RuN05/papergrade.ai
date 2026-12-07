"use client";

import React, { useRef, useState } from "react";
import { Check, Copy, Printer } from "lucide-react";
import type { BriefData } from "./types";

function briefToText(data: BriefData): string {
  const lines: string[] = [data.header_title, ...data.header_meta, ""];
  for (const section of data.sections) {
    lines.push(section.heading.toUpperCase());
    for (const bullet of section.bullets) lines.push(`• ${bullet}`);
    lines.push("");
  }
  if (data.footer_note) lines.push(data.footer_note);
  return lines.join("\n").trim();
}

export default function PrintableBriefCard({ data }: { data: BriefData }) {
  const briefRef = useRef<HTMLDivElement | null>(null);
  const [copied, setCopied] = useState(false);

  const handleCopy = async () => {
    try {
      await navigator.clipboard.writeText(briefToText(data));
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1600);
    } catch {
      setCopied(false);
    }
  };

  const handlePrint = () => {
    if (typeof window === "undefined" || !briefRef.current) return;
    const root = document.createElement("div");
    root.id = "mark-print-root";
    root.innerHTML = briefRef.current.innerHTML;
    document.body.appendChild(root);
    document.body.classList.add("mark-printing-brief");
    const cleanup = () => {
      document.body.classList.remove("mark-printing-brief");
      root.remove();
      window.removeEventListener("afterprint", cleanup);
    };
    window.addEventListener("afterprint", cleanup);
    window.print();
    window.setTimeout(cleanup, 800);
  };

  return (
    <div>
      <div ref={briefRef} className="rounded-md border border-black/[0.08] p-2.5 dark:border-white/[0.09]">
        <div className="mb-1 text-[9px] font-semibold uppercase tracking-[0.14em] text-[#B7791F] dark:text-[#F6AD55]">
          {data.badge}
        </div>
        <h4 className="text-[13px] font-semibold leading-snug">{data.header_title}</h4>
        {data.header_meta.length ? (
          <p className="mt-0.5 text-[10px] text-[#787774] dark:text-[#9B9A97]">{data.header_meta.join(" • ")}</p>
        ) : null}
        <div className="mt-2 space-y-2">
          {data.sections.map((section, index) => (
            <div key={`${section.heading}-${index}`}>
              <div className="text-[10px] font-semibold uppercase tracking-wide text-[#787774] dark:text-[#9B9A97]">
                {section.heading}
              </div>
              <ul className="mt-0.5 space-y-0.5">
                {section.bullets.map((bullet, bulletIndex) => (
                  <li key={bulletIndex} className="flex gap-1 text-[10.5px] leading-snug">
                    <span aria-hidden="true" className="text-[#9B9A97]">
                      –
                    </span>
                    <span className="min-w-0">{bullet}</span>
                  </li>
                ))}
              </ul>
            </div>
          ))}
        </div>
        {data.footer_note ? (
          <p className="mt-2 border-t border-black/[0.06] pt-1.5 text-[9.5px] leading-snug text-[#787774] dark:border-white/[0.07] dark:text-[#9B9A97]">
            {data.footer_note}
          </p>
        ) : null}
      </div>

      <div className="mt-2 flex justify-end gap-1.5 print:hidden">
        <button
          type="button"
          onClick={handleCopy}
          className="inline-flex items-center gap-1 rounded-sm border border-black/[0.08] px-1.5 py-1 text-[10px] text-[#787774] hover:text-[#191919] dark:border-white/[0.09] dark:text-[#9B9A97] dark:hover:text-[#F6F5F4]"
        >
          {copied ? <Check className="h-3 w-3" /> : <Copy className="h-3 w-3" />}
          {copied ? "Copied" : "Copy text"}
        </button>
        <button
          type="button"
          onClick={handlePrint}
          className="inline-flex items-center gap-1 rounded-sm border border-black/[0.08] px-1.5 py-1 text-[10px] text-[#787774] hover:text-[#191919] dark:border-white/[0.09] dark:text-[#9B9A97] dark:hover:text-[#F6F5F4]"
        >
          <Printer className="h-3 w-3" />
          Print
        </button>
      </div>

      <style jsx global>{`
        #mark-print-root {
          display: none;
        }
        @media print {
          body.mark-printing-brief > *:not(#mark-print-root) {
            display: none !important;
          }
          body.mark-printing-brief #mark-print-root {
            display: block !important;
            padding: 24px;
            color: #191919 !important;
            background: #ffffff !important;
            font-size: 12px;
            line-height: 1.45;
          }
          body.mark-printing-brief #mark-print-root * {
            color: #191919 !important;
            border-color: #dddddd !important;
            background: transparent !important;
          }
        }
      `}</style>
    </div>
  );
}
