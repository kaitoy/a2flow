/** Scene order and lengths of the promo video. */

/** Frames per second of every rendering. */
export const FPS = 30;

/** A scene of the promo, in playing order. */
export type SceneId = 'hook' | 'design' | 'run' | 'approve' | 'cta';

/** The scenes in playing order with their length in frames. */
export const SCENES: readonly { id: SceneId; frames: number }[] = [
  { id: 'hook', frames: 90 },
  { id: 'design', frames: 210 },
  { id: 'run', frames: 240 },
  { id: 'approve', frames: 180 },
  { id: 'cta', frames: 180 },
];

/** Length of the whole video in frames. */
export const TOTAL_FRAMES = SCENES.reduce((sum, s) => sum + s.frames, 0);
