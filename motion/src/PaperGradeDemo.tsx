import React from "react";
import { AbsoluteFill, Easing, interpolate, useCurrentFrame } from "remotion";
import { radius, theme } from "./theme";

const EASE_OUT = Easing.bezier(0.22, 1, 0.36, 1);
const EASE_IN_OUT = Easing.bezier(0.4, 0, 0.2, 1);

function clamp(
  frame: number,
  input: [number, number],
  output: [number, number],
  easing = EASE_OUT
) {
  return interpolate(frame, input, output, {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
    easing,
  });
}

function winOp(
  frame: number,
  enterStart: number,
  enterEnd: number,
  exitStart: number,
  exitEnd: number
) {
  if (frame < enterStart || frame > exitEnd) return 0;
  if (frame < enterEnd) return clamp(frame, [enterStart, enterEnd], [0, 1]);
  if (frame > exitStart) return clamp(frame, [exitStart, exitEnd], [1, 0]);
  return 1;
}

const FONT = "'Inter', -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif";

const DisplayCaption: React.FC<{
  lead: string;
  tail: string;
  opacity: number;
  y?: number;
  size?: number;
}> = ({ lead, tail, opacity, y = 0, size = 54 }) => {
  if (opacity <= 0.01) return null;
  return (
    <div
      style={{
        position: "absolute",
        top: 96,
        left: 0,
        right: 0,
        textAlign: "center",
        fontFamily: FONT,
        fontSize: size,
        fontWeight: 700,
        letterSpacing: size >= 60 ? "-2.125px" : "-1.875px",
        lineHeight: 1.06,
        opacity,
        transform: `translateY(${y}px)`,
        pointerEvents: "none",
      }}
    >
      <span style={{ color: theme.ink }}>{lead} </span>
      <span style={{ color: theme.inkFaint }}>{tail}</span>
    </div>
  );
};

const BackgroundParallaxField: React.FC<{ frame: number }> = ({ frame }) => {
  const scanBoost = winOp(frame, 430, 460, 560, 595);
  const baseOpacity = 0.08 + scanBoost * 0.22;
  const rows = [
    ["Aarav Sharma · 44.5/50", "Diya Patel · 47.0/50", "Rohan Verma · 41.0/50", "Kavya Dixit · 48.5/50", "Divyank · 39.5/50"],
    ["Sneha Nair · 46.0/50", "Aditya Rao · 43.5/50", "Meera Joshi · 49.0/50", "Kabir Shah · 42.0/50", "Ananya Iyer · 45.5/50"],
    ["Vivaan Mehta · 40.5/50", "Ishita Roy · 47.5/50", "Arjun Kulkarni · 44.0/50", "Tara Sen · 48.0/50", "Nikhil Jain · 41.5/50"],
    ["Priya Das · 45.0/50", "Siddharth · 43.0/50", "Riya Kapoor · 46.5/50", "Karan Malhotra · 38.5/50", "Neha Gupta · 47.0/50"],
  ];

  return (
    <div
      style={{
        position: "absolute",
        inset: 0,
        overflow: "hidden",
        opacity: baseOpacity,
        pointerEvents: "none",
        display: "flex",
        flexDirection: "column",
        justifyContent: "center",
        gap: 24,
        transform: `perspective(1200px) rotateX(${6 + scanBoost * 6}deg) scale(${1 + scanBoost * 0.05})`,
      }}
    >
      {rows.map((row, rIdx) => {
        const speed = (rIdx % 2 === 0 ? -1 : 1) * (0.65 + rIdx * 0.18 + scanBoost * 2.4);
        const tx = ((frame * speed) % 380) - 190;
        return (
          <div
            key={rIdx}
            style={{
              display: "flex",
              gap: 22,
              transform: `translateX(${tx}px)`,
              filter: `blur(${scanBoost > 0.3 ? 1 : 2.5}px)`,
            }}
          >
            {[...row, ...row].map((label, cIdx) => (
              <div
                key={cIdx}
                style={{
                  minWidth: 270,
                  padding: "13px 18px",
                  borderRadius: radius.card,
                  background: theme.surface,
                  border: `1px solid ${theme.hairline}`,
                  fontFamily: FONT,
                  fontSize: 15,
                  fontWeight: 500,
                  color: theme.inkSecondary,
                  whiteSpace: "nowrap",
                  boxShadow: theme.shadowCard,
                }}
              >
                {label}
              </div>
            ))}
          </div>
        );
      })}
    </div>
  );
};

