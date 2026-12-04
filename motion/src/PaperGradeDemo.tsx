import React from "react";
import { AbsoluteFill, Sequence } from "remotion";
import { SCENES } from "./timeline";
import { theme } from "./theme";
import { Scene1Problem } from "./scenes/Scene1Problem";
import { Scene2Workspace } from "./scenes/Scene2Workspace";
import { Scene3Build } from "./scenes/Scene3Build";
import { Scene4Submit } from "./scenes/Scene4Submit";
import { Scene5Grade } from "./scenes/Scene5Grade";
import { Scene6Appeal } from "./scenes/Scene6Appeal";
import { Scene7Publish } from "./scenes/Scene7Publish";
import { Scene8Keep } from "./scenes/Scene8Keep";

const BY_ID = {
  problem: Scene1Problem,
  workspace: Scene2Workspace,
  build: Scene3Build,
  submit: Scene4Submit,
  grade: Scene5Grade,
  appeal: Scene6Appeal,
  publish: Scene7Publish,
  keep: Scene8Keep,
} as const;

export const PaperGradeDemo: React.FC = () => {
  return (
    <AbsoluteFill style={{ background: theme.canvas }}>
      {SCENES.map((scene) => {
        const Scene = BY_ID[scene.id];
        return (
          <Sequence key={scene.id} from={scene.from} durationInFrames={scene.durationInFrames} name={scene.label}>
            <Scene />
          </Sequence>
        );
      })}
    </AbsoluteFill>
  );
};
