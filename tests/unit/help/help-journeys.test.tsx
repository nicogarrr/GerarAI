import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import HelpTabs from '@/components/help/HelpTabs';
import { LocaleProvider } from '@/lib/i18n/client';
import { HELP_JOURNEYS, helpMatches, journeyKeys } from '@/lib/help/journeys';
import { createTranslator } from '@/lib/i18n/translate';

describe('recorridos de ayuda', () => {
  it('los 9 recorridos tienen textos es/en y destino interno', () => {
    expect(HELP_JOURNEYS).toHaveLength(9);
    for (const locale of ['es', 'en'] as const) {
      const t = createTranslator(locale);
      for (const journey of HELP_JOURNEYS) {
        expect(journey.href.startsWith('/')).toBe(true);
        for (const key of Object.values(journeyKeys(journey.id))) {
          expect(t(key), `${locale}:${key}`).not.toContain('help.journeys');
          expect(t(key).length).toBeGreaterThan(3);
        }
      }
    }
  });
  it('busca sin acentos y por sinónimos', () => {
    expect(helpMatches('fiscalidad', 'Fiscalidad española')).toBe(true);
    expect(helpMatches('720', 'modelo 720 hacienda')).toBe(true);
    expect(helpMatches('importar extracto', 'importar cartera')).toBe(false);
    expect(helpMatches('', 'lo que sea')).toBe(true);
  });
  it('el buscador filtra recorridos y glosario; sin resultados enseña el siguiente paso', () => {
    render(<LocaleProvider locale="es"><HelpTabs /></LocaleProvider>);
    const input = screen.getByLabelText('Buscar en la ayuda');
    fireEvent.change(input, { target: { value: 'modelo 720' } });
    expect(screen.getByRole('heading', { name: 'Fiscalidad española' })).toBeInTheDocument();
    expect(screen.queryByRole('heading', { name: 'Importar tu cartera' })).not.toBeInTheDocument();
    fireEvent.change(input, { target: { value: 'wacc' } });
    expect(screen.getByText(/coste medio ponderado/i)).toBeInTheDocument();
    fireEvent.change(input, { target: { value: 'zzzqqq' } });
    expect(screen.getByText(/Sin resultados/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Limpiar búsqueda' }));
    expect(screen.getByRole('heading', { name: 'Importar tu cartera' })).toBeInTheDocument();
  });
  it('junto al tour, la vuelta atrás de «Primeros pasos» enlaza a Inicio', () => {
    render(<LocaleProvider locale="es"><HelpTabs /></LocaleProvider>);
    expect(screen.getByRole('link', { name: 'Repetir el tour de primera vez' })).toHaveAttribute('href', '/inicio?tour=1');
    expect(screen.getByRole('link', { name: 'Volver a ver «Primeros pasos» en Inicio' }))
      .toHaveAttribute('href', '/inicio?primeros-pasos=1');
  });
  it('cada recorrido enlaza a su pantalla real', () => {
    render(<LocaleProvider locale="es"><HelpTabs /></LocaleProvider>);
    expect(screen.getByRole('link', { name: 'Ir a Cartera' })).toHaveAttribute('href', '/portfolio');
    expect(screen.getByRole('link', { name: 'Abrir What-If' })).toHaveAttribute('href', '/portfolio/what-if');
    expect(screen.getByRole('link', { name: 'Abrir el Cerebro' })).toHaveAttribute('href', '/research/assistant');
  });
});
