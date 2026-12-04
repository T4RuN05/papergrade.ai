import React from "react";
import { AbsoluteFill, interpolate, spring, useCurrentFrame, useVideoConfig } from "remotion";
import { theme, radius } from "../theme";
import { Card, PrimaryButton, RoleBadge, Shell } from "../components/Chrome";

const STATS = [
  { label: "Active windows", value: 3, suffix: "", accent: theme.success },
  { label: "Batches", value: 12, suffix: "", accent: theme.inkMuted },
  { label: "Students", value: 480, suffix: "", accent: theme.inkMuted },
];

const ROWS = [
  { exam: "Physics Mock 02", batch: "Batch Alpha", scripts: "48", status: "Published", tone: theme.success },
  { exam: "Chemistry Unit 3", batch: "Batch Beta", scripts: "44", status: "Grading", tone: theme.primary },
  { exam: "Maths CET 07", batch: "Batch Alpha", scripts: "48", status: "Scheduled", tone: theme.inkMuted },
];

export const Scene2Workspace: React.FC = () => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();

  const cam = interpolate(frame, [0, 150], [1.045, 1], { extrapolateRight: "clamp" });
  const cursorX = interpolate(frame, [96, 128], [1420, 1706], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
    easing: (t) => 1 - Math.pow(1 - t, 3),
  });
  const cursorY = interpolate(frame, [96, 128], [760, 128], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
    easing: (t) => 1 - Math.pow(1 - t, 3),
  });
  const click = frame > 131 && frame < 140 ? 0.9 : 1;

  return (
    <Shell
      active="Overview"
      headerRight={
        <>
          <div style={{ fontSize: 12, color: theme.inkMuted }}>Root admin</div>
          <div
            style={{
              width: 26,
              height: 26,
              borderRadius: 999,
              background: "#EFEEEB",
              display: "flex",
              alignItems: "center",
              justifyContent: "center",
              fontSize: 11,
              fontWeight: 700,
              color: theme.inkSecondary,
            }}
          >
            SA
          </div>
        </>
      }
    >
      <div style={{ transform: `scale(${cam})`, transformOrigin: "50% 40%", height: "100%" }}>
        <div style={{ padding: "30px 34px" }}>
          <div
            style={{
              display: "flex",
              alignItems: "flex-end",
              justifyContent: "space-between",
              marginBottom: 26,
            }}
          >
            <div>
              <div style={{ fontSize: 24, fontWeight: 700, letterSpacing: "-0.02em", color: theme.ink }}>
                Overview
              </div>
              <div style={{ fontSize: 13, color: theme.inkMuted, marginTop: 4 }}>
                Borivali · CATCH 25 · Updated just now
              </div>
            </div>
            <div style={{ transform: `scale(${click})`, transformOrigin: "center" }}>
              <PrimaryButton>+ New Exam</PrimaryButton>
            </div>
          </div>

          <div style={{ display: "grid", gridTemplateColumns: "repeat(3, 1fr)", gap: 16, marginBottom: 22 }}>
            {STATS.map((s, i) => {
              const p = spring({ frame: frame - 8 - i * 4, fps, config: { damping: 200 } });
              const val = Math.round(interpolate(p, [0, 1], [0, s.value]));
              return (
                <Card key={s.label} style={{ padding: "18px 20px", opacity: p, transform: `translateY(${(1 - p) * 12}px)` }}>
                  <div style={{ fontSize: 12, color: theme.inkMuted, marginBottom: 10 }}>{s.label}</div>
                  <div style={{ display: "flex", alignItems: "baseline", gap: 8 }}>
                    <span
                      style={{
                        fontSize: 34,
                        fontWeight: 700,
                        letterSpacing: "-0.03em",
                        color: theme.ink,
                        fontVariantNumeric: "tabular-nums",
                      }}
                    >
                      {val}
                    </span>
                    <span style={{ width: 6, height: 6, borderRadius: 999, background: s.accent, marginBottom: 6 }} />
                  </div>
                </Card>
              );
            })}
          </div>

          <Card style={{ padding: 0, overflow: "hidden" }}>
            <div
              style={{
                display: "flex",
                justifyContent: "space-between",
                alignItems: "center",
                padding: "16px 20px",
                borderBottom: `1px solid ${theme.hairline}`,
              }}
            >
              <div style={{ fontSize: 14, fontWeight: 600, color: theme.ink }}>Recent exams</div>
              <div style={{ fontSize: 12, color: theme.primary }}>View all</div>
            </div>

            <div
              style={{
                display: "grid",
                gridTemplateColumns: "1.6fr 1fr 0.7fr 0.8fr",
                padding: "10px 20px",
                fontSize: 11,
                color: theme.inkFaint,
                letterSpacing: "0.06em",
                textTransform: "uppercase",
                borderBottom: `1px solid ${theme.hairlineSubtle}`,
              }}
            >
              <div>Exam</div>
              <div>Batch</div>
              <div>Scripts</div>
              <div>Status</div>
            </div>

            {ROWS.map((r, i) => {
              const p = spring({ frame: frame - 20 - i * 4, fps, config: { damping: 200 } });
              return (
                <div
                  key={r.exam}
                  style={{
                    display: "grid",
                    gridTemplateColumns: "1.6fr 1fr 0.7fr 0.8fr",
                    padding: "14px 20px",
                    borderBottom: i < ROWS.length - 1 ? `1px solid ${theme.hairlineSubtle}` : "none",
                    fontSize: 13,
                    opacity: p,
                    transform: `translateY(${(1 - p) * 8}px)`,
                    alignItems: "center",
                  }}
                >
                  <div style={{ color: theme.ink, fontWeight: 500 }}>{r.exam}</div>
                  <div style={{ color: theme.inkMuted }}>{r.batch}</div>
                  <div style={{ color: theme.inkSecondary, fontVariantNumeric: "tabular-nums" }}>{r.scripts}</div>
                  <div style={{ display: "flex", alignItems: "center", gap: 6, color: r.tone, fontWeight: 600, fontSize: 12 }}>
                    <span style={{ width: 5, height: 5, borderRadius: 999, background: r.tone }} />
                    {r.status}
                  </div>
                </div>
              );
            })}
          </Card>

          <div style={{ display: "grid", gridTemplateColumns: "1.35fr 1fr", gap: 16, marginTop: 22 }}>
            <Card style={{ padding: "16px 20px" }}>
              <div style={{ fontSize: 13, fontWeight: 600, color: theme.ink, marginBottom: 14 }}>
                Active submission windows
              </div>
              {[
                { name: "Physics Mock 02", batch: "Batch Alpha", done: 47, total: 48, note: "closes 14:58" },
                { name: "Chemistry Unit 3", batch: "Batch Beta", done: 44, total: 44, note: "closed" },
                { name: "Maths CET 07", batch: "Batch Alpha", done: 12, total: 48, note: "2 days left" },
              ].map((w, i) => (
                <div key={w.name} style={{ marginBottom: i === 2 ? 0 : 14 }}>
                  <div style={{ display: "flex", justifyContent: "space-between", marginBottom: 6 }}>
                    <div style={{ fontSize: 12.5, color: theme.ink }}>{w.name}</div>
                    <div style={{ fontSize: 11.5, color: theme.inkMuted, fontVariantNumeric: "tabular-nums" }}>
                      {w.done}/{w.total} · {w.note}
                    </div>
                  </div>
                  <div
                    style={{
                      height: 6,
                      borderRadius: 999,
                      background: "#EFEEEB",
                      overflow: "hidden",
                    }}
                  >
                    <div
                      style={{
                        width: `${(w.done / w.total) * 100}%`,
                        height: "100%",
                        background: w.done === w.total ? theme.success : theme.primary,
                        borderRadius: 999,
                      }}
                    />
                  </div>
                </div>
              ))}
            </Card>

            <Card style={{ padding: "16px 20px" }}>
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "baseline" }}>
                <div style={{ fontSize: 13, fontWeight: 600, color: theme.ink }}>Graded this week</div>
                <div style={{ fontSize: 12, color: theme.inkMuted, fontVariantNumeric: "tabular-nums" }}>312</div>
              </div>
              <div style={{ display: "flex", alignItems: "flex-end", gap: 10, height: 92, marginTop: 18 }}>
                {[38, 52, 44, 66, 58, 84, 72].map((h, i) => (
                  <div
                    key={i}
                    style={{
                      flex: 1,
                      height: `${h}%`,
                      background: i === 5 ? theme.primary : "#E9E7E3",
                      borderRadius: 3,
                    }}
                  />
                ))}
              </div>
            </Card>
          </div>
        </div>
      </div>

      {/* Notion arrow cursor */}
      <svg
        width="18"
        height="22"
        viewBox="0 0 18 22"
        style={{ position: "absolute", left: cursorX, top: cursorY, zIndex: 60, filter: "drop-shadow(0 2px 3px rgba(0,0,0,.25))" }}
      >
        <path d="M1 1 L1 17 L5.5 13 L8.6 20 L11.6 18.6 L8.5 11.8 L14.4 11.8 Z" fill="#111" stroke="#fff" strokeWidth="1.4" strokeLinejoin="round" />
      </svg>

      <RoleBadge role="ADMIN" />
      <AbsoluteFill style={{ pointerEvents: "none" }}>
        <div style={{ position: "absolute", left: 0, right: 0, bottom: 34, display: "flex", justifyContent: "center" }}>
          <div
            style={{
              padding: "9px 16px",
              borderRadius: radius.pill,
              background: "rgba(255,255,255,0.92)",
              border: `1px solid ${theme.hairline}`,
              fontSize: 13,
              color: theme.inkSecondary,
              boxShadow: theme.shadowCard,
              opacity: interpolate(frame, [10, 24], [0, 1], { extrapolateRight: "clamp" }),
            }}
          >
            Every batch, exam and script · in one place
          </div>
        </div>
      </AbsoluteFill>
    </Shell>
  );
};
