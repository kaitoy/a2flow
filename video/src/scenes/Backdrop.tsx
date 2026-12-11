/** The dark aurora background shared by the hook and CTA scenes. */
import type React from 'react';
import { AbsoluteFill, interpolate, useCurrentFrame } from 'remotion';
import { COLORS } from '../theme.ts';

/** A full-frame dark surface with two slowly drifting aurora glows behind `children`. */
export const Backdrop: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const drift = interpolate(useCurrentFrame(), [0, 180], [0, 60]);
  return (
    <AbsoluteFill
      style={{
        backgroundColor: COLORS.surface,
        backgroundImage: `radial-gradient(900px 600px at ${25 + drift / 10}% 20%, ${COLORS.aurora1}, transparent 70%), radial-gradient(1000px 700px at ${80 - drift / 10}% 85%, ${COLORS.aurora2}, transparent 70%)`,
      }}
    >
      {children}
    </AbsoluteFill>
  );
};
