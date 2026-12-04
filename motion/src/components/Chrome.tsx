import React from "react";
import { AbsoluteFill, interpolate, useCurrentFrame } from "remotion";
import { theme, radius } from "../theme";
import { FONT } from "../fonts";
import { BrandLockup } from "./Brand";

/** Small uppercase role badge — the device that tells both audiences who they are. */
export const RoleBadge: React.FC<{ role: string | null; frameOffset?: number }> = ({
  role,
  frameOffset = 0,
}) => {
  const frame = useCurrentFrame() - frameOffset;
  if (!role) return null;
  const opacity = interpolate(frame, [0, 12], [0, 1], { extrapolateLeft: "clamp" });
  const y = interpolate(frame, [0, 12], [6, 0], { extrapolateLeft: "clamp" });

  const tone =
    role === "ADMIN"
      ? { fg: theme.inkSecondary, bg: "#EFEEEB" }
      : role === "FACULTY"
      ? { fg: theme.warning, bg: "#FFF4E5" }
      : { fg: theme.primary, bg: "#E8F2FD" };

  return (
    <div
      style={{
        position: "absolute",
        bottom: 28,
        left: 260,
        opacity,
        transform: `translateY(${y}px)`,
        display: "flex",
        alignItems: "center",
        gap: 8,
        padding: "7px 12px",
        borderRadius: radius.pill,
        background: tone.bg,
        color: tone.fg,
        fontFamily: FONT,
        fontSize: 12,
        fontWeight: 700,
        letterSpacing: "0.14em",
        zIndex: 50,
      }}
    >
      <span
        style={{
          width: 6,
          height: 6,
          borderRadius: 999,
          background: tone.fg,
          opacity: 0.85,
        }}
      />
      {role} VIEW
    </div>
  );
};

/** Two-clause caption: dark lead, gray tail — the reference's phrase reveal. */
export const Caption: React.FC<{
  lead: string;
  tail: string;
  startFrame: number;
  size?: number;
}> = ({ lead, tail, startFrame, size = 40 }) => {
  const frame = useCurrentFrame();
  const words = `${lead} ${tail}`.split(" ");
  return (
    <div
      style={{
        display: "flex",
        flexWrap: "wrap",
        justifyContent: "center",
        gap: `0 ${size * 0.26}px`,
        maxWidth: 1180,
        fontFamily: FONT,
        fontSize: size,
        lineHeight: 1.25,
        fontWeight: 600,
        letterSpacing: "-0.02em",
      }}
    >
      {words.map((w, i) => {
        const isLead = i < lead.split(" ").length;
        const f = startFrame + i * 2.5;
        const p = interpolate(frame, [f, f + 12], [0, 1], {
          extrapolateLeft: "clamp",
          extrapolateRight: "clamp",
        });
        return (
          <span
            key={`${w}-${i}`}
            style={{
              color: isLead ? theme.ink : theme.inkFaint,
              opacity: p,
              transform: `translateY(${(1 - p) * 10}px)`,
              filter: p < 1 ? `blur(${(1 - p) * 4}px)` : undefined,
            }}
          >
            {w}
          </span>
        );
      })}
    </div>
  );
};

/** Persistent app shell — the demo's continuity device. */
export const Shell: React.FC<{
  active: string;
  children: React.ReactNode;
  headerRight?: React.ReactNode;
}> = ({ active, children, headerRight }) => {
  const items = [
    { label: "Overview", icon: "▦" },
    { label: "Exams", icon: "▤" },
    { label: "Batches", icon: "▥" },
    { label: "Students", icon: "◍" },
    { label: "Revaluation", icon: "⚑" },
  ];
  return (
    <AbsoluteFill style={{ background: theme.canvas, fontFamily: FONT }}>
      {/* Sidebar */}
      <div
        style={{
          position: "absolute",
          left: 0,
          top: 0,
          bottom: 0,
          width: 232,
          background: theme.canvas,
          borderRight: `1px solid ${theme.hairline}`,
          padding: "26px 14px",
        }}
      >
        <div style={{ padding: "0 8px 24px" }}>
          <BrandLockup markSize={30} textSize={14} sub="Root Enterprise Desk" />
        </div>
        {items.map((it) => {
          const on = it.label === active;
          return (
            <div
              key={it.label}
              style={{
                display: "flex",
                alignItems: "center",
                gap: 10,
                padding: "9px 10px",
                marginBottom: 2,
                borderRadius: radius.chip,
                background: on ? "#EFEEEB" : "transparent",
                color: on ? theme.ink : theme.inkMuted,
                fontSize: 13,
                fontWeight: on ? 600 : 500,
              }}
            >
              <span style={{ fontSize: 12, opacity: 0.7 }}>{it.icon}</span>
              {it.label}
            </div>
          );
        })}
      </div>

      {/* Header */}
      <div
        style={{
          position: "absolute",
          left: 232,
          right: 0,
          top: 0,
          height: 64,
          borderBottom: `1px solid ${theme.hairline}`,
          background: theme.canvas,
          display: "flex",
          alignItems: "center",
          justifyContent: "space-between",
          padding: "0 28px",
        }}
      >
        <div style={{ display: "flex", alignItems: "center", gap: 10, fontSize: 13, color: theme.inkMuted }}>
          <span style={{ color: theme.ink, fontWeight: 600 }}>Borivali</span>
          <span style={{ color: theme.inkFaint }}>/</span>
          <span>CATCH 25</span>
        </div>
        <div style={{ display: "flex", alignItems: "center", gap: 12 }}>{headerRight}</div>
      </div>

      {/* Content */}
      <div style={{ position: "absolute", left: 232, right: 0, top: 64, bottom: 0 }}>{children}</div>
    </AbsoluteFill>
  );
};

export const PrimaryButton: React.FC<{ children: React.ReactNode; width?: number }> = ({
  children,
  width,
}) => (
  <div
    style={{
      display: "inline-flex",
      alignItems: "center",
      justifyContent: "center",
      gap: 8,
      height: 36,
      padding: "0 14px",
      width,
      background: theme.primary,
      color: "#fff",
      borderRadius: radius.input,
      fontSize: 13,
      fontWeight: 600,
      boxShadow: "0 1px 2px rgba(0,117,222,0.24)",
    }}
  >
    {children}
  </div>
);

export const Card: React.FC<{
  children: React.ReactNode;
  style?: React.CSSProperties;
}> = ({ children, style }) => (
  <div
    style={{
      background: theme.surface,
      border: `1px solid ${theme.hairline}`,
      borderRadius: radius.card,
      boxShadow: theme.shadowCard,
      ...style,
    }}
  >
    {children}
  </div>
);
