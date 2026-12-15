import { describe, expect, it } from 'vitest';
import { createTranslator } from '@/lib/i18n/translate';
import { brainPageContext } from '@/lib/brain/page-context';

const pageContext = (path: string | null, locale: 'es' | 'en' = 'es') => brainPageContext(path, createTranslator(locale));

/**
 * Auditoría v1.0 (2026-10-27): el cerebro rotulaba las rutas propias de
 * /research (news, sources, assistant) como si fueran tickers ("NEWS",
 * "SOURCES", "ASSISTANT") y pedía al catálogo la ficha de esa "empresa".
 * Y el índice /research y /settings quedaban sin contexto (pastilla vacía).
 */
describe('brainPageContext', () => {
  it('las rutas propias de /research no son tickers', () => {
    for (const [path, label] of [
      ['/research/news', 'Noticias'],
      ['/research/sources', 'Fuentes'],
      ['/research/assistant', 'Asistente'],
    ] as const) {
      const context = pageContext(path);
      expect(context?.label, path).toBe(label);
      expect(context?.ticker, path).toBeNull();
    }
  });

  it('el índice /research y /settings tienen contexto de sección', () => {
    expect(pageContext('/research')).toEqual({ path: '/research', label: 'Investigación', ticker: null });
    expect(pageContext('/settings')).toEqual({ path: '/settings', label: 'Ajustes', ticker: null });
  });

  it('una ficha real sigue resolviendo su ticker', () => {
    expect(pageContext('/research/ASTS')).toEqual({ path: '/research/ASTS', label: 'ASTS', ticker: 'ASTS' });
    expect(pageContext('/research/CGEO.L/filings')?.ticker).toBe('CGEO.L');
    expect(pageContext('/stocks/BRK.B')?.ticker).toBe('BRK.B');
  });

  it('el resto de secciones no cambia', () => {
    expect(pageContext('/inicio')?.label).toBe('Inicio');
    expect(pageContext('/taxes')?.label).toBe('Impuestos');
    expect(pageContext(null)).toBeNull();
  });
});

describe('brainPageContext i18n', () => {
  it('las etiquetas de sección se resuelven en inglés con locale en', () => {
    expect(pageContext('/inicio', 'en')?.label).toBe('Home');
    expect(pageContext('/portfolio', 'en')?.label).toBe('Portfolio');
    expect(pageContext('/watchlist', 'en')?.label).toBe('Watchlist');
    expect(pageContext('/knowledge', 'en')?.label).toBe('Library');
    expect(pageContext('/inversores', 'en')?.label).toBe('Investors');
    expect(pageContext('/temas', 'en')?.label).toBe('Themes');
    expect(pageContext('/propicks', 'en')?.label).toBe('ProPicks');
    expect(pageContext('/calendar', 'en')?.label).toBe('Calendar');
    expect(pageContext('/macro-calendar', 'en')?.label).toBe('Macro calendar');
    expect(pageContext('/screener', 'en')?.label).toBe('Screener');
    expect(pageContext('/discover', 'en')?.label).toBe('Discover');
    expect(pageContext('/cuellos', 'en')?.label).toBe('Bottlenecks');
    expect(pageContext('/alerts', 'en')?.label).toBe('Alerts');
    expect(pageContext('/plan', 'en')?.label).toBe('Plan');
    expect(pageContext('/risk', 'en')?.label).toBe('Risk');
    expect(pageContext('/taxes', 'en')?.label).toBe('Taxes');
    expect(pageContext('/security', 'en')?.label).toBe('Security');
    expect(pageContext('/research', 'en')?.label).toBe('Research');
    expect(pageContext('/settings', 'en')?.label).toBe('Settings');
  });

  it('las rutas reservadas de /research se resuelven en inglés', () => {
    expect(pageContext('/research/news', 'en')?.label).toBe('News');
    expect(pageContext('/research/sources', 'en')?.label).toBe('Sources');
    expect(pageContext('/research/assistant', 'en')?.label).toBe('Assistant');
  });

  it('los tickers no se traducen y ES sigue siendo el locale por defecto', () => {
    expect(pageContext('/research/ASTS', 'en')).toEqual({ path: '/research/ASTS', label: 'ASTS', ticker: 'ASTS' });
    expect(pageContext('/stocks/BRK.B', 'en')?.label).toBe('BRK.B');
    expect(pageContext('/inicio')?.label).toBe('Inicio');
    expect(pageContext('/research/news')?.label).toBe('Noticias');
  });
});
