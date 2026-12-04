import React from "react";
import { AbsoluteFill, interpolate, spring, useCurrentFrame, useVideoConfig } from "remotion";
import { theme, radius } from "../theme";
import { FONT } from "../fonts";
import { Card, RoleBadge, Shell } from "../components/Chrome";
import { Chip, PaperSheet } from "../components/UI";

export const Scene6Appeal: React.FC = () => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();

  const enter = (d: number) => spring({ frame: frame - d, fps, config: { damping: 200, mass: 0.6 } });
  const revised = frame >= 96;
  const total = interpolate(frame, [110, 138], [45.0, 46.0], { extrapolateLeft: "clamp", extrapolateRight: "clamp" });
  const swap = interpolate(frame, [148, 166], [0, 1], { extrapolateLeft: "clamp", extrapolateRight: "clamp" });

  return (
    <Shell
      active="Revaluation"
      headerRight={<Chip tone="amber">1 appeal open</Chip>}
    >
      <div style={{ padding: "22px 30px", fontFamily: FONT, height: "100%", boxSizing: "border-box" }}>
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "flex-end", marginBottom: 16 }}>
          <div>
            <div style={{ fontSize: 12, color: theme.inkMuted, marginBottom: 5 }}>Revaluation · Physics Mock 02</div>
            <div style={{ fontSize: 22, fontWeight: 700, letterSpacing: "-0.02em", color: theme.ink }}>
              BVI-C2-004 · Ananya B.
            </div>
          </div>
          <Chip tone={revised ? "green" : "amber"}>{revised ? "Marks revised" : "Awaiting review"}</Chip>
        </div>

        <div style={{ display: "grid", gridTemplateColumns: "1.15fr 1fr", gap: 18, alignItems: "start" }}>
          {/* Left — the page */}
          <Card style={{ padding: 16, position: "relative", opacity: enter(4), transform: `translateY(${(1 - enter(4)) * 10}px)` }}>
            <div style={{ display: "flex", justifyContent: "space-between", marginBottom: 12 }}>
              <span style={{ fontSize: 12, fontWeight: 600, color: theme.ink }}>Page 3 · Q4 region</span>
              <span style={{ fontSize: 11, color: theme.inkFaint }}>margin crop</span>
            </div>
            <div style={{ position: "relative", width: 430, margin: "0 auto" }}>
              <PaperSheet width={430} height={520} title="Answer 4 — Work done">
                <div
                  style={{
                    position: "absolute",
                    left: 28,
                    right: 28,
                    top: 80,
                    border: `1.5px solid ${interpolate(frame, [50, 74], [0, 1], { extrapolateLeft: "clamp", extrapolateRight: "clamp" }) > 0.5 ? theme.warning : "#D8D5D0"}`,
                    background: "rgba(221,91,0,0.07)",
                    borderRadius: 4,
                    padding: 10,
                    fontSize: 11,
                    color: theme.inkSecondary,
                    fontFamily: "monospace",
                    opacity: interpolate(frame, [46, 66], [0, 1], { extrapolateLeft: "clamp", extrapolateRight: "clamp" }),
                  }}
                >
                  W = nRT ln(V2/V1)
                  <br />
                  = 2 × 8.314 × 300 × ln 2
                  <br />
                  <span style={{ color: theme.success, fontWeight: 700 }}>Final value: 3.46 kJ  ← written in top margin</span>
                </div>
              </PaperSheet>
            </div>

            <div
              style={{
                marginTop: 12,
                border: `1px solid #F5D9B8`,
                background: "#FFF9F2",
                borderRadius: 6,
                padding: "10px 12px",
                fontSize: 11.5,
                color: theme.inkSecondary,
                opacity: enter(60),
              }}
            >
              <span style={{ fontWeight: 600, color: theme.warning, marginRight: 6 }}>Student note</span>
              “Final value in kJ was written in the top margin of page 3.”
            </div>
          </Card>

          {/* Right — decision */}
          <Card style={{ padding: 18, opacity: enter(10), transform: `translateY(${(1 - enter(10)) * 10}px)` }}>
            <div style={{ fontSize: 12.5, fontWeight: 600, color: theme.ink, marginBottom: 10 }}>Q4 decision</div>

            <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 10, marginBottom: 14 }}>
              <div
                style={{
                  border: `1px solid ${revised ? theme.primary : theme.hairline}`,
                  background: revised ? "#F7FBFF" : "#fff",
                  borderRadius: 6,
                  padding: 12,
                }}
              >
                <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                  <span style={{ fontSize: 12, fontWeight: 600, color: theme.ink }}>Revise</span>
                  <span style={{ fontSize: 13, fontWeight: 700, color: revised ? theme.success : theme.inkMuted, fontVariantNumeric: "tabular-nums" }}>
                    {revised ? "7.5" : "6.5"} / 10
                  </span>
                </div>
                <div style={{ fontSize: 10.5, color: theme.inkMuted, marginTop: 4 }}>+1.0 · audit logged</div>
              </div>
              <div style={{ border: `1px solid ${theme.hairline}`, borderRadius: 6, padding: 12, opacity: 0.55 }}>
                <div style={{ fontSize: 12, fontWeight: 600, color: theme.ink }}>Uphold</div>
                <div style={{ fontSize: 10.5, color: theme.inkMuted, marginTop: 4 }}>no change</div>
              </div>
            </div>

            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "flex-end", borderTop: `1px solid ${theme.hairline}`, paddingTop: 12 }}>
              <div>
                <div style={{ fontSize: 10.5, color: theme.inkFaint, marginBottom: 3 }}>NEW TOTAL</div>
                <div style={{ fontSize: 30, fontWeight: 700, letterSpacing: "-0.03em", color: theme.ink, fontVariantNumeric: "tabular-nums" }}>
                  {total.toFixed(1)}
                  <span style={{ fontSize: 13, color: theme.inkFaint, fontWeight: 500 }}> / 50</span>
                </div>
              </div>
              <div style={{ opacity: revised ? 1 : 0.25, transition: "none" }}>
                <Chip tone="green">✓ Student notified</Chip>
              </div>
            </div>

            <div style={{ marginTop: 14, border: `1px solid ${theme.hairline}`, borderRadius: 6, overflow: "hidden" }}>
              <div style={{ padding: "8px 11px", fontSize: 10.5, color: theme.inkFaint, background: "#FAFAF9", borderBottom: `1px solid ${theme.hairlineSubtle}` }}>
                Marks ledger · Batch Alpha
              </div>
              {[
                { rank: "#1", name: "Aarav Sharma", score: "47.0" },
                { rank: "#2", name: "Ananya B.", score: "46.0", hot: true },
                { rank: "#3", name: "Diya Patel", score: "45.0" },
              ].map((r) => (
                <div
                  key={r.name}
                  style={{
                    display: "flex",
                    justifyContent: "space-between",
                    padding: "8px 11px",
                    fontSize: 11.5,
                    background: r.hot && revised ? "#F0F9F2" : "transparent",
                    transform: r.hot ? `translateX(${(1 - swap) * -10}px)` : undefined,
                  }}
                >
                  <span style={{ color: r.hot && revised ? theme.success : theme.inkFaint, fontWeight: 700, width: 24 }}>
                    {r.hot ? (revised ? "#2" : "#3") : r.rank}
                  </span>
                  <span style={{ flex: 1, color: theme.ink, paddingLeft: 8 }}>{r.name}</span>
                  <span style={{ fontVariantNumeric: "tabular-nums", color: theme.inkSecondary }}>{r.score}</span>
                </div>
              ))}
            </div>
          </Card>
        </div>
      </div>

      <RoleBadge role="FACULTY" />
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
              opacity: interpolate(frame, [12, 28], [0, 1], { extrapolateRight: "clamp" }),
            }}
          >
            Appeals arrive with the page, the mark and the proof
          </div>
        </div>
      </AbsoluteFill>
    </Shell>
  );
};
