import React from "react";
import {
  AbsoluteFill,
  Audio,
  Img,
  Sequence,
  interpolate,
  spring,
  useCurrentFrame,
  useVideoConfig,
} from "remotion";

export interface SceneItem {
  index: number;
  narration: string;
  image: string;
  audio: string;
  durationSec: number;
}

export interface WordItem {
  text: string;
  start: number;
  end: number;
}

export interface KidsCartoonProps {
  width: number;
  height: number;
  fps: number;
  scenes: SceneItem[];
  words: WordItem[];
}

const SceneSlide: React.FC<{ scene: SceneItem; durationInFrames: number }> = ({
  scene,
  durationInFrames,
}) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();

  // Playful 3D cartoon Ken Burns + spring pop entrance
  const enterSpring = spring({ frame, fps, config: { damping: 14, stiffness: 120 } });
  const slowZoom = interpolate(frame, [0, durationInFrames], [1.0, 1.14], {
    extrapolateRight: "clamp",
  });
  const scale = scene.index % 2 === 0 ? slowZoom : interpolate(frame, [0, durationInFrames], [1.14, 1.0]);
  const tilt = interpolate(frame, [0, durationInFrames], [-1.2, 1.2]);

  return (
    <AbsoluteFill style={{ backgroundColor: "#1b1464", overflow: "hidden" }}>
      <Img
        src={scene.image}
        style={{
          width: "100%",
          height: "100%",
          objectFit: "cover",
          transform: `scale(${scale * (0.96 + 0.04 * enterSpring)}) rotate(${tilt * 0.25}deg)`,
        }}
      />
      <Audio src={scene.audio} />
    </AbsoluteFill>
  );
};

export const KidsCartoon: React.FC<KidsCartoonProps> = ({ scenes, words }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const currentSec = frame / fps;

  // Group word-pop captions (Ghost Editor-inspired bouncy style)
  const activeChunk = React.useMemo(() => {
    const idx = words.findIndex((w) => currentSec >= w.start && currentSec <= w.end + 0.2);
    if (idx === -1) return "";
    const groupStart = Math.floor(idx / 4) * 4;
    return words
      .slice(groupStart, groupStart + 4)
      .map((w) => w.text)
      .join(" ");
  }, [words, currentSec]);

  let cursor = 0;

  return (
    <AbsoluteFill style={{ backgroundColor: "#111033" }}>
      {scenes.map((scene) => {
        const frames = Math.max(fps, Math.round((scene.durationSec || 5) * fps));
        const startFrame = cursor;
        cursor += frames;
        return (
          <Sequence key={scene.index} from={startFrame} durationInFrames={frames}>
            <SceneSlide scene={scene} durationInFrames={frames} />
          </Sequence>
        );
      })}

      {activeChunk ? (
        <AbsoluteFill
          style={{
            justifyContent: "flex-end",
            alignItems: "center",
            paddingBottom: "14%",
            pointerEvents: "none",
          }}
        >
          <div
            style={{
              fontFamily: "DejaVu Sans, Arial, sans-serif",
              fontWeight: 900,
              fontSize: 58,
              color: "#FFE600",
              textAlign: "center",
              maxWidth: "88%",
              lineHeight: 1.2,
              WebkitTextStroke: "3px #2b1654",
              textShadow: "0 6px 18px rgba(0,0,0,0.65)",
            }}
          >
            {activeChunk}
          </div>
        </AbsoluteFill>
      ) : null}
    </AbsoluteFill>
  );
};
