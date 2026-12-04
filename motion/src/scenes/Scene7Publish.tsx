import React from "react";
import { AbsoluteFill, interpolate, spring, useCurrentFrame, useVideoConfig } from "remotion";
import { theme, radius } from "../theme";
import { FONT } from "../fonts";
import { Card, RoleBadge, Shell } from "../components/Chrome";
import { Chip, Phone } from "../components/UI";
import { BrandLockup } from "../components/Brand";

export const Scene7Publish: React.FC = () => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const published = frame >= 62;

  const phoneIn = spring({ frame: frame - 52, fps, config: { damping: 18, stiffness: 90 } });
  const press = frame > 52 && frame < 60 ? 0.94 : 1;
  const count = interpolate(frame, [66, 92], [0, 48], { extrapolateLeft: "clamp", extrapolateRight: "clamp" });

  return (
    <Shell active="Exams" headerRight={<div style={{ fontSize: 12, color: theme.inkMuted }}>Physics Mock 02 · Batch Alpha</div>}>
      <div style={{ padding: "26px 34px", fontFamily: FONT, width: "58%" }}>
        <div style={{ fontSize: 12, color: theme.inkMuted, marginBottom: 6 }}>Physics Mock 02 · Batch Alpha</div>
        <div style={{ fontSize: 24, fontWeight: 700, letterSpacing: "-0.02em", color: theme.ink, marginBottom: 20 }}>
          Publish results
        </div>

        <Card style={{ padding: 20, marginBottom: 14 }}>
          {[
            { label: "Scripts graded", value: "48 / 48" },
            { label: "Appeals resolved", value: "1 / 1" },
            { label: "Scheme locked", value: "50 / 50 marks" },
          ].map((r, i) => {
            const p = spring({ frame: frame - 10 - i * 5, fps, config: { damping: 200 } });
            return (
              <div
                key={r.label}
                style={{
                  display: "flex",
                  justifyContent: "space-between",
                  alignItems: "center",
                  padding: "9px 0",
                  borderBottom: i < 2 ? `1px solid ${theme.hairlineSubtle}` : "none",
                  opacity: p,
                }}
              >
                <span style={{ display: "flex", alignItems: "center", gap: 8, fontSize: 12.5, color: theme.inkSecondary }}>
                  <span style={{ width: 15, height: 15, borderRadius: 999, background: "#E9F7EC", color: theme.success, fontSize: 9, display: "flex", alignItems: "center", justifyContent: "center", fontWeight: 800 }}>
                    ✓
                  </span>
                  {r.label}
                </span>
                <span style={{ fontSize: 12, color: theme.ink, fontVariantNumeric: "tabular-nums" }}>{r.value}</span>
              </div>
            );
          })}
        </Card>

        <Card style={{ padding: 18 }}>
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 14 }}>
            <div>
              <div style={{ fontSize: 12.5, fontWeight: 600, color: theme.ink }}>Release to students</div>
              <div style={{ fontSize: 11, color: theme.inkMuted, marginTop: 3 }}>48 students · 3 batches</div>
            </div>
            <Chip tone={published ? "green" : "neutral"}>{published ? "Published ✓" : "Ready"}</Chip>
          </div>

          <div
            style={{
              height: 40,
              borderRadius: radius.input,
              background: published ? "#E9F7EC" : theme.primary,
              color: published ? "#0F7B3E" : "#fff",
              border: published ? `1px solid #CDEBD5` : "none",
              display: "flex",
              alignItems: "center",
              justifyContent: "center",
              fontSize: 13,
              fontWeight: 600,
              transform: `scale(${press})`,
            }}
          >
            {published ? "Results published to 48 students" : "Publish to students"}
          </div>

          <div style={{ display: "flex", justifyContent: "space-between", marginTop: 12, fontSize: 11, color: theme.inkMuted, opacity: published ? 1 : 0.4 }}>
            <span>CSV export ready</span>
            <span>Parent copy sent</span>
          </div>
        </Card>
      </div>

      {/* Student phone */}
      <div
        style={{
          position: "absolute",
          right: 96,
          bottom: 20,
          transform: `translateY(${(1 - phoneIn) * 60}px)`,
          opacity: phoneIn,
        }}
      >
        <Phone width={292}>
          <div style={{ padding: 16, fontFamily: FONT }}>
            <div style={{ marginBottom: 12 }}>
              <BrandLockup markSize={18} textSize={11.5} gap={7} />
            </div>
            <div style={{ fontSize: 10, color: theme.inkFaint, marginBottom: 3 }}>PHYSICS MOCK 02</div>
            <div style={{ display: "flex", alignItems: "baseline", gap: 8, marginBottom: 2 }}>
              <span style={{ fontSize: 40, fontWeight: 700, letterSpacing: "-0.04em", color: theme.ink, fontVariantNumeric: "tabular-nums" }}>
                46.0
              </span>
              <span style={{ fontSize: 13, color: theme.inkFaint }}>/ 50</span>
            </div>
            <div style={{ display: "flex", gap: 6, marginBottom: 16 }}>
              <Chip tone="green">92%</Chip>
              <Chip tone="blue">Rank #2</Chip>
            </div>

            <div style={{ fontSize: 10, color: theme.inkFaint, marginBottom: 8 }}>QUESTION BREAKDOWN</div>
            {[
              { q: "Q1", v: 1.0, up: true },
              { q: "Q2", v: 0.95, up: true },
              { q: "Q3", v: 1.0, up: true },
              { q: "Q4", v: 0.75, up: true },
              { q: "Q5", v: 1.0, up: true },
              { q: "Q6", v: 0.8, up: true },
            ].map((r) => (
              <div key={r.q} style={{ display: "flex", alignItems: "center", gap: 8, marginBottom: 7 }}>
                <span style={{ fontSize: 9.5, color: theme.inkFaint, width: 18 }}>{r.q}</span>
                <div style={{ flex: 1, height: 5, borderRadius: 999, background: "#EFEEEB", overflow: "hidden" }}>
                  <div style={{ width: `${r.v * 100}%`, height: "100%", background: r.v >= 0.9 ? theme.success : theme.primary, borderRadius: 999 }} />
                </div>
                <span style={{ fontSize: 9.5, color: theme.inkMuted, width: 26, textAlign: "right", fontVariantNumeric: "tabular-nums" }}>
                  {Math.round(r.v * 100)}%
                </span>
              </div>
            ))}

            <div style={{ marginTop: 14, border: `1px solid ${theme.hairline}`, borderRadius: 6, padding: 10, fontSize: 10.5, color: theme.inkMuted, lineHeight: 1.5 }}>
              <span style={{ color: theme.ink, fontWeight: 600 }}>Feedback · </span>
              Q4 recovered after revaluation. Watch unit conversion on Q6.
            </div>
            <div style={{ marginTop: 10, fontSize: 10.5, color: theme.primary, textAlign: "center" }}>Download PDF</div>
          </div>
        </Phone>
      </div>

      <RoleBadge role={published ? "STUDENT" : "ADMIN"} />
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
            Published to every student the moment you approve
          </div>
        </div>
      </AbsoluteFill>
    </Shell>
  );
};
