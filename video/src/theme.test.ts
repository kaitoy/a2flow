/** Checks the font stacks: Latin text is always set in Archivo, Japanese falls through to Noto Sans JP. */
import assert from 'node:assert/strict';
import { test } from 'node:test';
import { fontFamily } from './theme.ts';

test('Archivo leads both stacks so Latin text matches across locales', () => {
  assert.match(fontFamily('en'), /^Archivo,/);
  assert.match(fontFamily('ja'), /^Archivo, Noto Sans JP,/);
});
