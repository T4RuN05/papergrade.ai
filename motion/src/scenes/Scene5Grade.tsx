import React from "react";
import { AbsoluteFill, interpolate, spring, useCurrentFrame, useVideoConfig } from "remotion";
import { theme, radius } from "../theme";
import { FONT } from "../fonts";
import { Card, RoleBadge, Shell } from "../components/Chrome";
import { Chip, PaperSheet } from "../components/UI";

const SCORES = [
  { q: "Q1", topic: "Units & dimensions", value: 10.0, max: 10 },
  { q: "Q2", topic: "Kinetic theory", value: 9.0, max: 10 },
  { q: "Q3", topic: "Carnot engine", value: 5.0, max: 5 },
  { q: "Q4", topic: "Thermodynamic work", value: 6.5, max: 10 },
  { q: "Q5", topic: "Heat transfer", value: 10.0, max: 10 },
  { q: "Q6", topic: "Graph reading", value: 4.0, max: 5 },
];

const BASE_TOTAL = 44.5;

export const Scene5Grade: React.FC = () => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();

  const beam = interpolate(frame, [24, 96], [0, 1], { extrapolateLeft: "clamp", extrapolateRight: "clamp" });
  const scored = (i: number) => frame > 52 + i * 12;

  const overridden = frame >= 204;
  const total = interpolate(frame, [140, 172], [0, BASE_TOTAL], { extrapolateLeft: "clamp", extrapolateRight: "clamp" }) + (overridden ? 0.5 : 0);

  const cursorX = interpolate(frame, [176, 200], [1480, 1150], { extrapolateLeft: "clamp", extrapolateRight: "clamp", easing: (t) => 1 - Math.pow(1 - t, 3) });
  const cursorY = interpolate(frame, [176, 200], [900, 372], { extrapolateLeft: "clamp", extrapolateRight: "clamp", easing: (t) => 1 - Math.pow(1 - t, 3) });
  const click = frame > 202 && frame < 210 ? 0.9 : 1;

  const regions = [
    { top: 120, left: 60, w: 380, h: 130, label: "Q1" },
    { top: 268, left: 60, w: 400, h: 150, label: "Q3" },
    { top: 436, left: 60, w: 360, h: 160, label: "Q4" },
  ];

  return (
    <Shell active="Exams" headerRight={<div style={{ fontSize: 12, color: theme.inkMuted }}>Physics Mock 02 · Batch Alpha</div>}>
      <div style={{ padding: "22px 30px 84px", fontFamily: FONT, display: "flex", gap: 18, height: "100%", boxSizing: "border-box" }}>
        {/* Sheet viewer */}
        <Card style={{ flex: 1.55, padding: 16, position: "relative", overflow: "hidden" }}>
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 12 }}>
            <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
              <span style={{ fontSize: 12, fontWeight: 600, color: theme.ink }}>BVI-C2-004 · Ananya B.</span>
              <Chip tone="blue">Page 3 / 3</Chip>
            </div>
            <div style={{ fontSize: 11, color: theme.inkFaint }}>Scan quality · good</div>
          </div>

          <div style={{ position: "relative", width: 560, margin: "0 auto" }}>
            <PaperSheet width={560} height={660} title="Answer 3 — Carnot cycle">
              <div style={{ position: "absolute", left: 34, top: 96, right: 34, fontSize: 12, lineHeight: 1.9, color: "#31302E", fontFamily: "monospace" }}>
                η = 1 − (T_c / T_h)
                <br />
                = 1 − 300/600
                <br />
                = 0.50 → 50%
              </div>
            </PaperSheet>

            {regions.map((r, i) => {
              const on = beam * 1.1 > r.top / 660;
              return (
                <div
                  key={r.label}
                  style={{
                    position: "absolute",
                    left: r.left,
                    top: r.top,
                    width: r.w,
                    height: r.h,
                    border: `1.5px ${on ? "solid" : "dashed"} ${on ? theme.primary : "#D8D5D0"}`,
                    borderRadius: 4,
                    background: on ? "rgba(0,117,222,0.06)" : "transparent",
                  }}
                />
              );
            })}

            {/* Scan beam */}
            <div
              style={{
                position: "absolute",
                left: 0,
                right: 0,
                top: beam * 640,
                height: 3,
                background: theme.primary,
                opacity: beam < 1 ? 1 : 0,
              }}
            />
          </div>
        </Card>

        {/* Scoring panel */}
        <Card style={{ flex: 1, padding: 20, display: "flex", flexDirection: "column" }}>
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 4 }}>
            <div style={{ fontSize: 13, fontWeight: 600, color: theme.ink }}>Evaluation</div>
            <Chip tone={frame > 190 ? "green" : "blue"}>{frame > 190 ? "Teacher reviewed" : "AI grading"}</Chip>
          </div>
          <div style={{ fontSize: 11, color: theme.inkMuted, marginBottom: 14 }}>Scheme locked · 6 questions</div>

          {SCORES.map((s, i) => {
            const on = scored(i);
            const isQ2 = s.q === "Q2";
            const val = isQ2 && overridden ? 9.5 : s.value;
            return (
              <div
                key={s.q}
                style={{
                  display: "flex",
                  alignItems: "center",
                  justifyContent: "space-between",
                  padding: "8px 10px",
                  borderRadius: 5,
                  background: isQ2 && overridden ? "#F7FBFF" : "transparent",
                  border: `1px solid ${isQ2 && overridden ? "#CFE3F8" : "transparent"}`,
                  marginBottom: 2,
                }}
              >
                <div style={{ display: "flex", alignItems: "center", gap: 9 }}>
                  <span style={{ fontSize: 10, fontWeight: 700, color: theme.inkFaint, width: 18 }}>{s.q}</span>
                  <span style={{ fontSize: 12, color: on ? theme.ink : theme.inkFaint }}>{s.topic}</span>
                </div>
                <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
                  {isQ2 && overridden && <span style={{ fontSize: 9.5, color: theme.warning }}>edited</span>}
                  <span
                    style={{
                      fontSize: 12,
                      fontWeight: 600,
                      fontVariantNumeric: "tabular-nums",
                      color: on ? (isQ2 && overridden ? theme.warning : theme.ink) : theme.inkFaint,
                    }}
                  >
                    {on ? val.toFixed(1) : "—"} / {s.max}
                  </span>
                </div>
              </div>
            );
          })}

          <div style={{ flex: 1 }} />

          <div
            style={{
              borderTop: `1px solid ${theme.hairline}`,
              paddingTop: 12,
              display: "flex",
              alignItems: "flex-end",
              justifyContent: "space-between",
            }}
          >
            <div>
              <div style={{ fontSize: 10.5, color: theme.inkFaint, marginBottom: 4 }}>TOTAL</div>
              <div style={{ fontSize: 38, fontWeight: 700, letterSpacing: "-0.03em", color: theme.ink, fontVariantNumeric: "tabular-nums", lineHeight: 1 }}>
                {total.toFixed(1)}
                <span style={{ fontSize: 15, color: theme.inkFaint, fontWeight: 500 }}> / 50</span>
              </div>
            </div>
            <div style={{ textAlign: "right" }}>
              <div style={{ fontSize: 10.5, color: theme.inkFaint, marginBottom: 4 }}>TIME</div>
              <div style={{ fontSize: 15, color: theme.inkSecondary, fontVariantNumeric: "tabular-nums" }}>00:09</div>
            </div>
          </div>
        </Card>
      </div>

      <svg
        width="18"
        height="22"
        viewBox="0 0 18 22"
        style={{ position: "absolute", left: cursorX, top: cursorY, zIndex: 60, filter: "drop-shadow(0 2px 3px rgba(0,0,0,.25))", transform: `scale(${click})`, transformOrigin: "top left" }}
      >
        <path d="M1 1 L1 17 L5.5 13 L8.6 20 L11.6 18.6 L8.5 11.8 L14.4 11.8 Z" fill="#111" stroke="#fff" strokeWidth="1.4" strokeLinejoin="round" />
      </svg>

      <RoleBadge role="ADMIN" />
      <AbsoluteFill style={{ pointerEvents: "none" }}>
        <div style={{ position: "absolute", left: 0, right: 0, bottom: 26, display: "flex", justifyContent: "center" }}>
          <div
            style={{
              padding: "9px 16px",
              borderRadius: radius.pill,
              background: "rgba(255,255,255,0.94)",
              border: `1px solid ${theme.hairline}`,
              fontSize: 13,
              color: theme.inkSecondary,
              boxShadow: theme.shadowCard,
              opacity: interpolate(frame, [10, 26], [0, 1], { extrapolateRight: "clamp" }),
            }}
          >
            AI grades in parallel · you keep the final say
          </div>
        </div>
      </AbsoluteFill>
    </Shell>
  );
};
