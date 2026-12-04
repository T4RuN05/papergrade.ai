/**
 * PaperGrade motion design tokens.
 * Mirrors frontend/src/app/globals.css (Notion Light Warm Paper Theme) so the
 * video is the same product the app already is. No color is invented here.
 */

export const theme = {
  // Surfaces
  canvas: "#F6F5F4", // warm paper canvas
  surface: "#FFFFFF", // card surface
  elevated: "#FFFFFF",
  hairline: "#E6E6E6",
  hairlineSubtle: "#F0F0F0",

  // Ink
  ink: "#000000",
  inkSecondary: "#31302E",
  inkMuted: "#615D59",
  inkFaint: "#A39E98",

  // Accents — one action per screen
  primary: "#0075DE",
  primaryActive: "#005BAB",
  success: "#1AAE39",
  warning: "#DD5B00",
  danger: "#D94A3A",
  highlight: "#FFE8A3",

  // Structure
  grid: "rgba(0,0,0,0.035)",
  shadowCard: "0 1px 3px rgba(0,0,0,0.04), 0 4px 16px rgba(0,0,0,0.04)",
  shadowModal: "0 23px 52px rgba(0,0,0,0.05), 0 8px 18px rgba(0,0,0,0.03)",
} as const;

export const radius = {
  card: 8,
  input: 6,
  chip: 4,
  pill: 999,
} as const;

export const space = (n: number) => n * 8;

/** Motion constants — see ONBOARDING_MOTION_REFERENCE.md §7 */
export const motion = {
  enterMs: 200,
  staggerMs: 50,
  cameraMs: 800,
  countFrames: 15,
  holdMs: 900,
  easeOut: [0.22, 1, 0.36, 1] as const,
  easeInOut: [0.4, 0, 0.2, 1] as const,
} as const;
