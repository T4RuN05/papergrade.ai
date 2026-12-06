export type SceneId =
  | "hook"
  | "rubric"
  | "submit"
  | "grade"
  | "appeal"
  | "publish";

export interface Scene {
  id: SceneId;
  label: string;
  /** inclusive start frame */
  from: number;
  /** length in frames */
  durationInFrames: number;
}

export const FPS = 30;
export const WIDTH = 1920;
export const HEIGHT = 1080;
export const TOTAL_FRAMES = 1080; // 36.0s

const s = (seconds: number) => Math.round(seconds * FPS);

export const SCENES: Scene[] = [
  { id: "hook", label: "48 handwritten scripts. One locked rubric.", from: 0, durationInFrames: s(3.5) },
  { id: "rubric", label: "Rubric first. Zero guesswork.", from: s(3.5), durationInFrames: s(5.5) },
  { id: "submit", label: "30-minute window. Zero server rush.", from: s(9.0), durationInFrames: s(5.5) },
  { id: "grade", label: "Graded overnight. Step by step.", from: s(14.5), durationInFrames: s(7.0) },
  { id: "appeal", label: "Fairness, with an audit trail.", from: s(21.5), durationInFrames: s(7.0) },
  { id: "publish", label: "Published to every student.", from: s(28.5), durationInFrames: s(7.5) },
];
