import React from "react";
import { AbsoluteFill, interpolate, spring, useCurrentFrame, useVideoConfig } from "remotion";
import { theme, radius } from "../theme";
import { Chip } from "../components/UI";
import { FONT } from "../fonts";
import { Card, PrimaryButton, RoleBadge, Shell } from "../components/Chrome";

const FIELDS = [
  { label: "Exam name", value: "Physics Mock 02" },
  { label: "Batch", value: "Batch Alpha" },
  { label: "Max marks", value: "50" },
  { label: "Duration", value: "90 min" },
];

const QUESTIONS = [
  { q: "Q1", topic: "Units & dimensions", marks: "10", criteria: 2 },
  { q: "Q2", topic: "Kinetic theory", marks: "10", criteria: 3 },
  { q: "Q3", topic: "Carnot engine", marks: "5", criteria: 3 },
  { q: "Q4", topic: "Thermodynamic work", marks: "10", criteria: 4 },
];

export const Scene3Build: React.FC = () => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();

  const enter = (delay: number) =>
    spring({ frame: frame - delay, fps, config: { damping: 200, mass: 0.6 } });

  const lock = spring({ frame: frame - 152, fps, config: { damping: 14, stiffness: 160 } });
  const q3Open = interpolate(frame, [96, 118], [0, 1], { extrapolateLeft: "clamp", extrapolateRight: "clamp" });

  return (
    <Shell
      active="Exams"
      headerRight={<div style={{ fontSize: 12, color: theme.inkMuted }}>Draft · not published</div>}
    >
      <div style={{ padding: "26px 34px", fontFamily: FONT }}>
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "flex-end", marginBottom: 20 }}>
          <div>
            <div style={{ fontSize: 12, color: theme.inkMuted, marginBottom: 6 }}>
              Exams <span style={{ color: theme.inkFaint }}>/</span> New exam
            </div>
            <div style={{ fontSize: 24, fontWeight: 700, letterSpacing: "-0.02em", color: theme.ink }}>
              New exam
            </div>
          </div>
          <PrimaryButton>Create exam</PrimaryButton>
        </div>

        <div style={{ display: "grid", gridTemplateColumns: "0.85fr 1.15fr", gap: 18 }}>
          {/* Left — exam setup */}
          <Card style={{ padding: 20, opacity: enter(4), transform: `translateY(${(1 - enter(4)) * 10}px)` }}>
            <div style={{ fontSize: 13, fontWeight: 600, color: theme.ink, marginBottom: 16 }}>Exam details</div>

            {FIELDS.map((f, i) => {
              const p = enter(10 + i * 4);
              return (
                <div key={f.label} style={{ marginBottom: 12, opacity: p }}>
                  <div style={{ fontSize: 11, color: theme.inkFaint, marginBottom: 5 }}>{f.label}</div>
                  <div
                    style={{
                      height: 36,
                      border: `1px solid ${theme.hairline}`,
                      borderRadius: radius.input,
                      background: "#FFFFFF",
                      display: "flex",
                      alignItems: "center",
                      padding: "0 11px",
                      fontSize: 12.5,
                      color: theme.inkSecondary,
                    }}
                  >
                    {f.value}
                  </div>
                </div>
              );
            })}

            <div style={{ fontSize: 11, color: theme.inkFaint, margin: "18px 0 6px" }}>Question paper</div>
            <div
              style={{
                border: "1.5px dashed #D8D5D0",
                borderRadius: radius.input,
                padding: "14px 12px",
                display: "flex",
                alignItems: "center",
                gap: 10,
                opacity: enter(34),
              }}
            >
              <div
                style={{
                  width: 30,
                  height: 38,
                  borderRadius: 3,
                  background: "#FDF0EE",
                  border: `1px solid #F3D3CD`,
                  display: "flex",
                  alignItems: "center",
                  justifyContent: "center",
                  fontSize: 8,
                  fontWeight: 800,
                  color: theme.danger,
                }}
              >
                PDF
              </div>
              <div>
                <div style={{ fontSize: 12, color: theme.ink, fontWeight: 500 }}>physics_paper.pdf</div>
                <div style={{ fontSize: 10.5, color: theme.inkMuted }}>3 pages · 1.2 MB</div>
              </div>
            </div>
          </Card>

          {/* Right — marks scheme */}
          <Card style={{ padding: 20, opacity: enter(12), transform: `translateY(${(1 - enter(12)) * 10}px)` }}>
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 4 }}>
              <div style={{ fontSize: 13, fontWeight: 600, color: theme.ink }}>Marks scheme</div>
              <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
                <Chip tone="blue">AI-ready</Chip>
                <div
                  style={{
                    opacity: lock,
                    transform: `scale(${0.8 + lock * 0.2})`,
                  }}
                >
                  <Chip tone="green">✓ Rubric locked</Chip>
                </div>
              </div>
            </div>
            <div style={{ fontSize: 11.5, color: theme.inkMuted, marginBottom: 16 }}>
              One scheme · every script is graded against it
            </div>

            {QUESTIONS.map((q, i) => {
              const p = enter(48 + i * 8);
              const isQ3 = q.q === "Q3";
              return (
                <div
                  key={q.q}
                  style={{
                    opacity: p,
                    transform: `translateY(${(1 - p) * 12}px)`,
                    border: `1px solid ${isQ3 ? "#CFE3F8" : theme.hairline}`,
                    background: isQ3 ? "#F7FBFF" : "#FFFFFF",
                    borderRadius: radius.card,
                    padding: "10px 12px",
                    marginBottom: 8,
                  }}
                >
                  <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between" }}>
                    <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
                      <span
                        style={{
                          fontSize: 10.5,
                          fontWeight: 700,
                          color: theme.inkSecondary,
                          background: "#F1F0ED",
                          borderRadius: 3,
                          padding: "3px 6px",
                        }}
                      >
                        {q.q}
                      </span>
                      <span style={{ fontSize: 12.5, color: theme.ink }}>{q.topic}</span>
                    </div>
                    <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
                      <span style={{ fontSize: 10.5, color: theme.inkFaint }}>{q.criteria} criteria</span>
                      <span style={{ fontSize: 12, fontWeight: 600, color: theme.inkSecondary, fontVariantNumeric: "tabular-nums" }}>
                        {q.marks} m
                      </span>
                    </div>
                  </div>

                  {isQ3 && (
                    <div
                      style={{
                        height: q3Open * 92,
                        overflow: "hidden",
                        marginTop: q3Open > 0.02 ? 10 : 0,
                        borderTop: q3Open > 0.5 ? `1px solid #E1EEFB` : "none",
                        paddingTop: q3Open > 0.5 ? 8 : 0,
                      }}
                    >
                      {[
                        { label: "Carnot formula stated", m: "2.0" },
                        { label: "Kelvin substitution", m: "1.5" },
                        { label: "Scalar value + %", m: "1.5" },
                      ].map((c) => (
                        <div
                          key={c.label}
                          style={{
                            display: "flex",
                            justifyContent: "space-between",
                            fontSize: 11.5,
                            color: theme.inkMuted,
                            padding: "4px 0 4px 8px",
                          }}
                        >
                          <span>· {c.label}</span>
                          <span style={{ color: theme.primary, fontWeight: 600 }}>+{c.m}</span>
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              );
            })}

            <div
              style={{
                marginTop: 10,
                display: "flex",
                justifyContent: "space-between",
                alignItems: "center",
                fontSize: 11.5,
                color: theme.inkMuted,
                opacity: lock,
              }}
            >
              <span>48 scripts will be bound to this scheme</span>
              <span style={{ color: theme.success, fontWeight: 600 }}>50 / 50 marks accounted</span>
            </div>
          </Card>
        </div>
      </div>

      <RoleBadge role="ADMIN" />
      <AbsoluteFill style={{ pointerEvents: "none" }}>
        <div style={{ position: "absolute", left: 0, right: 0, bottom: 32, display: "flex", justifyContent: "center" }}>
          <div
            style={{
              padding: "9px 16px",
              borderRadius: radius.pill,
              background: "rgba(255,255,255,0.94)",
              border: `1px solid ${theme.hairline}`,
              fontSize: 13,
              color: theme.inkSecondary,
              boxShadow: theme.shadowCard,
              opacity: interpolate(frame, [14, 30], [0, 1], { extrapolateRight: "clamp" }),
            }}
          >
            Write the scheme once · every script is graded against it
          </div>
        </div>
      </AbsoluteFill>
    </Shell>
  );
};
