/** The caption band over the screenshot scenes. */
import type React from 'react';
import { interpolate, spring, useCurrentFrame, useVideoConfig } from 'remotion';
import type { Locale } from '../copy.ts';
import { COLORS, fontFamily } from '../theme.ts';

/** `text` (lines split at `\n`) in a dark glass band near the bottom edge, sliding up as the scene starts. */
export const Caption: React.FC<{ locale: Locale; text: string }> = ({ locale, text }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const t = spring({ frame: frame - 6, fps, config: { damping: 18 } });
  return (
    <div style={{ position: 'absolute', left: 0, right: 0, bottom: 72, display: 'flex', justifyContent: 'center' }}>
      <div
        style={{
          maxWidth: 1600,
          transform: `translateY(${interpolate(t, [0, 1], [60, 0])}px)`,
          opacity: t,
          padding: '22px 44px',
          borderRadius: 28,
          background: 'oklch(0.165 0.02 225 / 0.82)',
          border: `2px solid ${COLORS.accent}`,
          backdropFilter: 'blur(12px)',
          fontFamily: fontFamily(locale),
          fontWeight: 700,
          fontSize: locale === 'ja' ? 54 : 58,
          lineHeight: 1.3,
          letterSpacing: '-0.01em',
          color: COLORS.onSurface,
          textAlign: 'center',
          whiteSpace: 'pre-line',
          wordBreak: 'keep-all',
          overflowWrap: 'anywhere',
        }}
      >
        {text}
      </div>
    </div>
  );
};
