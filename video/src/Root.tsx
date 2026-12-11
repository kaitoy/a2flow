/** Registers one composition per locale. */
import type React from 'react';
import { Composition } from 'remotion';
import { Promo } from './Promo.tsx';
import { FPS, TOTAL_FRAMES } from './timeline.ts';

/** `Promo-en` and `Promo-ja`, both 1920×1080 at `FPS`. */
export const Root: React.FC = () => (
  <>
    {(['en', 'ja'] as const).map((locale) => (
      <Composition
        key={locale}
        id={`Promo-${locale}`}
        component={Promo}
        width={1920}
        height={1080}
        fps={FPS}
        durationInFrames={TOTAL_FRAMES}
        defaultProps={{ locale }}
      />
    ))}
  </>
);
