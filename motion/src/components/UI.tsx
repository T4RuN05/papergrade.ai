import React from "react";
import { theme, radius } from "../theme";
import { FONT } from "../fonts";

export const Chip: React.FC<{
  children: React.ReactNode;
  tone?: "neutral" | "blue" | "green" | "amber" | "red";
  style?: React.CSSProperties;
}> = ({ children, tone = "neutral", style }) => {
  const tones = {
    neutral: { bg: "#F1F0ED", fg: theme.inkSecondary, bd: theme.hairline },
    blue: { bg: "#E8F2FD", fg: theme.primary, bd: "#CFE3F8" },
    green: { bg: "#E9F7EC", fg: "#0F7B3E", bd: "#CDEBD5" },
    amber: { bg: "#FFF4E5", fg: theme.warning, bd: "#F5D9B8" },
    red: { bg: "#FDF0EE", fg: theme.danger, bd: "#F3D3CD" },
  }[tone];
  return (
    <span
      style={{
        display: "inline-flex",
        alignItems: "center",
        gap: 6,
        padding: "4px 9px",
        borderRadius: radius.chip,
        background: tones.bg,
        color: tones.fg,
        border: `1px solid ${tones.bd}`,
        fontSize: 11,
        fontWeight: 600,
        whiteSpace: "nowrap",
        ...style,
      }}
    >
      {children}
    </span>
  );
};

/** A single answer-sheet page drawn as vector lines. */
export const PaperSheet: React.FC<{
  width: number;
  height: number;
  title?: string;
  children?: React.ReactNode;
  style?: React.CSSProperties;
}> = ({ width, height, title, children, style }) => (
  <div
    style={{
      width,
      height,
      background: "#FFFFFF",
      border: `1px solid ${theme.hairline}`,
      borderRadius: 6,
      boxShadow: theme.shadowCard,
      padding: width * 0.09,
      boxSizing: "border-box",
      position: "relative",
      overflow: "hidden",
      ...style,
    }}
  >
    {title && (
      <div
        style={{
          fontFamily: FONT,
          fontSize: width * 0.035,
          fontWeight: 700,
          color: theme.ink,
          letterSpacing: "-0.01em",
          marginBottom: width * 0.03,
        }}
      >
        {title}
      </div>
    )}
    <div style={{ display: "flex", flexDirection: "column", gap: width * 0.022 }}>
      {[62, 100, 94, 100, 72, 88, 54].map((w, i) => (
        <div
          key={i}
          style={{
            height: width * 0.012,
            width: `${w}%`,
            borderRadius: 2,
            background: i === 0 ? "#DCE9F7" : "#EFEDEA",
          }}
        />
      ))}
    </div>
    {children}
  </div>
);

export const Phone: React.FC<{
  children: React.ReactNode;
  width?: number;
  style?: React.CSSProperties;
}> = ({ children, width = 300, style }) => {
  const height = width * 2.03;
  return (
    <div
      style={{
        width,
        height,
        borderRadius: width * 0.13,
        background: "#111111",
        padding: width * 0.026,
        boxShadow: "0 26px 60px rgba(0,0,0,0.22), 0 8px 18px rgba(0,0,0,0.12)",
        boxSizing: "border-box",
        ...style,
      }}
    >
      <div
        style={{
          width: "100%",
          height: "100%",
          borderRadius: width * 0.105,
          background: theme.surface,
          overflow: "hidden",
          position: "relative",
        }}
      >
        {children}
      </div>
    </div>
  );
};

export const StatusDot: React.FC<{ color: string; size?: number }> = ({ color, size = 6 }) => (
  <span style={{ width: size, height: size, borderRadius: 999, background: color, display: "inline-block" }} />
);

export const label: React.CSSProperties = {
  fontFamily: FONT,
  fontSize: 11,
  letterSpacing: "0.08em",
  textTransform: "uppercase",
  color: theme.inkFaint,
  fontWeight: 600,
};

export const captionPill: React.CSSProperties = {
  position: "absolute",
  left: 0,
  right: 0,
  bottom: 30,
  display: "flex",
  justifyContent: "center",
};
