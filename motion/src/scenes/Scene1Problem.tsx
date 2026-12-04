import React, { useMemo } from "react";
import { AbsoluteFill, interpolate, spring, useCurrentFrame, useVideoConfig } from "remotion";
import { theme } from "../theme";
import { FONT } from "../fonts";
import { LogoMark } from "../components/Brand";

/** Deterministic PRNG so every render is identical. */
function mulberry32(seed: number) {
  let a = seed >>> 0;
  return () => {
    a |= 0;
    a = (a + 0x6d2b79f5) | 0;
    let t = Math.imul(a ^ (a >>> 15), 1 | a);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

const LINES = ["48 scripts.", "One weekend.", "Zero certainty."];

export const Scene1Problem: React.FC = () => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();

  const sheets = useMemo(() => {
    const rnd = mulberry32(20261204);
    const cols = 8;
    const rows = 6;
    return Array.from({ length: 48 }, (_, i) => {
      const c = i % cols;
      const r = Math.floor(i / cols);
      return {
        id: i,
        x: 420 + c * 150 + (rnd() - 0.5) * 26,
        y: 470 + r * 96 + (rnd() - 0.5) * 22,
        rot: (rnd() - 0.5) * 9,
        delay: i * 0.9,
      };
    });
  }, []);

  const collapse = interpolate(frame, [92, 132], [0, 1], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
  });

  return (
    <AbsoluteFill style={{ background: theme.canvas, fontFamily: FONT, overflow: "hidden" }}>
      {/* Paper grid — the only "texture" in a Notion surface */}
      <div
        style={{
          position: "absolute",
          inset: 0,
          backgroundImage: `linear-gradient(${theme.grid} 1px, transparent 1px), linear-gradient(90deg, ${theme.grid} 1px, transparent 1px)`,
          backgroundSize: "32px 32px",
          maskImage: "radial-gradient(ellipse 70% 60% at 50% 62%, #000 30%, transparent 82%)",
          WebkitMaskImage: "radial-gradient(ellipse 70% 60% at 50% 62%, #000 30%, transparent 82%)",
        }}
      />

      {/* Headline */}
      <div
        style={{
          position: "absolute",
          top: 190,
          left: 0,
          right: 0,
          textAlign: "center",
          padding: "0 120px",
        }}
      >
        {LINES.map((line, i) => {
          const start = 10 + i * 20;
          const p = interpolate(frame, [start, start + 14], [0, 1], {
            extrapolateLeft: "clamp",
            extrapolateRight: "clamp",
          });
          return (
            <div
              key={line}
              style={{
                fontSize: i === 0 ? 58 : 52,
                fontWeight: i === 0 ? 700 : 600,
                letterSpacing: "-0.025em",
                lineHeight: 1.22,
                color: i === 0 ? theme.ink : theme.inkFaint,
                opacity: p,
                transform: `translateY(${(1 - p) * 14}px)`,
                filter: p < 1 ? `blur(${(1 - p) * 5}px)` : undefined,
              }}
            >
              {line}
            </div>
          );
        })}
      </div>

      {/* 48 sheets entering, then collapsing into one orderly row */}
      {sheets.map((s) => {
        const enter = spring({
          frame: frame - s.delay,
          fps,
          config: { damping: 200, mass: 0.55, stiffness: 120 },
        });
        const y = interpolate(enter, [0, 1], [s.y + 120, s.y]);
        const op = interpolate(enter, [0, 0.4], [0, 1], { extrapolateRight: "clamp" });

        const cx = interpolate(collapse, [0, 1], [s.x, 960 + (s.id - 23.5) * 1.6]);
        const cy = interpolate(collapse, [0, 1], [y, 700]);
        const sc = interpolate(collapse, [0, 1], [1, 0.42]);
        const rot = interpolate(collapse, [0, 1], [s.rot, 0]);
        const fade = interpolate(frame, [116, 134], [1, 0], {
          extrapolateLeft: "clamp",
          extrapolateRight: "clamp",
        });

        return (
          <div
            key={s.id}
            style={{
              position: "absolute",
              left: cx,
              top: cy,
              width: 96,
              height: 124,
              opacity: op * fade,
              transform: `translate(-50%, -50%) rotate(${rot}deg) scale(${sc})`,
              background: theme.surface,
              border: `1px solid ${theme.hairline}`,
              borderRadius: 6,
              boxShadow: theme.shadowCard,
            }}
          >
            <div style={{ padding: "14px 12px" }}>
              <div
                style={{
                  height: 5,
                  width: "58%",
                  borderRadius: 3,
                  background: "#DCE9F7",
                  marginBottom: 8,
                }}
              />
              {[100, 86, 92, 64].map((w, i) => (
                <div
                  key={i}
                  style={{
                    height: 4,
                    width: `${w}%`,
                    borderRadius: 2,
                    background: "#EFEDEA",
                    marginBottom: 7,
                  }}
                />
              ))}
            </div>
          </div>
        );
      })}

      {/* The row resolves into the PaperGrade AI mark */}
      <div
        style={{
          position: "absolute",
          left: 960,
          top: 700,
          opacity: interpolate(frame, [114, 124], [0, 1], { extrapolateLeft: "clamp", extrapolateRight: "clamp" }),
          transform: `translate(-50%, -50%) scale(${interpolate(
            spring({ frame: frame - 114, fps, config: { damping: 16, stiffness: 130 } }),
            [0, 1],
            [0.55, 1]
          )})`,
        }}
      >
        <LogoMark size={96} />
      </div>
    </AbsoluteFill>
  );
};
