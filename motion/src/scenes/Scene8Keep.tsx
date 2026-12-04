import React from "react";
import { AbsoluteFill, interpolate, spring, useCurrentFrame, useVideoConfig } from "remotion";
import { theme, radius } from "../theme";
import { FONT } from "../fonts";
import { RoleBadge } from "../components/Chrome";
import { LogoMark, Wordmark } from "../components/Brand";

const DriveLogo: React.FC<{ size: number; mono?: string }> = ({ size, mono }) => (
  <svg width={size} height={(size * 78) / 87.3} viewBox="0 0 87.3 78" xmlns="http://www.w3.org/2000/svg">
    <path d="m6.6 66.85 3.85 6.65c.8 1.4 1.95 2.5 3.3 3.3l13.75-23.8H0c0 1.55.4 3.1 1.2 4.5z" fill={mono ?? "#F09300"} />
    <path d="M43.65 25 29.9 1.2c-1.35.8-2.5 1.9-3.3 3.3l-25.4 44C.4 49.9 0 51.45 0 53h27.5z" fill={mono ?? "#0066DA"} />
    <path d="M73.55 76.8c1.35-.8 2.5-1.9 3.3-3.3l1.6-2.75 7.65-13.25c.8-1.4 1.2-2.95 1.2-4.5H59.8l5.85 10.15z" fill={mono ?? "#00832D"} />
    <path d="M43.65 25 57.4 1.2C56.05.4 54.5 0 52.9 0H34.4c-1.6 0-3.15.45-4.5 1.2z" fill={mono ?? "#2684FC"} />
    <path d="M59.8 53H27.5L13.75 76.8c1.35.8 2.9 1.2 4.5 1.2h50.8c1.6 0 3.15-.4 4.5-1.2z" fill={mono ?? "#FFBA00"} />
    <path d="m73.55 26.5-12.7-22c-.8-1.4-1.95-2.5-3.3-3.3L43.8 25l16 27.7h27.5c0-1.55-.4-3.1-1.2-4.5z" fill={mono ?? "#00AC47"} />
  </svg>
);

