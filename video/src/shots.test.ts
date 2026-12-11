/** Checks every pan/zoom shot: its file exists, its rects keep 16:9 inside the image, and its final framing stays readable. */
import assert from 'node:assert/strict';
import { existsSync } from 'node:fs';
import { test } from 'node:test';
import { IMAGE, SHOTS, type Rect } from './shots.ts';

const locales = ['en', 'ja'] as const;
const scenes = ['design', 'run', 'approve'] as const;
const all = locales.flatMap((locale) => scenes.flatMap((scene) => SHOTS[locale][scene].map((spec) => ({ locale, scene, spec }))));

function assertFrame(rect: Rect, label: string): void {
  assert.ok(Math.abs(rect.w / rect.h - 16 / 9) < 0.01, `${label} is not 16:9`);
  assert.ok(rect.x >= 0 && rect.y >= 0, `${label} starts outside the image`);
  assert.ok(rect.x + rect.w <= IMAGE.w && rect.y + rect.h <= IMAGE.h, `${label} ends outside the image`);
}

test('every shot file exists for its locale', () => {
  for (const { locale, spec } of all) {
    assert.ok(existsSync(new URL(`../public/${locale}/${spec.file}`, import.meta.url)), `${locale}/${spec.file} missing`);
  }
});

test('from and to rects are 16:9 and inside the image', () => {
  for (const { locale, scene, spec } of all) {
    assertFrame(spec.from, `${locale}/${scene}/${spec.file} from`);
    assertFrame(spec.to, `${locale}/${scene}/${spec.file} to`);
  }
});

test('the final framing is zoomed in enough to read on a phone', () => {
  for (const { locale, spec } of all) assert.ok(spec.to.w <= 2400, `${locale}/${spec.file} to.w ${spec.to.w} > 2400`);
});

test('highlights sit inside the image', () => {
  for (const { locale, spec } of all) {
    const h = spec.highlight;
    if (h) assert.ok(h.x >= 0 && h.y >= 0 && h.x + h.w <= IMAGE.w && h.y + h.h <= IMAGE.h, `${locale}/${spec.file} highlight`);
  }
});

test('both locales have the same number of shots per scene', () => {
  for (const scene of scenes) assert.equal(SHOTS.en[scene].length, SHOTS.ja[scene].length, scene);
});
