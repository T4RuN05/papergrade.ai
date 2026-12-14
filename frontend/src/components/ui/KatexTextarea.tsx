"use client";

import React, { useEffect, useRef, useState } from "react";
import { MathText, hasLatexMath } from "./MathText";

export interface KatexTextareaProps {
  label?: string;
  value: string;
  onChange: (next: string) => void;
  placeholder?: string;
  rows?: number;
  maxHeight?: number;
  required?: boolean;
  className?: string;
}

export function KatexTextarea({
  label,
  value,
  onChange,
  placeholder,
  rows = 3,
  maxHeight = 220,
  required = false,
  className = "",
}: KatexTextareaProps) {
  const textareaRef = useRef<HTMLTextAreaElement | null>(null);
  const [forcePreview, setForcePreview] = useState(false);
  const showMath = hasLatexMath(value);
  const hasRichFormatting = /\*\*[^*\n]+\*\*|`[^`\n]+`|\n|^[\t ]*(?:[-*•]|\d+[.)])\s/m.test(value);
  const showCanvas = showMath || hasRichFormatting || (forcePreview && value.trim().length > 0);

  useEffect(() => {
    const el = textareaRef.current;
    if (!el) return;
    el.style.height = "auto";
    const nextHeight = Math.min(el.scrollHeight, maxHeight);
    el.style.height = `${Math.max(nextHeight, rows * 24)}px`;
    el.style.overflowY = el.scrollHeight > maxHeight ? "auto" : "hidden";
  }, [value, maxHeight, rows]);

  return (
    <div className={`space-y-1.5 ${className}`}>
      <div className="flex flex-wrap items-center justify-between gap-2">
        {label ? (
          <label className="font-semibold text-ink text-xs">{label}</label>
        ) : (
          <span />
        )}
        <button
          type="button"
          onClick={() => setForcePreview((p) => !p)}
          className={`px-1.5 py-0.5 rounded-xs border text-[10px] font-mono font-medium transition-colors cursor-pointer ${
            showCanvas
              ? "border-primary/40 bg-primary/[0.06] text-primary"
              : "border-hairline bg-surface text-ink-muted hover:text-ink"
          }`}
        >
          {showMath ? "KaTeX Math" : "Preview"}
        </button>
      </div>

      <textarea
        ref={textareaRef}
        required={required}
        rows={rows}
        value={value}
        onChange={(e) => onChange(e.target.value)}
        placeholder={placeholder}
        style={{ maxHeight: `${maxHeight}px` }}
        className="w-full resize-none rounded-xs border border-hairline bg-surface p-2.5 text-xs leading-relaxed text-ink placeholder:text-ink-faint focus:border-primary focus:outline-none"
      />

      {showCanvas && (
        <div className="rounded-md border border-hairline bg-surface p-2.5 space-y-1">
          <div className="text-[10px] font-mono uppercase tracking-wider text-ink-muted">
            KaTeX Preview Canvas
          </div>
          <div className="text-xs text-ink leading-relaxed overflow-x-auto">
            <MathText text={value} rich />
          </div>
        </div>
      )}
    </div>
  );
}