export const PaperGradeDemo: React.FC = () => {
  const frame = useCurrentFrame();

  // ---------------------------------------------------------------------------
  // SCENE 1: TYPOGRAPHIC HOOK (0..104) + LOOP RETURN (990..1079)
  // ---------------------------------------------------------------------------
  const hookOp = frame < 120 ? winOp(frame, 0, 10, 86, 106) : clamp(frame, [995, 1030], [0, 1]);
  const hookScale = frame < 120 ? clamp(frame, [0, 18], [0.95, 1]) : clamp(frame, [995, 1030], [0.94, 1]);
  const hookFloat = Math.sin(frame * 0.08) * 4;

  // ---------------------------------------------------------------------------
  // SCENE 2: ANSWER KEY -> LOCKED RUBRIC (105..269)
  // ---------------------------------------------------------------------------
  const rubricOp = winOp(frame, 102, 118, 252, 272);
  const rubricFlip = clamp(frame, [250, 272], [0, 90], EASE_IN_OUT);
  const rubricScale = clamp(frame, [250, 272], [1, 0.8], EASE_IN_OUT);
  const akDropY = clamp(frame, [108, 134], [-180, 0]);
  const akTilt = clamp(frame, [108, 134], [-5, 0]);
  const rubricReady = frame >= 158;
  const chips = [
    { label: "Method +2.0", at: 162 },
    { label: "Formula +1.0", at: 167 },
    { label: "Diagram +1.5", at: 172 },
    { label: "Units +0.5", at: 177 },
  ];

  // ---------------------------------------------------------------------------
  // SCENE 3: PRE-AUTH & 30-MIN SUBMISSION WINDOW (270..434)
  // ---------------------------------------------------------------------------
  const submitOp = winOp(frame, 266, 282, 418, 438);
  const submitFlip = clamp(frame, [266, 286], [-90, 0]);
  const scriptDropY = clamp(frame, [295, 322], [-130, 0]);
  const scriptQueued = frame >= 345;

  // ---------------------------------------------------------------------------
  // SCENE 4: OVERNIGHT BATCH GRADING & BOUNDING-BOX PROOF (435..644)
  // ---------------------------------------------------------------------------
  const scanOp = winOp(frame, 432, 450, 512, 528);
  const scanCount = Math.round(clamp(frame, [438, 512], [18, 48], Easing.linear));

  const gradedOp = winOp(frame, 512, 530, 835, 858);
  const gradedX = clamp(frame, [642, 672], [0, -295]);
  // Focus swap: when Appeal card arrives (650..740), Aarav card softens briefly then snaps sharp on override (740+)
  const appealActive = frame >= 645 && frame < 740;
  const gradedBlur = appealActive ? 2.5 : 0;
  const isOverridden = frame >= 742;
  const scoreDisplay = isOverridden
    ? clamp(frame, [742, 762], [44.5, 46.0]).toFixed(1)
    : "44.5";

  // ---------------------------------------------------------------------------
  // SCENE 5: TEACHER INSPECTION & STUDENT APPEAL (645..854)
  // ---------------------------------------------------------------------------
  const appealOp = winOp(frame, 648, 668, 835, 858);
  const appealX = clamp(frame, [648, 668], [110, 0]);
  const appealBlur = frame >= 742 ? 2.2 : 0;
  const auditOp = clamp(frame, [756, 772], [0, 1]);

  // ---------------------------------------------------------------------------
  // SCENE 6: PUBLISH, DRIVE SYNC & LOOP (855..1079)
  // ---------------------------------------------------------------------------
  const publishOp = winOp(frame, 852, 872, 985, 1008);
  const publishScale = clamp(frame, [985, 1008], [1, 0.88], EASE_IN_OUT);
  const emphasizeRank = frame >= 920;

  // Captions
  const cap1 = frame < 120 ? winOp(frame, 0, 10, 86, 104) : clamp(frame, [995, 1030], [0, 1]);
  const cap2 = winOp(frame, 106, 122, 248, 266);
  const cap3 = winOp(frame, 272, 288, 414, 432);
  const cap4 = winOp(frame, 438, 454, 628, 644);
  const cap5 = winOp(frame, 648, 664, 832, 850);
  const cap6 = winOp(frame, 856, 872, 980, 998);

  return (
    <AbsoluteFill
      style={{
        backgroundColor: theme.canvas,
        fontFamily: FONT,
        overflow: "hidden",
      }}
    >
      <BackgroundParallaxField frame={frame} />

      {/* TOP DISPLAY TYPOGRAPHY */}
      <DisplayCaption lead="48 handwritten scripts." tail="One locked rubric." opacity={cap1} size={62} />
      <DisplayCaption lead="Rubric first." tail="Zero guesswork." opacity={cap2} />
      <DisplayCaption lead="30-minute window." tail="Zero server rush." opacity={cap3} />
      <DisplayCaption lead="Graded overnight." tail="Step by step." opacity={cap4} />
      <DisplayCaption lead="Fairness, with" tail="an audit trail." opacity={cap5} />
      <DisplayCaption lead="Published to" tail="every student." opacity={cap6} />

      {/* SCENE 1 & LOOP: FLOATING EXAM CARDS (Multi-object DoF) */}
      {hookOp > 0.01 && (
        <div
          style={{
            position: "absolute",
            inset: 0,
            display: "flex",
            alignItems: "center",
            justifyContent: "center",
            opacity: hookOp,
            transform: `scale(${hookScale})`,
          }}
        >
          {/* Blurred Left Context Card */}
          <div
            style={{
              position: "absolute",
              transform: `translate(-430px, ${35 - hookFloat}px) rotate(-3deg)`,
              width: 340,
              padding: 22,
              borderRadius: 14,
              background: theme.surface,
              border: `1px solid ${theme.hairline}`,
              boxShadow: theme.shadowCard,
              filter: "blur(3px)",
              opacity: 0.65,
            }}
          >
            <div style={{ fontSize: 13, color: theme.inkMuted, fontWeight: 600 }}>CHEMISTRY BOARDS</div>
            <div style={{ fontSize: 20, fontWeight: 700, color: theme.ink, marginTop: 6 }}>70 Marks · 32 Scripts</div>
          </div>

          {/* Blurred Right Context Card */}
          <div
            style={{
              position: "absolute",
              transform: `translate(430px, ${55 + hookFloat}px) rotate(3deg)`,
              width: 340,
              padding: 22,
              borderRadius: 14,
              background: theme.surface,
              border: `1px solid ${theme.hairline}`,
              boxShadow: theme.shadowCard,
              filter: "blur(3px)",
              opacity: 0.65,
            }}
          >
            <div style={{ fontSize: 13, color: theme.inkMuted, fontWeight: 600 }}>MATHS 2 · CHAMPS</div>
            <div style={{ fontSize: 20, fontWeight: 700, color: theme.ink, marginTop: 6 }}>40 Marks · 28 Scripts</div>
          </div>

          {/* Sharp Center Hero Card */}
          <div
            style={{
              transform: `translateY(${45 + hookFloat * 0.5}px)`,
              width: 540,
              padding: 28,
              borderRadius: 16,
              background: theme.surface,
              border: `1px solid ${theme.hairline}`,
              boxShadow: theme.shadowModal,
            }}
          >
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
              <span style={{ fontSize: 12, fontWeight: 600, letterSpacing: "0.08em", color: theme.primary }}>
                12TH CET · PHYSICS
              </span>
              <span
                style={{
                  padding: "4px 10px",
                  borderRadius: radius.pill,
                  background: theme.canvas,
                  border: `1px solid ${theme.hairline}`,
                  fontSize: 12,
                  fontWeight: 600,
                  color: theme.inkSecondary,
                }}
              >
                50 Marks
              </span>
            </div>
            <div style={{ fontSize: 26, fontWeight: 700, color: theme.ink, marginTop: 10 }}>
              Physics Mid-Term
            </div>
            <div style={{ fontSize: 15, color: theme.inkMuted, marginTop: 6 }}>
              48 handwritten scripts · Rubric-locked evaluation
            </div>
          </div>
        </div>
      )}

      {/* SCENE 2: ANSWER KEY -> LOCKED RUBRIC */}
      {rubricOp > 0.01 && (
        <div
          style={{
            position: "absolute",
            inset: 0,
            display: "flex",
            flexDirection: "column",
            alignItems: "center",
            justifyContent: "center",
            opacity: rubricOp,
            transform: `perspective(1200px) rotateY(${rubricFlip}deg) scale(${rubricScale}) translateY(35px)`,
          }}
        >
          {/* Blurred background badge */}
          <div
            style={{
              position: "absolute",
              transform: "translate(-360px, -95px)",
              padding: "10px 16px",
              borderRadius: radius.card,
              background: theme.surface,
              border: `1px solid ${theme.hairline}`,
              filter: "blur(2.5px)",
              opacity: 0.6,
              fontSize: 14,
              fontWeight: 600,
            }}
          >
            QuestionPaper.pdf
          </div>

          <div
            style={{
              transform: `translateY(${akDropY}px) rotate(${akTilt}deg)`,
              width: 580,
              background: theme.ink,
              color: theme.surface,
              borderRadius: 14,
              padding: "20px 26px",
              display: "flex",
              alignItems: "center",
              justifyContent: "space-between",
              boxShadow: theme.shadowModal,
            }}
          >
            <div>
              <div style={{ fontSize: 18, fontWeight: 600 }}>Official_AnswerKey.pdf</div>
              <div style={{ fontSize: 14, color: theme.inkFaint, marginTop: 4 }}>
                {rubricReady
                  ? "10 questions · 50 marks · 24 criteria ✓"
                  : "Synthesizing step-by-step rubric…"}
              </div>
            </div>
            <div
              style={{
                padding: "6px 12px",
                borderRadius: radius.pill,
                background: rubricReady ? theme.success : theme.inkSecondary,
                color: theme.surface,
                fontSize: 12,
                fontWeight: 700,
              }}
            >
              {rubricReady ? "READY" : "PARSING"}
            </div>
          </div>

          <div
            style={{
              display: "flex",
              gap: 12,
              marginTop: 22,
              flexWrap: "wrap",
              justifyContent: "center",
            }}
          >
            {chips.map((c) => {
              const op = clamp(frame, [c.at, c.at + 10], [0, 1]);
              const sc = clamp(frame, [c.at, c.at + 10], [0.82, 1]);
              return (
                <div
                  key={c.label}
                  style={{
                    opacity: op,
                    transform: `scale(${sc})`,
                    padding: "10px 18px",
                    borderRadius: radius.pill,
                    background: theme.surface,
                    border: `1px solid ${theme.hairline}`,
                    boxShadow: theme.shadowCard,
                    fontSize: 16,
                    fontWeight: 600,
                    color: theme.ink,
                  }}
                >
                  {c.label}
                </div>
              );
            })}
          </div>

          <div
            style={{
              marginTop: 26,
              opacity: clamp(frame, [186, 200], [0, 1]),
              padding: "12px 28px",
              borderRadius: radius.input,
              background: theme.primary,
              color: theme.surface,
              fontSize: 16,
              fontWeight: 600,
              boxShadow: theme.shadowCard,
            }}
          >
            Lock Rubric
          </div>
        </div>
      )}

      {/* SCENE 3: STUDENT SUBMISSION WINDOW */}
      {submitOp > 0.01 && (
        <div
          style={{
            position: "absolute",
            inset: 0,
            display: "flex",
            alignItems: "center",
            justifyContent: "center",
            opacity: submitOp,
            transform: `perspective(1200px) rotateY(${submitFlip}deg) translateY(30px)`,
          }}
        >
          {/* Blurred sibling upload pills */}
          <div
            style={{
              position: "absolute",
              transform: "translate(-390px, -110px)",
              padding: "10px 16px",
              borderRadius: radius.pill,
              background: theme.surface,
              border: `1px solid ${theme.hairline}`,
              filter: "blur(2.5px)",
              opacity: 0.65,
              fontSize: 14,
              fontWeight: 500,
            }}
          >
            Diya #101 · Queued ✓
          </div>
          <div
            style={{
              position: "absolute",
              transform: "translate(400px, 115px)",
              padding: "10px 16px",
              borderRadius: radius.pill,
              background: theme.surface,
              border: `1px solid ${theme.hairline}`,
              filter: "blur(2.5px)",
              opacity: 0.65,
              fontSize: 14,
              fontWeight: 500,
            }}
          >
            7-Day Pre-Auth ✓
          </div>

          <div
            style={{
              width: 600,
              background: theme.surface,
              border: `1px solid ${theme.hairline}`,
              borderRadius: 16,
              padding: 28,
              boxShadow: theme.shadowModal,
            }}
          >
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
              <div style={{ fontSize: 19, fontWeight: 700, color: theme.ink }}>
                Student Submission Window
              </div>
              <div
                style={{
                  padding: "4px 12px",
                  borderRadius: radius.pill,
                  background: "#E8F7EC",
                  color: theme.success,
                  fontSize: 13,
                  fontWeight: 700,
                }}
              >
                30:00 LIVE
              </div>
            </div>

            <div
              style={{
                marginTop: 22,
                transform: `translateY(${scriptDropY}px)`,
                padding: "18px 20px",
                borderRadius: 12,
                background: theme.canvas,
                border: `1px solid ${theme.hairline}`,
                display: "flex",
                justifyContent: "space-between",
                alignItems: "center",
              }}
            >
              <div>
                <div style={{ fontSize: 16, fontWeight: 600, color: theme.ink }}>
                  Aarav_Physics.pdf
                </div>
                <div style={{ fontSize: 13, color: theme.inkMuted, marginTop: 4 }}>
                  Roll #104 · 6 pages · Pre-authenticated
                </div>
              </div>
              <div
                style={{
                  padding: "6px 14px",
                  borderRadius: radius.pill,
                  background: scriptQueued ? theme.ink : theme.hairline,
                  color: scriptQueued ? theme.surface : theme.inkSecondary,
                  fontSize: 13,
                  fontWeight: 600,
                }}
              >
                {scriptQueued ? "Queued 8:00 PM ✓" : "Uploading…"}
              </div>
            </div>
          </div>
        </div>
      )}

      {/* SCENE 4: BATCH SCANNER */}
      {scanOp > 0.01 && (
        <div
          style={{
            position: "absolute",
            inset: 0,
            display: "flex",
            flexDirection: "column",
            alignItems: "center",
            justifyContent: "center",
            opacity: scanOp,
            transform: "translateY(30px)",
          }}
        >
          <div
            style={{
              padding: "8px 18px",
              borderRadius: radius.pill,
              background: theme.surface,
              border: `1px solid ${theme.hairline}`,
              boxShadow: theme.shadowCard,
              fontSize: 15,
              fontWeight: 600,
              color: theme.ink,
              marginBottom: 14,
            }}
          >
            8:00 PM Batch · grading {scanCount} / 48
          </div>
          <div
            style={{
              width: 380,
              height: 84,
              borderRadius: 14,
              border: `2px solid ${theme.primary}`,
              background: "rgba(255,255,255,0.72)",
              boxShadow: theme.shadowModal,
            }}
          />
        </div>
      )}

      {/* SCENE 4 & 5: FEATURED GRADED SCRIPT CARD (with bounding-box proof) */}
      {gradedOp > 0.01 && (
        <div
          style={{
            position: "absolute",
            left: "50%",
            top: "54%",
            transform: `translate(calc(-50% + ${gradedX}px), -50%)`,
            opacity: gradedOp * (appealActive ? 0.65 : 1),
            filter: `blur(${gradedBlur}px)`,
            width: 530,
            background: theme.surface,
            border: `1px solid ${theme.hairline}`,
            borderRadius: 16,
            padding: 26,
            boxShadow: theme.shadowModal,
          }}
        >
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "baseline" }}>
            <div>
              <div style={{ fontSize: 13, color: theme.inkMuted, fontWeight: 600 }}>
                PHYSICS MID-TERM · ROLL #104
              </div>
              <div style={{ fontSize: 26, fontWeight: 700, color: theme.ink, marginTop: 4 }}>
                Aarav Sharma
              </div>
            </div>
            <div
              style={{
                fontSize: 34,
                fontWeight: 700,
                color: isOverridden ? theme.success : theme.ink,
              }}
            >
              {scoreDisplay}
              <span style={{ fontSize: 18, color: theme.inkMuted }}> / 50</span>
            </div>
          </div>

          {/* Mini Bounding-Box Evidence Strip */}
          <div
            style={{
              marginTop: 18,
              padding: 12,
              borderRadius: 10,
              background: theme.canvas,
              border: `1px solid ${theme.hairline}`,
              display: "flex",
              gap: 10,
            }}
          >
            <div
              style={{
                flex: 1,
                height: 36,
                borderRadius: 6,
                border: `1.5px solid ${theme.success}`,
                background: "#E8F7EC",
                display: "flex",
                alignItems: "center",
                justifyContent: "center",
                fontSize: 13,
                fontWeight: 600,
                color: theme.success,
              }}
            >
              Q1–Q3 Verified ✓
            </div>
            <div
              style={{
                flex: 1,
                height: 36,
                borderRadius: 6,
                border: `1.5px solid ${isOverridden ? theme.success : theme.warning}`,
                background: isOverridden ? "#E8F7EC" : "#FFF4EC",
                display: "flex",
                alignItems: "center",
                justifyContent: "center",
                fontSize: 13,
                fontWeight: 600,
                color: isOverridden ? theme.success : theme.warning,
              }}
            >
              {isOverridden ? "Q4 +1.5 ✓" : "Q4 −1.5 · Box"}
            </div>
          </div>
        </div>
      )}

      {/* SCENE 5: STUDENT APPEAL CARD */}
      {appealOp > 0.01 && (
        <div
          style={{
            position: "absolute",
            left: "50%",
            top: "54%",
            transform: `translate(calc(-50% + 285px + ${appealX}px), -50%)`,
            opacity: appealOp * (frame >= 742 ? 0.72 : 1),
            filter: `blur(${appealBlur}px)`,
            width: 440,
            background: theme.surface,
            border: `1px solid ${theme.hairline}`,
            borderRadius: 16,
            padding: 24,
            boxShadow: theme.shadowModal,
          }}
        >
          <div
            style={{
              opacity: auditOp,
              display: "inline-block",
              padding: "4px 12px",
              borderRadius: radius.pill,
              background: "#E8F7EC",
              color: theme.success,
              fontSize: 12,
              fontWeight: 700,
              marginBottom: 10,
            }}
          >
            Audit Logged ✓
          </div>
          <div style={{ fontSize: 18, fontWeight: 700, color: theme.ink }}>
            Student Appeal · Q4
          </div>
          <div style={{ fontSize: 14, color: theme.inkMuted, marginTop: 6 }}>
            “Used alternate derivation for flux.”
          </div>
          <div
            style={{
              marginTop: 18,
              padding: "12px 16px",
              borderRadius: 10,
              background: theme.canvas,
              display: "flex",
              justifyContent: "space-between",
              alignItems: "center",
            }}
          >
            <span style={{ fontSize: 14, fontWeight: 600, color: theme.inkSecondary }}>
              Faculty Override
            </span>
            <span style={{ fontSize: 16, fontWeight: 700, color: theme.success }}>
              +1.5 marks
            </span>
          </div>
        </div>
      )}

      {/* SCENE 6: PUBLISH & DRIVE SYNC */}
      {publishOp > 0.01 && (
        <div
          style={{
            position: "absolute",
            inset: 0,
            display: "flex",
            alignItems: "center",
            justifyContent: "center",
            opacity: publishOp,
            transform: `scale(${publishScale}) translateY(30px)`,
          }}
        >
          {/* Orbiting blurred delivery pills */}
          <div
            style={{
              position: "absolute",
              transform: "translate(-420px, -135px)",
              padding: "10px 16px",
              borderRadius: radius.pill,
              background: theme.surface,
              border: `1px solid ${theme.hairline}`,
              filter: "blur(2px)",
              opacity: 0.7,
              fontSize: 13,
              fontWeight: 600,
              color: theme.success,
            }}
          >
            Google Drive · Synced ✓
          </div>
          <div
            style={{
              position: "absolute",
              transform: "translate(420px, 135px)",
              padding: "10px 16px",
              borderRadius: radius.pill,
              background: theme.surface,
              border: `1px solid ${theme.hairline}`,
              filter: "blur(2px)",
              opacity: 0.7,
              fontSize: 13,
              fontWeight: 600,
              color: theme.inkSecondary,
            }}
          >
            48 Students Notified ✓
          </div>

          <div
            style={{
              width: 640,
              background: theme.surface,
              border: `1px solid ${theme.hairline}`,
              borderRadius: 18,
              padding: 24,
              boxShadow: theme.shadowModal,
              display: "flex",
              flexDirection: "column",
              gap: 12,
            }}
          >
            {[
              {
                title: "Rank #2 · Aarav Sharma · 46.0 / 50",
                sub: "Appeal resolved · +1.5 marks",
                badge: "PUBLISHED",
                highlight: true,
              },
              {
                title: "Google Drive · Permanent PDF synced",
                sub: "Annotated script backed up to institute Drive",
                badge: "SYNCED ✓",
                highlight: false,
              },
              {
                title: "Student Portal · Results live",
                sub: "48 students notified with deep links",
                badge: "SENT",
                highlight: false,
              },
            ].map((row, idx) => {
              const dimmed = emphasizeRank && !row.highlight;
              return (
                <div
                  key={idx}
                  style={{
                    padding: "16px 20px",
                    borderRadius: 12,
                    background: row.highlight && emphasizeRank ? theme.surface : theme.canvas,
                    border: `1px solid ${
                      row.highlight && emphasizeRank ? theme.ink : theme.hairline
                    }`,
                    opacity: dimmed ? 0.45 : 1,
                    transform: row.highlight && emphasizeRank ? "scale(1.02)" : "scale(1)",
                    display: "flex",
                    justifyContent: "space-between",
                    alignItems: "center",
                  }}
                >
                  <div>
                    <div style={{ fontSize: 16, fontWeight: 600, color: theme.ink }}>
                      {row.title}
                    </div>
                    <div style={{ fontSize: 13, color: theme.inkMuted, marginTop: 3 }}>
                      {row.sub}
                    </div>
                  </div>
                  <div
                    style={{
                      padding: "5px 12px",
                      borderRadius: radius.pill,
                      background: row.highlight ? theme.ink : theme.surface,
                      color: row.highlight ? theme.surface : theme.success,
                      border: `1px solid ${theme.hairline}`,
                      fontSize: 12,
                      fontWeight: 700,
                    }}
                  >
                    {row.badge}
                  </div>
                </div>
              );
            })}
          </div>
        </div>
      )}
    </AbsoluteFill>
  );
};
