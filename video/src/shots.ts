/** Which screenshots each screen scene shows, and where the camera starts and ends on each. */
import type { Locale } from './copy.ts';

/** A rectangle in screenshot pixels (the 3200×1800 image, not CSS pixels). */
export type Rect = { x: number; y: number; w: number; h: number };

/** One screenshot in a scene: the camera eases from `from` to `to`, then `highlight` is outlined. */
export type ShotSpec = { file: string; from: Rect; to: Rect; highlight?: Rect };

/** The scenes built from screenshots. */
export type ScreenScene = 'design' | 'run' | 'approve';

/** Size of every screenshot: 1600×900 CSS pixels captured at device scale 2. */
export const IMAGE = { w: 3200, h: 1800 } as const;

const FULL: Rect = { x: 0, y: 0, w: IMAGE.w, h: IMAGE.h };

/** A 16:9 rect `w` wide centred on (cx, cy), pushed back inside the image where it would overflow. */
function frame(cx: number, cy: number, w: number): Rect {
  const h = (w * 9) / 16;
  return {
    x: Math.min(Math.max(cx - w / 2, 0), IMAGE.w - w),
    y: Math.min(Math.max(cy - h / 2, 0), IMAGE.h - h),
    w,
    h,
  };
}

/**
 * A 16:9 rect `w` wide centred on `cx` that puts `highlight` about 40% down the frame,
 * well above the caption band in the bottom quarter.
 */
function aim(highlight: Rect, cx: number, w: number): Rect {
  const h = (w * 9) / 16;
  return frame(cx, highlight.y + highlight.h / 2 + h * 0.12, w);
}

const SKILL_ROW: Rect = { x: 753, y: 475, w: 2171, h: 112 };
const PROMPT: Rect = { x: 1136, y: 797, w: 922, h: 286 };
const TITLES: Rect = { x: 882, y: 589, w: 379, h: 828 };
const AUTHORIZES: Rect = { x: 1156, y: 806, w: 494, h: 106 };

const EN_TYPE: Rect = { x: 1122, y: 924, w: 1259, h: 80 };
const JA_TYPE: Rect = { x: 1122, y: 651, w: 1259, h: 83 };
const EN_APPROVE: Rect = { x: 1156, y: 1314, w: 219, h: 75 };
const JA_APPROVE: Rect = { x: 1156, y: 1314, w: 173, h: 75 };

const design: ShotSpec[] = [
  { file: 'skills.jpg', from: FULL, to: aim(SKILL_ROW, 1830, 2400), highlight: SKILL_ROW },
  { file: 'generate.jpg', from: frame(1600, 900, 3000), to: aim(PROMPT, 1597, 2200), highlight: PROMPT },
  { file: 'templates.jpg', from: FULL, to: aim(TITLES, 1838, 2400), highlight: TITLES },
];

/** Shots per locale and scene. The two locales' screenshots differ in layout, so the run scene's rects differ too. */
export const SHOTS: Record<Locale, Record<ScreenScene, ShotSpec[]>> = {
  en: {
    design,
    run: [{ file: 'form.jpg', from: FULL, to: aim(EN_TYPE, 1752, 2200), highlight: EN_TYPE }],
    approve: [
      { file: 'approval.jpg', from: frame(1752, 1000, 2600), to: aim(AUTHORIZES, 1752, 2000), highlight: AUTHORIZES },
      { file: 'approve.jpg', from: frame(1752, 1100, 2400), to: aim(EN_APPROVE, 1752, 2000), highlight: EN_APPROVE },
    ],
  },
  ja: {
    design,
    run: [{ file: 'form.jpg', from: FULL, to: aim(JA_TYPE, 1752, 2200), highlight: JA_TYPE }],
    approve: [
      { file: 'approval.jpg', from: frame(1752, 960, 2600), to: aim(AUTHORIZES, 1752, 2000), highlight: AUTHORIZES },
      { file: 'approve.jpg', from: frame(1752, 1100, 2400), to: aim(JA_APPROVE, 1752, 2000), highlight: JA_APPROVE },
    ],
  },
};
