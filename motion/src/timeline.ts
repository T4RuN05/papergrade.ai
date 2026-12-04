export type SceneId =
  | "problem"
  | "workspace"
  | "build"
  | "submit"
  | "grade"
  | "appeal"
  | "publish"
  | "keep";

export interface Scene {
  id: SceneId;
  label: string;
  /** inclusive start frame */
  from: number;
  /** length in frames */
  durationInFrames: number;
  role: "ADMIN" | "STUDENT" | "FACULTY" | null;
}

export const FPS = 30;
export const WIDTH = 1920;
export const HEIGHT = 1080;
export const TOTAL_FRAMES = 1425; // 47.5s

const s = (seconds: number) => Math.round(seconds * FPS);

export const SCENES: Scene[] = [
  { id: "problem", label: "The weekend problem", from: 0, durationInFrames: s(4.5), role: null },
  { id: "workspace", label: "The workspace", from: s(4.5), durationInFrames: s(5), role: "ADMIN" },
  { id: "build", label: "Build once", from: s(9.5), durationInFrames: s(6.5), role: "ADMIN" },
  { id: "submit", label: "Students submit", from: s(16), durationInFrames: s(7), role: "STUDENT" },
  { id: "grade", label: "Parallel grading", from: s(23), durationInFrames: s(8), role: "ADMIN" },
  { id: "appeal", label: "Appeal with proof", from: s(30.5), durationInFrames: s(6), role: "FACULTY" },
  { id: "publish", label: "Publish", from: s(36.5), durationInFrames: s(5.5), role: "ADMIN" },
  { id: "keep", label: "Keep forever", from: s(42), durationInFrames: s(5.5), role: "STUDENT" },
];
