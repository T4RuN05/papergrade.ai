"use client";

import React, { useRef, useState } from "react";
import { MathText, hasLatexMath } from "./MathText";

const MATH_SNIPPETS: { label: string; insert: string; title: string }[] = [
  { label: "$…$", insert: "$$", title: "Inline math ($...$)" },
  { label: "a/b", insert: "$\\frac{a}{b}$", title: "Fraction" },
  { label: "x²", insert: "$x^{2}$", title: "Superscript / power" },
  { label: "√", insert: "$\\sqrt{x}$", title: "Square root" },
  { label: "Δ", insert: "$\\Delta$", title: "Delta" },
  { label: "→", insert: "$\\rightarrow$", title: "Reaction / implication arrow" },
];

export interface KatexTextareaProps {
  label?: string;
  value: string;
  onChange: (next: string) => void;
  placeholder?: string;
  rows?: number;
  required?: boolean;
  className?: string;
}

export function KatexTextarea({
  label,
  value,
  onChange,
  placeholder,
  rows = 3,
  required = false,
  className = "",
}: KatexTextareaProps) {
  const textareaRef = useRef<HTMLTextAreaElement | null>(null);
  const [forcePreview, setForcePreview] = useState(false);
  const showMath = hasLatexMath(value);
  const showCanvas = showMath || (forcePreview && value.trim().length > 0);

  const insertSnippet = (snippet: string) => {
    const el = textareaRef.current;
    if (!el) {
      onChange(value + snippet);
      return;
    }
    const start = el.selectionStart ?? value.length;
    const end = el.selectionEnd ?? value.length;
    const next = value.slice(0, start) + snippet + value.slice(end);
    onChange(next);
    const cursorPos = snippet === "$$" ? start + 1 : start + snippet.length;
    requestAnimationFrame(() => {
      el.focus();
      el.setSelectionRange(cursorPos, cursorPos);
    });
  };

  return (
    <div className={`space-y-1.5 ${className}`}>
      <div className="flex flex-wrap items-center justify-between gap-2">
        {label ? (
          <label className="font-semibold text-ink text-xs">{label}</label>
        ) : (
          <span />
        )}
        <div className="flex flex-wrap items-center gap-1">
          {MATH_SNIPPETS.map((s) => (
            <button
              key={s.label}
              type="button"
              title={s.title}
              onClick={() => insertSnippet(s.insert)}
              className="px-1.5 py-0.5 rounded-xs border border-hairline bg-surface hover:bg-canvas-soft text-[10px] font-mono text-ink-secondary hover:text-ink transition-colors cursor-pointer"
            >
              {s.label}
            </button>
          ))}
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
      </div>

      <textarea
        ref={textareaRef}
        required={required}
        rows={rows}
        value={value}
        onChange={(e) => onChange(e.target.value)}
        placeholder={placeholder}
        className="w-full rounded-xs border border-hairline bg-surface p-2.5 text-xs text-ink placeholder:text-ink-faint focus:border-primary focus:outline-none"
      />

      {showCanvas && (
        <div className="rounded-md border border-hairline bg-surface p-2.5 space-y-1">
          <div className="text-[10px] font-mono uppercase tracking-wider text-ink-muted">
            KaTeX Preview Canvas
          </div>
          <div className="text-xs text-ink leading-relaxed overflow-x-auto">
            <MathText text={value} />
          </div>
        </div>
      )}
    </div>
  );
}
