/** The A2Flow mark and wordmark. */
import type React from 'react';
import { Img, staticFile } from 'remotion';
import { COLORS } from '../theme.ts';

/** The logo mark followed by the "A2Flow" wordmark, `size` px tall. */
export const Logo: React.FC<{ size: number; font: string }> = ({ size, font }) => (
  <div style={{ display: 'flex', alignItems: 'center', gap: size * 0.3 }}>
    <Img src={staticFile('logo-dark.svg')} style={{ width: size, height: size }} />
    <span style={{ fontFamily: font, fontWeight: 700, fontSize: size * 0.8, color: COLORS.onSurface, letterSpacing: '-0.02em' }}>
      A2Flow
    </span>
  </div>
);
