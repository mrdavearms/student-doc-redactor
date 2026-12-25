import { describe, it, expect } from 'vitest';
import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';

const css = readFileSync(fileURLToPath(new URL('../../src/index.css', import.meta.url)), 'utf8');
const tokens = new Map(
  [...css.matchAll(/--color-([a-z0-9-]+):\s*(#[0-9a-fA-F]{6});/g)].map((m) => [m[1], m[2]]),
);

function hex(name: string): string {
  const value = tokens.get(name);
  if (!value) throw new Error(`No colour token --color-${name} in index.css`);
  return value;
}

// WCAG 2.x relative luminance and contrast ratio.
function luminance(colour: string): number {
  const [r, g, b] = [1, 3, 5].map((i) => {
    const c = parseInt(colour.slice(i, i + 2), 16) / 255;
    return c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
  });
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}

function ratio(a: string, b: string): number {
  const [hi, lo] = [luminance(a), luminance(b)].sort((x, y) => y - x);
  return (hi + 0.05) / (lo + 0.05);
}

const pairs = (fg: string[], bg: string[]) => fg.flatMap((f) => bg.map((b) => [f, b] as const));
const WHITE = '#FFFFFF';

describe('design token contrast (WCAG AA)', () => {
  it('computes the reference ratio for black on white', () => {
    expect(ratio('#000000', WHITE)).toBeCloseTo(21, 5);
  });

  it('matches the palette in the plan', () => {
    expect(hex('paper')).toBe('#F7F5F0');
    expect(hex('accent')).toBe('#14666B');
    expect(hex('navy')).toBe('#1B2747');
  });

  it.each([
    ...pairs(['ink', 'muted', 'accent', 'accent-strong', 'success', 'warning', 'danger'], ['paper', 'surface']),
    ...pairs(['ink', 'muted'], ['success-tint', 'warning-tint', 'danger-tint']),
    ['success', 'success-tint'] as const,
    ['warning', 'warning-tint'] as const,
    ['danger', 'danger-tint'] as const,
    ['ink', 'highlight'] as const,
    ['navy-muted', 'navy'] as const,
  ])('text %s on %s is at least 4.5:1', (fg, bg) => {
    expect(ratio(hex(fg), hex(bg))).toBeGreaterThanOrEqual(4.5);
  });

  it.each(['accent', 'accent-strong', 'danger', 'success', 'navy'])('white on %s is at least 4.5:1', (bg) => {
    expect(ratio(WHITE, hex(bg))).toBeGreaterThanOrEqual(4.5);
  });

  it.each(['paper', 'surface'])('control borders on %s are at least 3:1', (bg) => {
    expect(ratio(hex('control-line'), hex(bg))).toBeGreaterThanOrEqual(3);
  });

  // The old ramp that unmigrated pages still use.
  it.each(['500', '600', '700', '800', '900'])('white on primary-%s is at least 4.5:1', (shade) => {
    expect(ratio(WHITE, hex(`primary-${shade}`))).toBeGreaterThanOrEqual(4.5);
  });

  it.each(pairs(['primary-500', 'primary-600', 'primary-700', 'primary-800'], ['paper', 'surface', 'primary-50']))(
    'old-ramp text %s on %s is at least 4.5:1',
    (fg, bg) => {
      expect(ratio(hex(fg), hex(bg))).toBeGreaterThanOrEqual(4.5);
    },
  );
});
