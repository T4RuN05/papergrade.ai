import React, { useId } from "react";
import { theme } from "../theme";
import { FONT } from "../fonts";
import { VIEWBOX, OUTLINES, SHAPES, GRADIENTS } from "../brand/logo-paths";

// Paint order mirrors frontend LogoLoader: bowl behind the ribbon, leaf on top of the fold.
const FILL_ORDER = [
  ["bowl", "bowl"],
  ["stem", "stem"],
  ["fold", "fold"],
  ["leaf", "leaf"],
  ["l1", "l1"],
  ["l2", "l1"],
  ["l3", "l1"],
] as const;

const TRACE_ORDER = ["ribbon", "bowl", "leaf", "l1", "l2", "l3"] as const;
const TRACE_STAGGER = 0.08;

const clamp01 = (v: number) => Math.min(1, Math.max(0, v));

/**
 * The PaperGrade AI mark, drawn from the app's traced vector paths.
 * `trace` (0→1) draws the outline; `fill` (0→1) resolves the gradient fill and dissolves the outline.
 */
export const LogoMark: React.FC<{
  size: number;
  trace?: number;
  fill?: number;
  style?: React.CSSProperties;
}> = ({ size, trace = 1, fill = 1, style }) => {
  const uid = useId().replace(/[^a-zA-Z0-9_-]/g, "");
  const id = (name: string) => `pg-${uid}-${name}`;
  const span = 1 - TRACE_STAGGER * (TRACE_ORDER.length - 1);

  return (
    <svg
      width={size}
      height={size}
      viewBox={VIEWBOX}
      aria-label="PaperGrade AI"
      style={{ display: "block", overflow: "visible", flexShrink: 0, ...style }}
    >
      <defs>
        {(Object.keys(GRADIENTS) as (keyof typeof GRADIENTS)[]).map((name) => {
          const g = GRADIENTS[name];
          return (
            <linearGradient key={name} id={id(name)} gradientUnits="userSpaceOnUse" x1={g.x1} y1={g.y1} x2={g.x2} y2={g.y2}>
              {g.stops.map(([offset, color]: readonly [number, string]) => (
                <stop key={offset} offset={offset} stopColor={color} />
              ))}
            </linearGradient>
          );
        })}
      </defs>

      <g opacity={fill}>
        {FILL_ORDER.map(([key, grad]) => (
          <path
            key={key}
            d={SHAPES[key]}
            fill={`url(#${id(grad)})`}
            stroke={`url(#${id(grad)})`}
            strokeWidth="1.2"
            strokeLinejoin="round"
          />
        ))}
      </g>

      {fill < 1 && (
        <g fill="none" stroke={theme.primary} strokeWidth={5} strokeLinecap="round" strokeLinejoin="round" opacity={1 - fill}>
          {TRACE_ORDER.map((key, i) => {
            const p = clamp01((trace - i * TRACE_STAGGER) / span);
            return <path key={key} d={OUTLINES[key]} pathLength={1} strokeDasharray="1 1" strokeDashoffset={1 - p} />;
          })}
        </g>
      )}
    </svg>
  );
};

/** "PaperGrade AI" wordmark, as the app's sidebar and navbar set it. */
export const Wordmark: React.FC<{ size: number; style?: React.CSSProperties }> = ({ size, style }) => (
  <span
    style={{
      fontFamily: FONT,
      fontSize: size,
      fontWeight: 700,
      letterSpacing: "-0.02em",
      color: theme.ink,
      whiteSpace: "nowrap",
      ...style,
    }}
  >
    PaperGrade <span style={{ color: theme.primary, fontWeight: 600 }}>AI</span>
  </span>
);

/** Mark + wordmark lockup, optional sub-label (mirrors AdminSidebar brand header). */
export const BrandLockup: React.FC<{
  markSize: number;
  textSize: number;
  sub?: string;
  gap?: number;
}> = ({ markSize, textSize, sub, gap = 10 }) => (
  <div style={{ display: "flex", alignItems: "center", gap }}>
    <LogoMark size={markSize} />
    <div style={{ display: "flex", flexDirection: "column", lineHeight: 1.15 }}>
      <Wordmark size={textSize} />
      {sub && (
        <span style={{ fontFamily: FONT, fontSize: textSize * 0.75, color: theme.inkFaint, marginTop: 2 }}>{sub}</span>
      )}
    </div>
  </div>
);
