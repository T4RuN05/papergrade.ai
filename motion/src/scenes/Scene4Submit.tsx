import React from "react";
import { AbsoluteFill, interpolate, spring, useCurrentFrame, useVideoConfig } from "remotion";
import { theme, radius } from "../theme";
import { FONT } from "../fonts";
import { Card, RoleBadge, Shell } from "../components/Chrome";
import { Chip, Phone } from "../components/UI";
import { BrandLockup, LogoMark } from "../components/Brand";

const ROWS = [
  { roll: "BVI-C2-001", name: "Aarav Sharma", state: "Synced" },
  { roll: "BVI-C2-002", name: "Diya Patel", state: "Synced" },
  { roll: "BVI-C2-003", name: "Karan Verma", state: "Synced" },
  { roll: "BVI-C2-004", name: "Ananya B.", state: "Uploading" },
  { roll: "BVI-C2-005", name: "Rohan Mehta", state: "Synced" },
];

const PhoneScreen: React.FC<{ children: React.ReactNode; opacity: number }> = ({ children, opacity }) => (
  <div style={{ position: "absolute", inset: 0, opacity, padding: 16, boxSizing: "border-box" }}>{children}</div>
);

export const Scene4Submit: React.FC = () => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();

  const synced = frame > 165;
  const count = Math.round(interpolate(frame, [40, 170], [45, 48], { extrapolateLeft: "clamp", extrapolateRight: "clamp" }));

  const signIn = interpolate(frame, [0, 18, 46, 58], [1, 1, 0, 0], { extrapolateLeft: "clamp", extrapolateRight: "clamp" });
  const home = interpolate(frame, [52, 64, 82, 94], [0, 1, 1, 0], { extrapolateLeft: "clamp", extrapolateRight: "clamp" });
  const capture = interpolate(frame, [86, 100], [0, 1], { extrapolateLeft: "clamp", extrapolateRight: "clamp" });

  const pages = capture > 0 ? Math.min(3, Math.floor((frame - 84) / 16) + 1) : 0;
  const uploadP = interpolate(frame, [132, 168], [0, 1], { extrapolateLeft: "clamp", extrapolateRight: "clamp" });

  const rowP = (i: number) => spring({ frame: frame - 18 - i * 6, fps, config: { damping: 200 } });

  return (
    <Shell active="Exams" headerRight={<div style={{ fontSize: 12, color: theme.inkMuted }}>Physics Mock 02</div>}>
      <div style={{ padding: "26px 34px", fontFamily: FONT, width: "62%" }}>
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "flex-end", marginBottom: 18 }}>
          <div>
            <div style={{ fontSize: 12, color: theme.inkMuted, marginBottom: 6 }}>Batch Alpha · Physics Mock 02</div>
            <div style={{ fontSize: 24, fontWeight: 700, letterSpacing: "-0.02em", color: theme.ink }}>
              Submissions
            </div>
          </div>
          <Chip tone={synced ? "green" : "blue"}>{synced ? "Window complete" : "Live window · 14:58"}</Chip>
        </div>

        <Card style={{ padding: "18px 20px", marginBottom: 16 }}>
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "baseline", marginBottom: 12 }}>
            <div style={{ fontSize: 13, fontWeight: 600, color: theme.ink }}>Received</div>
            <div style={{ fontSize: 22, fontWeight: 700, color: theme.ink, fontVariantNumeric: "tabular-nums", letterSpacing: "-0.02em" }}>
              {count}
              <span style={{ fontSize: 13, color: theme.inkFaint, fontWeight: 500 }}> / 48</span>
            </div>
          </div>
          <div style={{ height: 7, borderRadius: 999, background: "#EFEEEB", overflow: "hidden" }}>
            <div
              style={{
                width: `${(count / 48) * 100}%`,
                height: "100%",
                background: synced ? theme.success : theme.primary,
                borderRadius: 999,
              }}
            />
          </div>
        </Card>

        <Card style={{ padding: 0, overflow: "hidden" }}>
          {ROWS.map((r, i) => {
            const p = rowP(i);
            const isActive = r.roll === "BVI-C2-004";
            const done = isActive ? synced : true;
            return (
              <div
                key={r.roll}
                style={{
                  display: "flex",
                  alignItems: "center",
                  justifyContent: "space-between",
                  padding: "12px 18px",
                  borderBottom: i < ROWS.length - 1 ? `1px solid ${theme.hairlineSubtle}` : "none",
                  background: isActive && !synced ? "#F7FBFF" : "transparent",
                  opacity: p,
                  transform: `translateY(${(1 - p) * 8}px)`,
                }}
              >
                <div style={{ display: "flex", alignItems: "center", gap: 12 }}>
                  <span style={{ fontSize: 10.5, color: theme.inkFaint, fontVariantNumeric: "tabular-nums" }}>{r.roll}</span>
                  <span style={{ fontSize: 12.5, color: theme.ink }}>{r.name}</span>
                </div>
                <span
                  style={{
                    fontSize: 11,
                    fontWeight: 600,
                    color: done ? theme.success : theme.primary,
                    display: "flex",
                    alignItems: "center",
                    gap: 6,
                  }}
                >
                  <span style={{ width: 5, height: 5, borderRadius: 999, background: done ? theme.success : theme.primary }} />
                  {done ? "Synced" : "Uploading 3 pages"}
                </span>
              </div>
            );
          })}
        </Card>
      </div>

      {/* Phone */}
      <div style={{ position: "absolute", right: 92, bottom: 26 }}>
        <Phone width={286}>
          {/* sign in */}
          <PhoneScreen opacity={signIn}>
            <div style={{ display: "flex", flexDirection: "column", height: "100%", justifyContent: "center" }}>
              <LogoMark size={48} style={{ marginBottom: 18 }} />
              <div style={{ fontSize: 19, fontWeight: 700, color: theme.ink, letterSpacing: "-0.02em", marginBottom: 6 }}>
                Welcome back
              </div>
              <div style={{ fontSize: 11.5, color: theme.inkMuted, marginBottom: 22 }}>
                Sign in to see your papers
              </div>
              <div
                style={{
                  height: 40,
                  borderRadius: 6,
                  border: `1px solid ${theme.hairline}`,
                  background: "#fff",
                  display: "flex",
                  alignItems: "center",
                  justifyContent: "center",
                  gap: 8,
                  fontSize: 12,
                  fontWeight: 600,
                  color: theme.inkSecondary,
                  boxShadow: theme.shadowCard,
                }}
              >
                <span style={{ fontSize: 13, color: theme.primary, fontWeight: 800 }}>G</span>
                Continue with Google
              </div>
              <div style={{ textAlign: "center", fontSize: 10.5, color: theme.inkFaint, marginTop: 12 }}>
                or sign in with roll number
              </div>
            </div>
          </PhoneScreen>

          {/* home */}
          <PhoneScreen opacity={home}>
            <div style={{ marginBottom: 14 }}>
              <BrandLockup markSize={18} textSize={11.5} gap={7} />
            </div>
            <div style={{ fontSize: 10, color: theme.inkFaint, marginBottom: 4 }}>CATCH 25 · Borivali</div>
            <div style={{ fontSize: 18, fontWeight: 700, color: theme.ink, marginBottom: 16 }}>Hi, Ananya</div>
            <div style={{ fontSize: 10.5, color: theme.inkFaint, marginBottom: 8 }}>DUE NOW</div>
            <div
              style={{
                border: `1px solid #CFE3F8`,
                background: "#F7FBFF",
                borderRadius: 8,
                padding: 12,
                marginBottom: 10,
              }}
            >
              <div style={{ fontSize: 12.5, fontWeight: 600, color: theme.ink }}>Physics Mock 02</div>
              <div style={{ fontSize: 10.5, color: theme.inkMuted, marginTop: 3 }}>3 pages · closes in 14:58</div>
              <div
                style={{
                  marginTop: 10,
                  height: 32,
                  borderRadius: 5,
                  background: theme.primary,
                  color: "#fff",
                  fontSize: 11.5,
                  fontWeight: 600,
                  display: "flex",
                  alignItems: "center",
                  justifyContent: "center",
                }}
              >
                Submit answer sheet
              </div>
            </div>
            <div style={{ fontSize: 10.5, color: theme.inkFaint, marginBottom: 8 }}>PUBLISHED</div>
            <div style={{ border: `1px solid ${theme.hairline}`, borderRadius: 8, padding: 12 }}>
              <div style={{ fontSize: 12, color: theme.ink }}>Chemistry Unit 2</div>
              <div style={{ fontSize: 10.5, color: theme.inkMuted, marginTop: 3 }}>41.5 / 50 · Rank #4</div>
            </div>
          </PhoneScreen>

          {/* capture */}
          <PhoneScreen opacity={capture}>
            <div style={{ fontSize: 12.5, fontWeight: 600, color: theme.ink, marginBottom: 2 }}>Physics Mock 02</div>
            <div style={{ fontSize: 10, color: theme.inkMuted, marginBottom: 14 }}>
              {synced ? "Submitted" : "Capturing pages"}
            </div>
            <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 8 }}>
              {[1, 2, 3].map((n) => (
                <div
                  key={n}
                  style={{
                    height: 104,
                    borderRadius: 6,
                    border: `1px solid ${n <= pages ? "#CFE3F8" : theme.hairline}`,
                    background: n <= pages ? "#F7FBFF" : "#FAFAF9",
                    position: "relative",
                    overflow: "hidden",
                    opacity: n <= pages ? 1 : 0.45,
                  }}
                >
                  {n <= pages && (
                    <div style={{ padding: 8 }}>
                      <div style={{ height: 4, width: "50%", background: "#DCE9F7", borderRadius: 2, marginBottom: 6 }} />
                      {[88, 74, 92].map((w, i) => (
                        <div key={i} style={{ height: 3, width: `${w}%`, background: "#EFEDEA", borderRadius: 2, marginBottom: 5 }} />
                      ))}
                    </div>
                  )}
                  <div style={{ position: "absolute", left: 6, top: 6, fontSize: 9, color: theme.inkFaint }}>Pg {n}</div>
                </div>
              ))}
            </div>

            <div style={{ marginTop: 16 }}>
              <div style={{ height: 6, borderRadius: 999, background: "#EFEEEB", overflow: "hidden" }}>
                <div
                  style={{
                    width: `${syncP(uploadP)}%`,
                    height: "100%",
                    background: synced ? theme.success : theme.primary,
                  }}
                />
              </div>
              <div style={{ fontSize: 10, color: theme.inkMuted, marginTop: 8 }}>
                {synced ? "3 pages uploaded · synced ✓" : uploadP > 0 ? "Uploading PDF…" : "3 pages ready"}
              </div>
            </div>
          </PhoneScreen>
        </Phone>
      </div>

      <RoleBadge role="STUDENT" />
      <AbsoluteFill style={{ pointerEvents: "none" }}>
        <div style={{ position: "absolute", left: 0, right: 0, bottom: 30, display: "flex", justifyContent: "center" }}>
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
            Students submit from their phone · the queue updates live
          </div>
        </div>
      </AbsoluteFill>
    </Shell>
  );
};

function syncP(v: number) {
  return v * 100;
}
