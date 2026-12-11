/** A scene made of screenshots, played one after another under one caption. */
import type React from 'react';
import { AbsoluteFill, interpolate, Sequence, useCurrentFrame } from 'remotion';
import { Caption } from '../components/Caption.tsx';
import { Shot } from '../components/Shot.tsx';
import { COPY, type Locale } from '../copy.ts';
import { type ScreenScene, SHOTS, type ShotSpec } from '../shots.ts';

/** Frames two neighbouring shots overlap while the later one fades in. */
const FADE = 10;

const FadeIn: React.FC<{ on: boolean; children: React.ReactNode }> = ({ on, children }) => {
  const opacity = interpolate(useCurrentFrame(), [0, FADE], [on ? 0 : 1, 1], { extrapolateRight: 'clamp' });
  return <AbsoluteFill style={{ opacity }}>{children}</AbsoluteFill>;
};

/** Splits `frames` evenly across the scene's shots, cross-fading between them, with the scene's caption on top. */
export const Screens: React.FC<{ locale: Locale; scene: ScreenScene; frames: number }> = ({ locale, scene, frames }) => {
  const shots: ShotSpec[] = SHOTS[locale][scene];
  const per = Math.floor(frames / shots.length);
  return (
    <AbsoluteFill>
      {shots.map((spec, i) => {
        const last = i === shots.length - 1;
        const duration = last ? frames - per * i : per + FADE;
        return (
          <Sequence key={spec.file} from={per * i} durationInFrames={duration} name={spec.file}>
            <FadeIn on={i > 0}>
              <Shot locale={locale} spec={spec} frames={duration} />
            </FadeIn>
          </Sequence>
        );
      })}
      <Caption locale={locale} text={COPY[locale][scene]} />
    </AbsoluteFill>
  );
};
