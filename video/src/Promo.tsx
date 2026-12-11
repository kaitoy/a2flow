/** The whole promo video: its scenes laid end to end. */
import type React from 'react';
import { AbsoluteFill, Sequence } from 'remotion';
import type { Locale } from './copy.ts';
import { Cta } from './scenes/Cta.tsx';
import { Hook } from './scenes/Hook.tsx';
import { Screens } from './scenes/Screens.tsx';
import { SCENES, type SceneId } from './timeline.ts';

function scene(id: SceneId, locale: Locale, frames: number): React.ReactNode {
  if (id === 'hook') return <Hook locale={locale} />;
  if (id === 'cta') return <Cta locale={locale} />;
  return <Screens locale={locale} scene={id} frames={frames} />;
}

/** Plays `SCENES` in order for one locale. */
export const Promo: React.FC<{ locale: Locale }> = ({ locale }) => {
  let from = 0;
  return (
    <AbsoluteFill>
      {SCENES.map(({ id, frames }) => {
        const start = from;
        from += frames;
        return (
          <Sequence key={id} from={start} durationInFrames={frames} name={id}>
            {scene(id, locale, frames)}
          </Sequence>
        );
      })}
    </AbsoluteFill>
  );
};
