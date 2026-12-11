/** Opening scene: the logo and the landing page's headline. */
import type React from 'react';
import { AbsoluteFill, interpolate, spring, useCurrentFrame, useVideoConfig } from 'remotion';
import { COPY, type Locale } from '../copy.ts';
import { COLORS, fontFamily } from '../theme.ts';
import { Backdrop } from './Backdrop.tsx';
import { Logo } from './Logo.tsx';

/** The logo springs in, then the headline rises, its accent phrase arriving last in the accent color. */
export const Hook: React.FC<{ locale: Locale }> = ({ locale }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const { hook, hookAccent } = COPY[locale];
  const at = hook.indexOf(hookAccent);
  const font = fontFamily(locale);
  const logoIn = spring({ frame, fps, config: { damping: 14 } });
  const headIn = spring({ frame: frame - 12, fps, config: { damping: 18 } });
  const accentIn = spring({ frame: frame - 32, fps, config: { damping: 12 } });
  return (
    <Backdrop>
      <AbsoluteFill style={{ alignItems: 'center', justifyContent: 'center', gap: 56, flexDirection: 'column' }}>
        <div style={{ opacity: logoIn, transform: `scale(${interpolate(logoIn, [0, 1], [0.8, 1])})` }}>
          <Logo size={72} font={font} />
        </div>
        <h1
          style={{
            margin: 0,
            maxWidth: 1600,
            textAlign: 'center',
            fontFamily: font,
            fontWeight: 700,
            fontSize: locale === 'ja' ? 92 : 104,
            lineHeight: 1.15,
            letterSpacing: '-0.02em',
            color: COLORS.onSurface,
            wordBreak: 'keep-all',
            opacity: headIn,
            transform: `translateY(${interpolate(headIn, [0, 1], [40, 0])}px)`,
          }}
        >
          {hook.slice(0, at)}
          <span
            style={{
              display: 'inline-block',
              color: COLORS.accent,
              opacity: accentIn,
              transform: `scale(${interpolate(accentIn, [0, 1], [0.85, 1])})`,
            }}
          >
            {hookAccent}
          </span>
          {hook.slice(at + hookAccent.length)}
        </h1>
      </AbsoluteFill>
    </Backdrop>
  );
};
