/** Checks that the promo's timeline fits X's 30-second budget and that both locales carry the same captions. */
import assert from 'node:assert/strict';
import { test } from 'node:test';
import { COPY } from './copy.ts';
import { FPS, SCENES, TOTAL_FRAMES } from './timeline.ts';

test('total frames is the sum of the scenes and fits in 30 seconds', () => {
  assert.equal(TOTAL_FRAMES, SCENES.reduce((sum, s) => sum + s.frames, 0));
  assert.ok(TOTAL_FRAMES <= 30 * FPS);
});

test('en and ja define the same non-empty captions', () => {
  assert.deepEqual(Object.keys(COPY.en), Object.keys(COPY.ja));
  for (const locale of ['en', 'ja'] as const) {
    for (const value of Object.values(COPY[locale])) {
      assert.ok(typeof value === 'string' && value.length > 0);
    }
  }
});

test('the hook reuses the landing page headline', () => {
  assert.equal(COPY.en.hook, 'The workflow engine is now an agent.');
  assert.equal(COPY.ja.hook, 'ワークフローエンジンは、いまやエージェント。');
  for (const locale of ['en', 'ja'] as const) {
    assert.ok(COPY[locale].hook.includes(COPY[locale].hookAccent));
  }
});

test('screen captions break only where copy.ts says, each line fitting the caption band', () => {
  const max = { en: 42, ja: 26 } as const;
  for (const locale of ['en', 'ja'] as const) {
    for (const key of ['design', 'run', 'approve'] as const) {
      const lines = COPY[locale][key].split('\n');
      assert.equal(lines.length, 2, `${locale}.${key} should be two lines`);
      for (const line of lines) assert.ok(line.length <= max[locale], `${locale}.${key}: "${line}" too long`);
    }
  }
});
