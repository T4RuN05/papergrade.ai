"use client";

import React, { useEffect, useState, useCallback, useRef } from "react";
import { createPortal } from "react-dom";

export const STREAK_MILESTONES = [5, 10, 20, 30, 50, 75, 100] as const;

export function getHighestReachedMilestone(streak: number): number {
  let best = 0;
  for (const m of STREAK_MILESTONES) {
    if (streak >= m) best = m;
  }
  return best;
}

export function getMilestoneMessage(milestone: number): string {
  if (milestone >= 100) return "One hundred straight. Legendary consistency.";
  if (milestone >= 75) return "Seventy-five exams in a row. Pure discipline.";
  if (milestone >= 50) return "Half a century of exams. Keep setting the bar.";
  if (milestone >= 30) return "Thirty exams strong. Unstoppable momentum.";
  if (milestone >= 20) return "Twenty straight exams. Locked right in.";
  if (milestone >= 10) return "Double digits. Your habit is paying off.";
  if (milestone >= 5) return "Five in a row. Keep showing up.";
  return "Every exam counts. Keep going.";
}

export interface StreakCelebrationOverlayProps {
  isOpen: boolean;
  streak: number;
  targetRef: React.RefObject<HTMLElement | null>;
  onComplete: () => void;
}

type Phase = "enter" | "reveal" | "hold" | "morph" | "done";

const EMBERS = [
  { x: -82, y: -120, size: 7, delay: 0.0, color: "#fb923c" },
  { x: 84, y: -110, size: 6, delay: 0.14, color: "#facc15" },
  { x: -114, y: -40, size: 5.5, delay: 0.28, color: "#fdba74" },
  { x: 112, y: -32, size: 6.5, delay: 0.1, color: "#f97316" },
  { x: -48, y: -144, size: 5.5, delay: 0.36, color: "#fde047" },
  { x: 52, y: -136, size: 6, delay: 0.2, color: "#fb923c" },
  { x: -124, y: 20, size: 4.5, delay: 0.26, color: "#facc15" },
  { x: 120, y: 18, size: 4.5, delay: 0.4, color: "#fdba74" },
];

