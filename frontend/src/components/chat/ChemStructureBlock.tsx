"use client";

import React, { useEffect, useRef, useState } from "react";

interface SmilesItemProps {
  smiles: string;
  label?: string;
  compact?: boolean;
}

function isLikelySmiles(token: string): boolean {
  const s = token.trim();
  if (!s || s.length < 3 || /\s/.test(s)) return false;
  // Inorganic small molecules like HCl, H2O, NaOH, N2, CO2 stay text;
  // rings (c1..., C1...), branches (...), =, #, @, or multi-carbon chains render via SmilesDrawer.
  return /[()=#@]|1/.test(s) || /^[A-Za-z]{4,}$/.test(s);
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
          width: compact ? 150 : 210,
          height: compact ? 110 : 150,
          bondThickness: 1.4,
          bondLength: 18,
          shortBondLength: 0.82,
          bondSpacing: 4.5,
          fontSizeLarge: 11,
          fontSizeSmall: 7,
          padding: 12,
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
        const tree = SmilesDrawer.Parser.parse(smiles.trim(), {});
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
      <span className="inline-flex items-center rounded border border-black/10 bg-black/[0.03] px-2 py-1 font-mono text-[11px] dark:border-white/10 dark:bg-white/[0.04]">
        {label || smiles}
      </span>
    );
  }

  return (
    <div className="inline-flex flex-col items-center">
      <svg
        ref={svgRef}
        className={compact ? "h-[96px] w-[140px]" : "h-[135px] w-[195px]"}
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

  // chem-reaction: "reactants > conditions > products" (or multi-step chained with >)
  const rawSteps = trimmed.split(">").map((s) => s.trim());
  const renderSpeciesGroup = (group: string, keyPrefix: string) => {
    const parts = group
      .split(/\s+\+\s+/)
      .map((p) => p.trim())
      .filter(Boolean);
    return (
      <div className="flex flex-wrap items-center justify-center gap-1.5">
        {parts.map((part, idx) => {
          const [tok, lbl] = part.split("|").map((s) => s.trim());
          return (
            <React.Fragment key={`${keyPrefix}-${idx}`}>
              {idx > 0 ? (
                <span className="px-0.5 text-xs font-semibold text-ink-faint">+</span>
              ) : null}
              {isLikelySmiles(tok) ? (
                <SmilesSvg smiles={tok} label={lbl} compact />
              ) : (
                <span className="rounded bg-black/[0.04] px-1.5 py-0.5 font-mono text-[11px] font-medium text-ink dark:bg-white/[0.07]">
                  {lbl || tok}
                </span>
              )}
            </React.Fragment>
          );
        })}
      </div>
    );
  };

  // Format: A > cond > B  OR  A > cond1 > B > cond2 > C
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
        <div key={`arr-${i}`} className="flex flex-col items-center justify-center px-1.5 py-1">
          {cond ? (
            <span className="mb-0.5 max-w-[140px] text-center text-[10px] font-medium leading-tight text-primary">
              {cond}
            </span>
          ) : null}
          <span className="text-sm font-bold text-ink-secondary">───▶</span>
        </div>
      );
    }
  }

  return (
    <div className="my-2 flex flex-wrap items-center justify-center gap-2 overflow-x-auto rounded-lg border border-black/[0.08] bg-black/[0.02] p-2.5 dark:border-white/[0.09] dark:bg-white/[0.03]">
      {elements}
    </div>
  );
}
