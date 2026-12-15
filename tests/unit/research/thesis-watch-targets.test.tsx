import { cleanup, render, screen, within } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { ThesisWatchPanel } from '@/components/research/ThesisWatchPanel';

const originalMatchMedia = Object.getOwnPropertyDescriptor(window, 'matchMedia');
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  if (originalMatchMedia) Object.defineProperty(window, 'matchMedia', originalMatchMedia);
  else Reflect.deleteProperty(window, 'matchMedia');
});

it('FICHA-10: fuente y decisiones del hito tienen objetivos táctiles de 44 px', async () => {
  Object.defineProperty(window, 'matchMedia', {
    configurable: true,
    value: vi.fn(() => ({ matches: false, addEventListener() {}, removeEventListener() {} })),
  });
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue({ ok: true, json: async () => ({
    enabled: true, thesis_version: 3, pending_change: false,
    items: [], note: null, position: null, events: [{
      id: 7, kind: 'lanzamiento', label: 'Lanzamiento de prueba', relation: 'actualiza',
      assumption: null, quote: 'Cita sintética de la fuente.', source_url: 'https://example.invalid/source',
      observed_date: null, state_before: 'en_plazo', state_after: 'confirmado', decision: null,
    }],
  }) }));
  render(<ThesisWatchPanel ticker="FIXTURE" />);
  const event = (await screen.findByText(/Lanzamiento de prueba/)).closest('li')!;
  const source = within(event).getByRole('link', { name: 'Abrir la fuente' });
  expect(source).toHaveAttribute('href', 'https://example.invalid/source');
  const actions = within(event).getAllByRole('button');
  expect(actions.map(button => button.textContent)).toEqual(['Mantener tesis', 'Actualizar (borrador v4)', 'Descartar']);
  for (const el of [source, ...actions]) expect(el).toHaveClass('min-h-11', 'min-w-11');
});
