import React from "react";
import { Composition, registerRoot } from "remotion";
import { KidsCartoon, KidsCartoonProps } from "./KidsCartoon";

const defaultProps: KidsCartoonProps = {
  width: 1080,
  height: 1920,
  fps: 30,
  scenes: [],
  words: [],
};

const RemotionRoot: React.FC = () => {
  return (
    <Composition
      id="KidsCartoon"
      component={KidsCartoon}
      durationInFrames={30 * 45}
      fps={30}
      width={1080}
      height={1920}
      defaultProps={defaultProps}
      calculateMetadata={({ props }) => {
        const totalSec = props.scenes.reduce((sum, s) => sum + (s.durationSec || 5), 0) || 45;
        return {
          width: props.width || 1080,
          height: props.height || 1920,
          fps: props.fps || 30,
          durationInFrames: Math.max(30, Math.ceil(totalSec * (props.fps || 30))),
        };
      }}
    />
  );
};

registerRoot(RemotionRoot);
