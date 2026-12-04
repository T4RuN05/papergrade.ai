import React from "react";
import { Composition } from "remotion";
import { PaperGradeDemo } from "./PaperGradeDemo";
import { FPS, HEIGHT, TOTAL_FRAMES, WIDTH } from "./timeline";

export const RemotionRoot: React.FC = () => (
  <Composition
    id="PaperGradeDemo"
    component={PaperGradeDemo}
    durationInFrames={TOTAL_FRAMES}
    fps={FPS}
    width={WIDTH}
    height={HEIGHT}
  />
);
