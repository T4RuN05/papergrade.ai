"use client";

import React, { useEffect, useRef, useState } from "react";

interface SmilesItemProps {
  smiles: string;
  label?: string;
  compact?: boolean;
}

const SUBSCRIPTS: Record<string, string> = {
  "0": "₀", "1": "₁", "2": "₂", "3": "₃", "4": "₄",
  "5": "₅", "6": "₆", "7": "₇", "8": "₈", "9": "₉",
};

function formatChemFormula(text: string): string {
  // Turn "CH3CH2OH" / "H2O" / "AlCl3" into clean subscripted formulas without touching "443 K"
  return text.replace(/([A-Za-z)\]])(\d+)/g, (_, pre, digits) => {
    const sub = String(digits)
      .split("")
      .map((d) => SUBSCRIPTS[d] || d)
      .join("");
    return `${pre}${sub}`;
  });
}

function isLikelySmiles(token: string): boolean {
  const s = token.trim();
  if (!s || s.length < 4 || /\s/.test(s)) return false;
  // Render as 2D SVG when it contains ring closures (1-9 after atom) or SMILES branches/stereocenters
  return /[a-zA-Z][1-9]/.test(s) || /[()#@\\/]/.test(s);
}

function normalizeLlmSmiles(raw: string): string {
  return raw
    .trim()
    .replace(/COOH/g, "C(=O)O")
    .replace(/CHO/g, "C=O")
    .replace(/CH3/g, "C")
    .replace(/CH2/g, "C")
    .replace(/NH2/g, "N")
    .replace(/OH/g, "O")
    .replace(/SH/g, "S");
}

function parseSmilesSafe(SmilesDrawer: any, raw: string) {
  const s = raw.trim();
  try {
    return SmilesDrawer.Parser.parse(s, {});
  } catch {
    const norm = normalizeLlmSmiles(s);
    return SmilesDrawer.Parser.parse(norm, {});
  }
}

function SmilesSvg({ smiles, label, compact }: SmilesItemProps) {
  const svgRef = useRef<SVGSVGElement | null>(null);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    let cancelled = false;
    setFailed(false);
    (async () => {
      try {
        const mod = await import("smiles-drawer");
        const SmilesDrawer: any = mod.default || mod;
        if (cancelled || !svgRef.current) return;
        const isDark =
          typeof document !== "undefined" &&
          document.documentElement.classList.contains("dark");
        const themeName = isDark ? "dark" : "light";
        const drawer = new SmilesDrawer.SvgDrawer({
          width: compact ? 104 : 180,
          height: compact ? 78 : 135,
          bondThickness: compact ? 1.1 : 1.3,
          bondLength: compact ? 14 : 18,
          shortBondLength: 0.82,
          bondSpacing: compact ? 3.4 : 4.2,
          fontSizeLarge: compact ? 6.5 : 8,
          fontSizeSmall: compact ? 4.5 : 5.5,
          padding: compact ? 8 : 10,
          themes: {
            light: {
              C: "#191919",
              O: "#D93025",
              N: "#1A73E8",
              F: "#188038",
              CL: "#188038",
              BR: "#A50E0E",
              I: "#7627BB",
              S: "#B06000",
              P: "#E37400",
              H: "#5F6368",
              BACKGROUND: "transparent",
            },
            dark: {
              C: "#F1F3F4",
              O: "#F28B82",
              N: "#8AB4F8",
              F: "#81C995",
              CL: "#81C995",
              BR: "#F6AEA9",
              I: "#D7AEFB",
              S: "#FDD663",
              P: "#FCAD70",
              H: "#9AA0A6",
              BACKGROUND: "transparent",
            },
          },
        });
        const tree = parseSmilesSafe(SmilesDrawer, smiles);
        svgRef.current.innerHTML = "";
        drawer.draw(tree, svgRef.current, themeName);
      } catch {
        if (!cancelled) setFailed(true);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [smiles, compact]);

  if (failed) {
    return (
      <span className="inline-flex shrink-0 items-center rounded border border-black/10 bg-black/[0.03] px-2 py-1 font-mono text-[11px] dark:border-white/10 dark:bg-white/[0.04]">
        {label || formatChemFormula(smiles)}
      </span>
    );
  }

  return (
    <div className="inline-flex shrink-0 flex-col items-center">
      <svg
        ref={svgRef}
        className={compact ? "h-[78px] w-[104px]" : "h-[128px] w-[176px]"}
        role="img"
        aria-label={label || smiles}
      />
      {label ? (
        <span className="mt-0.5 text-center text-[10.5px] font-medium text-ink-secondary">
          {label}
        </span>
      ) : null}
    </div>
  );
}

export default function ChemStructureBlock({
  code,
  mode,
}: {
  code: string;
  mode: "smiles" | "chem-reaction";
}) {
  const trimmed = code.trim();
  if (!trimmed) return null;

  if (mode === "smiles") {
    const lines = trimmed
      .split(/\r?\n/)
      .map((l) => l.trim())
      .filter(Boolean);
    return (
      <div className="my-2 flex flex-wrap items-center justify-center gap-3 rounded-lg border border-black/[0.08] bg-black/[0.02] p-2.5 dark:border-white/[0.09] dark:bg-white/[0.03]">
        {lines.map((line, i) => {
          const [smi, lbl] = line.split("|").map((s) => s.trim());
          return <SmilesSvg key={`${i}-${smi}`} smiles={smi} label={lbl} />;
        })}
      </div>
    );
  }

  // chem-reaction: "reactants > conditions > products" (single horizontal row on mobile with scroll)
  const rawSteps = trimmed.split(">").map((s) => s.trim());
  const renderSpeciesGroup = (group: string, keyPrefix: string) => {
    const parts = group
      .split(/\s+\+\s+/)
      .map((p) => p.trim())
      .filter(Boolean);
    return (
      <div className="flex shrink-0 flex-nowrap items-center gap-1">
        {parts.map((part, idx) => {
          const [tok, lbl] = part.split("|").map((s) => s.trim());
          return (
            <React.Fragment key={`${keyPrefix}-${idx}`}>
              {idx > 0 ? (
                <span className="px-0.5 text-[11px] font-semibold text-ink-faint">+</span>
              ) : null}
              {isLikelySmiles(tok) ? (
                <SmilesSvg smiles={tok} label={lbl} compact />
              ) : (
                <span className="shrink-0 whitespace-nowrap rounded bg-black/[0.04] px-1.5 py-0.5 font-mono text-[11px] font-medium text-ink dark:bg-white/[0.07]">
                  {lbl || formatChemFormula(tok)}
                </span>
              )}
            </React.Fragment>
          );
        })}
      </div>
    );
  };

  const elements: React.ReactNode[] = [];
  for (let i = 0; i < rawSteps.length; i++) {
    if (i % 2 === 0) {
      elements.push(
        <React.Fragment key={`sp-${i}`}>
          {renderSpeciesGroup(rawSteps[i], `sp-${i}`)}
        </React.Fragment>
      );
    } else {
      const cond = rawSteps[i];
      elements.push(
        <div key={`arr-${i}`} className="flex shrink-0 flex-col items-center justify-center px-1">
          {cond ? (
            <span className="mb-0.5 max-w-[110px] text-center text-[9.5px] font-medium leading-tight text-primary">
              {formatChemFormula(cond)}
            </span>
          ) : null}
          <span className="text-xs font-bold text-ink-secondary">──▶</span>
        </div>
      );
    }
  }

  return (
    <div className="my-2 flex flex-nowrap items-center justify-start sm:justify-center gap-1.5 overflow-x-auto rounded-lg border border-black/[0.08] bg-black/[0.02] px-2.5 py-2 dark:border-white/[0.09] dark:bg-white/[0.03]">
      {elements}
    </div>
  );
}
