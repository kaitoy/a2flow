/** Closing scene: the call to try the public demo. */
import type React from 'react';
import { AbsoluteFill, interpolate, spring, useCurrentFrame, useVideoConfig } from 'remotion';
import { COPY, CTA_URL, type Locale } from '../copy.ts';
import { COLORS, fontFamily } from '../theme.ts';
import { Backdrop } from './Backdrop.tsx';
import { Logo } from './Logo.tsx';

/** Logo, tagline, the demo URL in the accent color, and the small print; everything has settled well before the last second. */
export const Cta: React.FC<{ locale: Locale }> = ({ locale }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const { ctaTagline, ctaNote } = COPY[locale];
  const font = fontFamily(locale);
  const rise = (delay: number) => {
    const t = spring({ frame: frame - delay, fps, config: { damping: 18 } });
    return { opacity: t, transform: `translateY(${interpolate(t, [0, 1], [30, 0])}px)` };
  };
  return (
    <Backdrop>
      <AbsoluteFill style={{ alignItems: 'center', justifyContent: 'center', flexDirection: 'column', gap: 40, fontFamily: font }}>
        <div style={rise(0)}>
          <Logo size={64} font={font} />
        </div>
        <div style={{ ...rise(10), fontSize: 64, fontWeight: 600, color: COLORS.onSurface }}>{ctaTagline}</div>
        <div
          style={{
            ...rise(20),
            fontSize: 96,
            fontWeight: 700,
            letterSpacing: '-0.02em',
            color: COLORS.accent,
            padding: '12px 40px',
            border: `3px solid ${COLORS.accent}`,
            borderRadius: 24,
          }}
        >
          {CTA_URL}
        </div>
        <div style={{ ...rise(30), fontSize: 40, fontWeight: 500, color: COLORS.onSurfaceVariant }}>{ctaNote}</div>
      </AbsoluteFill>
    </Backdrop>
  );
};
