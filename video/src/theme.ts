/** Colors and fonts of the promo, taken from the dark theme in DESIGN.md. */
import { loadFont as loadArchivo } from '@remotion/google-fonts/Archivo';
import { loadFont as loadNotoSansJP } from '@remotion/google-fonts/NotoSansJP';
import type { Locale } from './copy.ts';

/** DESIGN.md dark-theme tokens the promo uses. */
export const COLORS = {
  surface: 'oklch(0.165 0.02 225)',
  onSurface: 'oklch(0.93 0.01 215)',
  onSurfaceVariant: 'oklch(0.72 0.02 220)',
  accent: 'oklch(0.86 0.15 172)',
  aurora1: 'oklch(0.62 0.12 178 / 0.2)',
  aurora2: 'oklch(0.55 0.09 225 / 0.22)',
} as const;

const archivo = loadArchivo('normal', { weights: ['500', '600', '700'], subsets: ['latin'] }).fontFamily;
const notoSansJP = loadNotoSansJP('normal', { weights: ['500', '700'] }).fontFamily;

/**
 * The CSS font stack for a locale: Archivo for Latin text in both, with Noto Sans JP
 * after it for Japanese. Archivo is loaded with its Latin subset only, so kana and kanji
 * fall through to Noto Sans JP instead of a system serif.
 */
export function fontFamily(locale: Locale): string {
  return locale === 'ja' ? `${archivo}, ${notoSansJP}, sans-serif` : `${archivo}, sans-serif`;
}
