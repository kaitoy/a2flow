/** One screenshot filmed by a camera that eases from one framing to another. */
import type React from 'react';
import { AbsoluteFill, Easing, Img, interpolate, staticFile, useCurrentFrame } from 'remotion';
import type { Locale } from '../copy.ts';
import { IMAGE, type ShotSpec } from '../shots.ts';
import { COLORS } from '../theme.ts';

/** Output width in pixels; a rect `w` wide is scaled by `OUTPUT_W / w` to fill the frame. */
const OUTPUT_W = 1920;

/**
 * Shows `public/<locale>/<spec.file>` framed on `spec.from`, eases to `spec.to` over the
 * first two thirds of `frames`, then outlines `spec.highlight` in the accent colour.
 */
export const Shot: React.FC<{ locale: Locale; spec: ShotSpec; frames: number }> = ({ locale, spec, frames }) => {
  const frame = useCurrentFrame();
  const settle = Math.round(frames * 0.65);
  const t = interpolate(frame, [0, settle], [0, 1], {
    extrapolateRight: 'clamp',
    easing: Easing.inOut(Easing.cubic),
  });
  const x = interpolate(t, [0, 1], [spec.from.x, spec.to.x]);
  const y = interpolate(t, [0, 1], [spec.from.y, spec.to.y]);
  const w = interpolate(t, [0, 1], [spec.from.w, spec.to.w]);
  const scale = OUTPUT_W / w;
  const glow = interpolate(frame, [settle, settle + 10], [0, 1], { extrapolateLeft: 'clamp', extrapolateRight: 'clamp' });
  const pad = 14;
  return (
    <AbsoluteFill style={{ backgroundColor: COLORS.surface, overflow: 'hidden' }}>
      <div
        style={{
          position: 'absolute',
          width: IMAGE.w,
          height: IMAGE.h,
          transformOrigin: '0 0',
          transform: `scale(${scale}) translate(${-x}px, ${-y}px)`,
        }}
      >
        <Img src={staticFile(`${locale}/${spec.file}`)} style={{ width: IMAGE.w, height: IMAGE.h }} />
        {spec.highlight && (
          <div
            style={{
              position: 'absolute',
              left: spec.highlight.x - pad,
              top: spec.highlight.y - pad,
              width: spec.highlight.w + pad * 2,
              height: spec.highlight.h + pad * 2,
              borderRadius: 18,
              border: `${5 / scale}px solid ${COLORS.accent}`,
              boxShadow: `0 0 ${40 / scale}px ${COLORS.accent}`,
              opacity: glow,
            }}
          />
        )}
      </div>
    </AbsoluteFill>
  );
};