export const Scene8Keep: React.FC = () => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();

  const folderIn = spring({ frame, fps, config: { damping: 18, stiffness: 90 } });
  const drop = spring({ frame: frame - 34, fps, config: { damping: 20, stiffness: 110 } });
  const closed = frame >= 66;
  const compare = interpolate(frame, [74, 92], [0, 1], { extrapolateLeft: "clamp", extrapolateRight: "clamp" });
  const folderOut = interpolate(frame, [94, 108], [0, 1], { extrapolateLeft: "clamp", extrapolateRight: "clamp" });
  const outro = interpolate(frame, [108, 126], [0, 1], { extrapolateLeft: "clamp", extrapolateRight: "clamp" });
  const markTrace = interpolate(frame, [106, 130], [0, 1], { extrapolateLeft: "clamp", extrapolateRight: "clamp" });
  const markFill = interpolate(frame, [124, 140], [0, 1], { extrapolateLeft: "clamp", extrapolateRight: "clamp" });

  return (
    <AbsoluteFill style={{ background: theme.canvas, fontFamily: FONT, overflow: "hidden" }}>
      <div
        style={{
          position: "absolute",
          inset: 0,
          backgroundImage: `linear-gradient(${theme.grid} 1px, transparent 1px), linear-gradient(90deg, ${theme.grid} 1px, transparent 1px)`,
          backgroundSize: "32px 32px",
          maskImage: "radial-gradient(ellipse 60% 55% at 50% 46%, #000 20%, transparent 80%)",
          WebkitMaskImage: "radial-gradient(ellipse 60% 55% at 50% 46%, #000 20%, transparent 80%)",
        }}
      />

      {/* Folder + drop */}
      <div
        style={{
          position: "absolute",
          left: 0,
          right: 0,
          top: 250,
          display: "flex",
          justifyContent: "center",
          opacity: 1 - folderOut,
          transform: `translateY(${interpolate(folderOut, [0, 1], [0, -16])}px)`,
        }}
      >
        <div style={{ position: "relative", width: 380, height: 300 }}>
          {/* Folder tab + body */}
          <div
            style={{
              position: "absolute",
              left: 0,
              top: 40,
              width: 380,
              height: 250,
              background: "#FFFFFF",
              border: `1px solid ${theme.hairline}`,
              borderRadius: 14,
              boxShadow: theme.shadowModal,
              transform: `scale(${interpolate(folderIn, [0, 1], [0.94, 1])})`,
            }}
          />
          <div
            style={{
              position: "absolute",
              left: 0,
              top: 18,
              width: 150,
              height: 40,
              background: "#FFFFFF",
              border: `1px solid ${theme.hairline}`,
              borderBottom: "none",
              borderRadius: "12px 12px 0 0",
            }}
          />

          {/* Drive lockup inside folder */}
          <div style={{ position: "absolute", inset: 0, display: "flex", alignItems: "center", justifyContent: "center", gap: 14, paddingTop: 20 }}>
            <div style={{ width: 62, height: 62, borderRadius: 14, background: "#F6F5F4", border: `1px solid ${theme.hairline}`, display: "flex", alignItems: "center", justifyContent: "center" }}>
              <DriveLogo size={34} />
            </div>
            <div>
              <div style={{ fontSize: 17, fontWeight: 700, color: theme.ink, letterSpacing: "-0.02em" }}>Google Drive</div>
              <div style={{ fontSize: 12, color: theme.inkMuted, marginTop: 2 }}>Ananya · PaperGrade AI</div>
            </div>
          </div>

          {/* Dropping PDF */}
          <div
            style={{
              position: "absolute",
              left: 150,
              top: 40 - drop * 120,
              opacity: interpolate(drop, [0, 0.15], [0, 1], { extrapolateRight: "clamp" }) * (closed ? 0 : 1),
              transform: `rotate(${(1 - drop) * -8}deg)`,
            }}
          >
            <div
              style={{
                width: 84,
                height: 108,
                background: "#fff",
                border: `1px solid ${theme.hairline}`,
                borderRadius: 6,
                boxShadow: theme.shadowCard,
                padding: 10,
                boxSizing: "border-box",
              }}
            >
              <div style={{ fontSize: 8, fontWeight: 800, color: theme.danger, marginBottom: 6 }}>PDF</div>
              {[92, 76, 88, 60].map((w, i) => (
                <div key={i} style={{ height: 3, width: `${w}%`, background: "#EFEDEA", borderRadius: 2, marginBottom: 5 }} />
              ))}
            </div>
          </div>

          {closed && (
            <div
              style={{
                position: "absolute",
                left: 120,
                top: 210,
                display: "flex",
                alignItems: "center",
                gap: 8,
                padding: "7px 12px",
                borderRadius: radius.pill,
                background: "#E9F7EC",
                border: "1px solid #CDEBD5",
                color: "#0F7B3E",
                fontSize: 12,
                fontWeight: 600,
              }}
            >
              ✓ Saved to your Drive
            </div>
          )}
        </div>
      </div>

      {/* Retention comparison */}
      <div
        style={{
          position: "absolute",
          left: 0,
          right: 0,
          top: 600,
          display: "flex",
          justifyContent: "center",
          gap: 18,
          opacity: compare * (1 - folderOut),
          transform: `translateY(${(1 - compare) * 12}px)`,
        }}
      >
        <div style={{ padding: "12px 18px", borderRadius: 10, border: `1px solid ${theme.hairline}`, background: "#fff", display: "flex", alignItems: "center", gap: 10 }}>
          <span style={{ display: "flex", alignItems: "center", gap: 6, fontSize: 12, color: theme.inkMuted }}>
            <LogoMark size={14} />
            PaperGrade AI
          </span>
          <span style={{ fontSize: 12.5, fontWeight: 600, color: theme.inkFaint, textDecoration: frame > 88 ? "line-through" : "none" }}>
            auto-delete in 15 days
          </span>
        </div>
        <div style={{ padding: "12px 18px", borderRadius: 10, border: "1px solid #CDEBD5", background: "#F2FBF4", display: "flex", alignItems: "center", gap: 10 }}>
          <span style={{ fontSize: 12, color: theme.inkMuted }}>Your Drive</span>
          <span style={{ fontSize: 12.5, fontWeight: 700, color: "#0F7B3E" }}>kept forever</span>
        </div>
      </div>

      {/* Outro brand */}
      <div
        style={{
          position: "absolute",
          left: 0,
          right: 0,
          top: 250,
          display: "flex",
          flexDirection: "column",
          alignItems: "center",
          gap: 18,
          transform: `scale(${intepolateOutro(outro)})`,
        }}
      >
        <LogoMark size={112} trace={markTrace} fill={markFill} />
        <div style={{ display: "flex", flexDirection: "column", alignItems: "center", gap: 18, opacity: outro }}>
        <Wordmark size={30} style={{ letterSpacing: "-0.03em" }} />
        <div style={{ fontSize: 40, fontWeight: 700, letterSpacing: "-0.03em", color: theme.ink }}>
          Collect. Grade. Publish. Keep.
        </div>
        <div
          style={{
            marginTop: 6,
            display: "inline-flex",
            alignItems: "center",
            gap: 8,
            height: 44,
            padding: "0 22px",
            borderRadius: 8,
            background: theme.primary,
            color: "#fff",
            fontSize: 14,
            fontWeight: 600,
          }}
        >
          Open workspace →
        </div>
        </div>
      </div>

      <AbsoluteFill style={{ opacity: 1 - folderOut }}>
        <RoleBadge role="STUDENT" />
      </AbsoluteFill>
    </AbsoluteFill>
  );
};

function intepolateOutro(v: number) {
  return 0.96 + v * 0.04;
}