export function StreakCelebrationOverlay({
  isOpen,
  streak,
  targetRef,
  onComplete,
}: StreakCelebrationOverlayProps) {
  const [mounted, setMounted] = useState(false);
  const [phase, setPhase] = useState<Phase>("enter");
  const [displayNumber, setDisplayNumber] = useState(0);
  const [numberSettled, setNumberSettled] = useState(false);
  const [morphTransform, setMorphTransform] = useState<string>("translate3d(0, 0, 0) scale(1)");
  const flameAnchorRef = useRef<HTMLDivElement>(null);
  const timersRef = useRef<Array<ReturnType<typeof setTimeout>>>([]);
  const rafRef = useRef<number | null>(null);
  const morphStartedRef = useRef(false);

  const clearTimers = useCallback(() => {
    for (const t of timersRef.current) clearTimeout(t);
    timersRef.current = [];
  }, []);

  const stopRaf = useCallback(() => {
    if (rafRef.current !== null) {
      cancelAnimationFrame(rafRef.current);
      rafRef.current = null;
    }
  }, []);

  const triggerMorph = useCallback(() => {
    if (morphStartedRef.current) return;
    morphStartedRef.current = true;
    clearTimers();
    stopRaf();

    const pillEl = targetRef.current;
    const targetFlame = pillEl
      ? (pillEl.querySelector("svg") as HTMLElement | null) || pillEl
      : null;
    const anchorEl = flameAnchorRef.current;
    if (targetFlame && anchorEl) {
      const tRect = targetFlame.getBoundingClientRect();
      const aRect = anchorEl.getBoundingClientRect();
      const dx = tRect.left + tRect.width / 2 - (aRect.left + aRect.width / 2);
      const dy = tRect.top + tRect.height / 2 - (aRect.top + aRect.height / 2);
      const targetScale = tRect.width / Math.max(1, aRect.width);
      setMorphTransform(
        `translate3d(${dx.toFixed(2)}px, ${dy.toFixed(2)}px, 0) scale(${targetScale.toFixed(4)})`
      );
    } else {
      setMorphTransform("translate3d(0, -18px, 0) scale(0.13)");
    }

    setPhase("morph");
    const doneTimer = setTimeout(() => {
      if (targetRef.current) {
        targetRef.current.animate(
          [
            { transform: "scale(1)" },
            { transform: "scale(1.18)" },
            { transform: "scale(0.95)" },
            { transform: "scale(1.04)" },
            { transform: "scale(1)" },
          ],
          { duration: 420, easing: "cubic-bezier(0.22, 1, 0.36, 1)" }
        );
      }
      setPhase("done");
      onComplete();
    }, 940);
    timersRef.current.push(doneTimer);
  }, [clearTimers, stopRaf, onComplete, targetRef]);

  useEffect(() => {
    setMounted(true);
  }, []);

  useEffect(() => {
    if (!isOpen) {
      clearTimers();
      stopRaf();
      morphStartedRef.current = false;
      setPhase("enter");
      setDisplayNumber(0);
      setNumberSettled(false);
      setMorphTransform("translate3d(0, 0, 0) scale(1)");
      return;
    }

    morphStartedRef.current = false;
    setPhase("enter");
    setDisplayNumber(0);
    setNumberSettled(false);
    setMorphTransform("translate3d(0, 0, 0) scale(1)");

    // 1. Clean ignition (0–780ms)
    // 2. Suspenseful quartic ease-out count-up (680ms -> 2280ms)
    // 3. Stays open until user taps or presses Escape
    const tReveal = setTimeout(() => {
      setPhase("reveal");
      const durationMs = 1600;
      const startTime = performance.now();
      const tick = (now: number) => {
        const elapsed = now - startTime;
        const p = Math.min(1, elapsed / durationMs);
        const eased = 1 - Math.pow(1 - p, 4);
        setDisplayNumber(Math.round(eased * streak));
        if (p < 1) {
          rafRef.current = requestAnimationFrame(tick);
        } else {
          rafRef.current = null;
          setDisplayNumber(streak);
          setNumberSettled(true);
          setPhase("hold");
        }
      };
      rafRef.current = requestAnimationFrame(tick);
    }, 680);

    timersRef.current = [tReveal];
    return () => {
      clearTimers();
      stopRaf();
    };
  }, [isOpen, streak, clearTimers, stopRaf]);

  useEffect(() => {
    if (!isOpen) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") triggerMorph();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [isOpen, triggerMorph]);

  if (!mounted || !isOpen || phase === "done") return null;

  const isMorphing = phase === "morph";
  const showNumber = phase === "reveal" || phase === "hold";
  const showCopy = phase === "hold";

  return createPortal(
    <div
      role="dialog"
      aria-modal="true"
      aria-label={`${streak}-exam streak celebration`}
      onClick={triggerMorph}
      className="fixed inset-0 z-[9990] flex flex-col items-center justify-center cursor-pointer select-none px-6"
    >
      <style>{`
        @keyframes pgCelebSpark {
          0% { opacity: 0; transform: translate3d(-50%, 0, 0) scale(0.1); }
          20% { opacity: 1; transform: translate3d(-50%, -6px, 0) scale(1.25); }
          100% { opacity: 0; transform: translate3d(-50%, -18px, 0) scale(2.2); }
        }
        @keyframes pgCelebIgnite {
          0% {
            opacity: 0;
            transform: translate3d(0, 32px, 0) scale(0.22, 0.12);
            filter: brightness(2.0);
          }
          32% {
            opacity: 1;
            transform: translate3d(0, 6px, 0) scale(0.68, 0.96);
            filter: brightness(1.45);
          }
          65% {
            opacity: 1;
            transform: translate3d(0, -4px, 0) scale(1.06, 1.08);
            filter: brightness(1.12);
          }
          100% {
            opacity: 1;
            transform: translate3d(0, 0, 0) scale(1, 1);
            filter: brightness(1);
          }
        }
        @keyframes pgCelebGlowBloom {
          0% { opacity: 0; transform: scale(0.25); }
          40% { opacity: 0.72; transform: scale(1.08); }
          100% { opacity: 0.42; transform: scale(1); }
        }
        @keyframes pgCelebFlicker {
          0%, 100% { transform: scaleY(1) scaleX(1) rotate(0deg); }
          30% { transform: scaleY(1.06) scaleX(0.96) rotate(-1.5deg); }
          65% { transform: scaleY(0.95) scaleX(1.03) rotate(1.5deg); }
        }
        @keyframes pgCelebCore {
          0%, 100% { transform: scale(1); opacity: 0.95; }
          50% { transform: scale(1.08, 0.94); opacity: 1; }
        }
        @keyframes pgCelebEmber {
          0% { transform: translate3d(0, 14px, 0) scale(0.4); opacity: 0; }
          30% { opacity: 0.9; }
          100% { transform: translate3d(0, -24px, 0) scale(0.9); opacity: 0; }
        }
        @keyframes pgCelebNumBounce {
          0% { transform: scale(1); }
          32% { transform: scale(1.22); }
          60% { transform: scale(0.94); }
          82% { transform: scale(1.06); }
          100% { transform: scale(1); }
        }
        @keyframes pgHintBreathe {
          0%, 100% { opacity: 0.65; }
          50% { opacity: 1; }
        }
        .pg-celeb-spark {
          animation: pgCelebSpark 480ms cubic-bezier(0.22, 1, 0.36, 1) both;
        }
        .pg-celeb-ignite {
          transform-origin: center 88%;
          animation: pgCelebIgnite 780ms cubic-bezier(0.22, 1, 0.36, 1) both;
        }
        .pg-celeb-glow {
          animation: pgCelebGlowBloom 820ms cubic-bezier(0.22, 1, 0.36, 1) both;
        }
        .pg-celeb-body {
          transform-box: view-box;
          transform-origin: 16px 28px;
          animation: pgCelebFlicker 1.35s ease-in-out infinite;
        }
        .pg-celeb-core {
          transform-box: view-box;
          transform-origin: 16px 27px;
          animation: pgCelebCore 1.05s ease-in-out infinite;
        }
        .pg-celeb-ember {
          animation: pgCelebEmber 1.45s ease-out infinite;
        }
        .pg-celeb-num-bounce {
          animation: pgCelebNumBounce 520ms cubic-bezier(0.22, 1, 0.36, 1) both;
        }
        .pg-celeb-hint {
          animation: pgHintBreathe 2.2s ease-in-out infinite;
        }
        @media (prefers-reduced-motion: reduce) {
          .pg-celeb-spark,
          .pg-celeb-ignite,
          .pg-celeb-glow,
          .pg-celeb-body,
          .pg-celeb-core,
          .pg-celeb-ember,
          .pg-celeb-num-bounce,
          .pg-celeb-hint {
            animation: none;
          }
        }
      `}</style>

      {/* Deep solid-alpha dark backdrop (inline rgba so Tailwind version never drops it) */}
      <div
        aria-hidden="true"
        style={{
          backgroundColor: "rgba(0, 0, 0, 0.88)",
          opacity: isMorphing ? 0 : 1,
          transition: isMorphing ? "opacity 700ms ease" : "opacity 320ms ease",
        }}
        className="fixed inset-0 pointer-events-none"
      />

      {/* Clean iconic 216px flame mascot anchor (morphs straight into exact pill SVG) */}
      <div className="relative z-10 flex flex-col items-center">
        <div
          ref={flameAnchorRef}
          style={{
            width: 216,
            height: 216,
            transform: isMorphing ? morphTransform : "translate3d(0, 0, 0) scale(1)",
            opacity: isMorphing ? 0 : 1,
            transition: isMorphing
              ? "transform 920ms cubic-bezier(0.42, 0, 0.16, 1), opacity 220ms ease 720ms"
              : "none",
          }}
          className="relative flex items-center justify-center will-change-transform"
        >
          {/* Base ignition spark flash */}
          {!isMorphing && (
            <span
              aria-hidden="true"
              className="pg-celeb-spark absolute left-1/2 bottom-7 w-11 h-11 rounded-full pointer-events-none"
              style={{
                background:
                  "radial-gradient(circle, rgba(255,255,255,0.95) 0%, rgba(254,240,138,0.8) 38%, rgba(249,115,22,0) 74%)",
              }}
            />
          )}

          {/* Soft ambient firelight bloom */}
          {!isMorphing && (
            <span
              aria-hidden="true"
              className="pg-celeb-glow absolute -inset-6 rounded-full pointer-events-none"
              style={{
                background:
                  "radial-gradient(circle, rgba(251,146,60,0.42) 0%, rgba(234,88,12,0.18) 46%, rgba(234,88,12,0) 72%)",
              }}
            />
          )}

          {!isMorphing &&
            EMBERS.map((e, i) => (
              <span
                key={i}
                aria-hidden="true"
                className="pg-celeb-ember absolute rounded-full pointer-events-none"
                style={{
                  width: e.size,
                  height: e.size,
                  backgroundColor: e.color,
                  left: `calc(50% + ${e.x}px)`,
                  top: `calc(50% + ${e.y}px)`,
                  animationDelay: `${e.delay + 0.35}s`,
                }}
              />
            ))}

          <div className={isMorphing ? "" : "pg-celeb-ignite"}>
            <svg viewBox="0 0 32 32" width="216" height="216" className="block drop-shadow-md overflow-visible">
              <defs>
                <linearGradient id="pgCelebOuter" x1="16" y1="2" x2="16" y2="30" gradientUnits="userSpaceOnUse">
                  <stop offset="0%" stopColor="#ffedd5" />
                  <stop offset="22%" stopColor="#f97316" />
                  <stop offset="68%" stopColor="#ea580c" />
                  <stop offset="100%" stopColor="#9a3412" />
                </linearGradient>
                <linearGradient id="pgCelebMid" x1="16" y1="8" x2="16" y2="29" gradientUnits="userSpaceOnUse">
                  <stop offset="0%" stopColor="#fb923c" />
                  <stop offset="100%" stopColor="#ea580c" />
                </linearGradient>
                <linearGradient id="pgCelebInner" x1="16" y1="12" x2="16" y2="28" gradientUnits="userSpaceOnUse">
                  <stop offset="0%" stopColor="#fef08a" />
                  <stop offset="65%" stopColor="#facc15" />
                  <stop offset="100%" stopColor="#fb923c" />
                </linearGradient>
              </defs>

              <path
                className="pg-celeb-body"
                d="M16 2.6C16 2.6 19.3 6.3 19.8 9.8C20.2 11.4 19.5 12.6 18.8 13.4C20.5 12.4 21.8 10.6 22.1 9.6C24.7 12.5 26.2 16 26.2 19.7C26.2 25.3 21.7 29.4 16 29.4C10.3 29.4 5.8 25.3 5.8 19.7C5.8 15.6 8 12.1 10.7 9.2C10.7 9.2 11.2 11.6 12.5 12.7C11.9 8.7 14.3 5.1 16 2.6Z"
                fill="url(#pgCelebOuter)"
              />
              <path
                className="pg-celeb-body"
                d="M16 7.4C16 7.4 18.7 10.8 18.9 13.6C20.1 12.9 21 11.8 21.4 11.2C23.1 13.4 24 16.3 24 19.4C24 24 20.5 27.6 16 27.6C11.5 27.6 8 24 8 19.4C8 16.2 9.4 13.5 11.3 11.5C11.6 12.7 12.3 13.6 13.2 14.1C13 11.2 14.5 9.1 16 7.4Z"
                fill="url(#pgCelebMid)"
                opacity={0.55}
              />
              <path
                className="pg-celeb-core"
                d="M16 12.3C16 12.3 21.1 16.1 21.1 21.1C21.1 24.9 18.9 27.5 16 27.5C13.1 27.5 10.9 24.9 10.9 21.1C10.9 16.8 14.2 13.9 16 12.3Z"
                fill="url(#pgCelebInner)"
              />
              <path
                d="M12.2 19.8C12.2 17.6 13.5 15.6 14.8 14.4"
                fill="none"
                stroke="#fef9c3"
                strokeWidth="0.9"
                strokeLinecap="round"
                opacity={0.75}
              />
              <g fill="none" stroke="#1c1917" strokeLinecap="round" strokeLinejoin="round">
                <path d="M10.7 17.2L13.9 18.6" strokeWidth="1.5" />
                <path d="M21.3 17.2L18.1 18.6" strokeWidth="1.5" />
                <circle cx="12.3" cy="20.9" r="1.1" fill="#1c1917" stroke="none" />
                <circle cx="19.7" cy="20.9" r="1.1" fill="#1c1917" stroke="none" />
                <circle cx="11.95" cy="20.55" r="0.32" fill="#fef9c3" stroke="none" />
                <circle cx="19.35" cy="20.55" r="0.32" fill="#fef9c3" stroke="none" />
                <path d="M13.1 24.1Q16 26.5 18.9 24.1" strokeWidth="1.45" />
              </g>
            </svg>
          </div>
        </div>

        {/* Suspenseful slow number reveal + elastic settle bounce */}
        <div
          className={`mt-1 text-6xl sm:text-7xl font-bold tracking-tight text-white tabular-nums transition-all ${
            numberSettled ? "pg-celeb-num-bounce" : ""
          } ${
            showNumber
              ? "opacity-100 translate-y-0 duration-400"
              : "opacity-0 translate-y-4 duration-200"
          }`}
        >
          <span>{displayNumber}</span>
        </div>

        {/* Crisp micro-label so the number is unmistakably clear while staying minimal */}
        <span
          className={`mt-1.5 text-[11px] font-semibold uppercase tracking-[0.18em] text-amber-300/95 transition-all ${
            showNumber
              ? "opacity-100 translate-y-0 duration-500"
              : "opacity-0 translate-y-2 duration-200"
          }`}
        >
          Exam Attendance Streak
        </span>

        {/* One short encouraging line */}
        <p
          className={`mt-2.5 text-center text-sm sm:text-base font-medium text-white/90 max-w-xs transition-all ${
            showCopy
              ? "opacity-100 translate-y-0 duration-600"
              : "opacity-0 translate-y-2 duration-200"
          }`}
        >
          {getMilestoneMessage(streak)}
        </p>

        <span
          className={`mt-7 text-xs font-medium tracking-wide text-white/80 transition-opacity duration-500 ${
            showCopy ? "pg-celeb-hint opacity-100" : "opacity-0"
          }`}
        >
          Tap anywhere to continue
        </span>
      </div>
    </div>,
    document.body
  );
}
