import { readFileSync } from 'node:fs';
import { describe, expect, it } from 'vitest';

import {
  parseTextSizeChoice,
  resolveTextSize,
  TEXT_SIZES,
  TEXT_SIZE_SCALE,
} from '@/lib/ui/text-size';

describe('tamaño de letra ajustable', () => {
  it('ofrece pequeña, normal, grande y muy grande con escala creciente', () => {
    expect(TEXT_SIZES).toEqual(['pequena', 'normal', 'grande', 'muy-grande']);
    const scales = TEXT_SIZES.map((size) => TEXT_SIZE_SCALE[size]);
    expect(scales).toEqual([...scales].sort((a, b) => a - b));
    expect(TEXT_SIZE_SCALE.pequena).toBeLessThan(100);
    expect(TEXT_SIZE_SCALE['muy-grande']).toBeGreaterThan(100);
  });

  it('la cuenta manda sobre la cookie y sin elección es normal', () => {
    expect(resolveTextSize('grande', 'pequena')).toBe('grande');
    expect(resolveTextSize(null, 'muy-grande')).toBe('muy-grande');
    expect(resolveTextSize(null, null)).toBe('normal');
    expect(parseTextSizeChoice('enorme')).toBeNull();
  });

  it('globals.css escala la raíz en porcentaje, sin píxeles que pisen el zoom', () => {
    const css = readFileSync('app/globals.css', 'utf8');
    for (const size of TEXT_SIZES) {
      expect(css).toContain(`html[data-text-size='${size}']`);
      expect(css).toContain(`font-size: ${TEXT_SIZE_SCALE[size]}%`);
    }
  });

  it('reserva las dos filas de la barra inferior al ampliar el texto en una pantalla estrecha', () => {
    const css = readFileSync('app/globals.css', 'utf8');
    const nav = readFileSync('components/layout/BottomNav.tsx', 'utf8');
    expect(css).toMatch(/@media \(max-width: 389px\)[\s\S]*?html:is\(\[data-text-size='grande'\], \[data-text-size='muy-grande'\]\):has\(nav\[data-bottom-nav\]\) \{\s*--bottom-nav-h: 5\.6rem;/);
    expect(css).toContain('grid-template-rows: repeat(2, minmax(0, 1fr))');
    expect(css).toContain('--bottom-nav-clearance: calc(var(--bottom-nav-h)');
    expect(css).toContain('scroll-padding-bottom: var(--bottom-nav-clearance)');
    expect(nav).toContain('h-[var(--bottom-nav-h)]');
  });

  it('el layout raíz pinta el tamaño guardado y no bloquea el zoom', () => {
    const layout = readFileSync('app/layout.tsx', 'utf8');
    expect(layout).toContain('data-text-size={textSize}');
    expect(layout).toContain('maximumScale: 5');
    expect(layout).not.toContain('userScalable: false');
  });
});
