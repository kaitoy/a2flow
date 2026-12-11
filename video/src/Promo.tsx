/** The whole promo video: its scenes laid end to end. */
import type React from 'react';
import { AbsoluteFill, Sequence } from 'remotion';
import { COPY, type Locale } from './copy.ts';
import { Backdrop } from './scenes/Backdrop.tsx';
import { Cta } from './scenes/Cta.tsx';
import { Hook } from './scenes/Hook.tsx';
import { COLORS, fontFamily } from './theme.ts';
import { SCENES, type SceneId } from './timeline.ts';

/** Placeholder for a screenshot scene that has not been built yet: its caption on the backdrop. */
const Pending: React.FC<{ locale: Locale; id: 'design' | 'run' | 'approve' }> = ({ locale, id }) => (
  <Backdrop>
    <AbsoluteFill style={{ alignItems: 'center', justifyContent: 'center', fontFamily: fontFamily(locale), fontSize: 64, color: COLORS.onSurface }}>
      {COPY[locale][id]}
    </AbsoluteFill>
  </Backdrop>
);

function scene(id: SceneId, locale: Locale): React.ReactNode {
  if (id === 'hook') return <Hook locale={locale} />;
  if (id === 'cta') return <Cta locale={locale} />;
  return <Pending locale={locale} id={id} />;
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
            {scene(id, locale)}
          </Sequence>
        );
      })}
    </AbsoluteFill>
  );
};
