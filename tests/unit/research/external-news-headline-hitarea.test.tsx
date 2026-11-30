import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import { ExternalNewsHeadline } from '@/components/research/ExternalNewsHeadline';
import { LocaleProvider } from '@/lib/i18n/client';

// Guarda de la auditoría 375px (30-nov-2026): el titular externo era un
// inline fragmentado (medido 247,28x40 en dos líneas en /inicio) y ni eso ni
// inline-flex valen para un titular multilínea. Patrón del auditor: <a>
// exterior block min-h-11 y span interior con el line-clamp; el div exterior
// conserva tipografía y márgenes. Medido por el auditor en fixture: titular
// corto 44px, 3 líneas 72px, >3 líneas 72px con ellipsis, clamp intacto.
const fetchMock = vi.fn(async () => new Response(JSON.stringify({ status: 'translated', text: 'Titular traducido' }), { status: 200 }));

beforeEach(() => {
  fetchMock.mockClear();
  vi.stubGlobal('fetch', fetchMock);
  vi.stubGlobal('IntersectionObserver', class {
    constructor(private cb: (entries: Array<{ isIntersecting: boolean }>) => void) {}
    observe() { this.cb([{ isIntersecting: true }]); }
    disconnect() {}
  });
});
afterEach(() => { vi.unstubAllGlobals(); });

const URL = 'https://example.com/news/1';

describe('ExternalNewsHeadline: una sola caja enlazable de al menos 44px', () => {
  it('con url: anchor block min-h-11, clamp en el span interior, div exterior conserva tipografía y márgenes', () => {
    render(
      <LocaleProvider locale="en">
        <ExternalNewsHeadline headline="Short external headline" url={URL} className="mt-1 text-sm leading-6 text-gray-400 line-clamp-3 break-words" />
      </LocaleProvider>,
    );
    const a = screen.getByRole('link', { name: 'Short external headline' });
    expect(a).toHaveClass('block', 'min-h-11');
    expect(a.className).not.toContain('line-clamp');
    const span = a.querySelector('span');
    expect(span).toHaveClass('line-clamp-3', 'break-words');
    const outer = a.parentElement as HTMLElement;
    expect(outer.className).not.toContain('line-clamp');
    expect(outer).toHaveClass('mt-1', 'text-sm', 'leading-6', 'text-gray-400');
  });

  it('sin url: texto con clamp y sin anchor', () => {
    render(
      <LocaleProvider locale="en">
        <ExternalNewsHeadline headline="Plain external headline" className="mt-1 text-sm line-clamp-3" />
      </LocaleProvider>,
    );
    expect(screen.queryByRole('link')).toBeNull();
    expect(screen.getByText('Plain external headline')).toHaveClass('line-clamp-3');
  });

  it('sin clamp en la clase entrante no lo inventa (otros llamadores sin clamp)', () => {
    render(
      <LocaleProvider locale="en">
        <ExternalNewsHeadline headline="No clamp headline" url={URL} className="mt-1 text-sm text-gray-300" />
      </LocaleProvider>,
    );
    const a = screen.getByRole('link', { name: 'No clamp headline' });
    expect(a).toHaveClass('block', 'min-h-11');
    expect(a.parentElement!.className).not.toContain('line-clamp');
    expect(a.querySelector('span')!.className).not.toContain('line-clamp');
  });

  it('el enlace del original expandido también es block min-h-11 (no queda otro inline)', async () => {
    render(
      <LocaleProvider locale="es">
        <ExternalNewsHeadline headline="Acme Wins Major NASA Contract For Lunar Satellites" url={URL} className="mt-1 text-sm line-clamp-3 break-words" />
      </LocaleProvider>,
    );
    await screen.findByText('Titular traducido');
    const original = screen.getByRole('link', { name: 'Acme Wins Major NASA Contract For Lunar Satellites' });
    expect(original).toHaveClass('block', 'min-h-11');
    const translated = screen.getByRole('link', { name: 'Titular traducido' });
    expect(translated).toHaveClass('block', 'min-h-11');
  });
});
