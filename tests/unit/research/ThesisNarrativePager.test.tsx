import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';

import ThesisNarrativePager from '@/components/research/ThesisNarrativePager';
import type { ReadingSection } from '@/lib/research/thesis-reading-sections';

const sections: ReadingSection[] = [
  { titulo: 'Negocio', parrafos: ['Vende suscripciones. Fuente: https://www.sec.gov/Archives/x.htm.'] },
  { titulo: 'Riesgos', parrafos: ['La deuda vence en 2027.'] },
  { titulo: 'Valoración', parrafos: ['El escenario base descuenta el flujo libre.'] },
];

describe('ThesisNarrativePager (lectura por capítulos en móvil)', () => {
  it('muestra un capítulo por pantalla con índice y navegación ≥44 px', () => {
    render(<ThesisNarrativePager sections={sections} />);
    expect(screen.getByRole('heading', { name: 'Negocio' })).toBeVisible();
    expect(screen.queryByText(/La deuda vence/)).not.toBeInTheDocument();
    const toc = screen.getByRole('combobox', { name: 'Índice de la tesis' });
    expect(toc).toHaveClass('h-11', 'text-base');
    expect(screen.getAllByRole('option').map((option) => option.textContent)).toEqual([
      '1. Negocio',
      '2. Riesgos',
      '3. Valoración',
    ]);
    expect(screen.getByRole('button', { name: 'Sección anterior' })).toBeDisabled();
    fireEvent.click(screen.getByRole('button', { name: 'Sección siguiente' }));
    expect(screen.getByRole('heading', { name: 'Riesgos' })).toBeVisible();
    expect(screen.getByText('2/3')).toBeVisible();
    fireEvent.change(toc, { target: { value: '2' } });
    expect(screen.getByRole('heading', { name: 'Valoración' })).toBeVisible();
    expect(screen.getByRole('button', { name: 'Sección siguiente' })).toBeDisabled();
  });

  it('la cita por afirmación es un chip táctil enlazado y el cuerpo va a 16 px', () => {
    render(<ThesisNarrativePager sections={sections} />);
    const citation = screen.getByRole('link', { name: 'sec.gov' });
    expect(citation).toHaveAttribute('href', 'https://www.sec.gov/Archives/x.htm');
    expect(citation).toHaveClass('min-h-11', 'min-w-11');
    expect(citation.closest('p')).toHaveClass('text-base', 'leading-7');
  });

  it('sin capítulos no pinta nada', () => {
    const view = render(<ThesisNarrativePager sections={[]} />);
    expect(view.container).toBeEmptyDOMElement();
  });
});

import { LocaleProvider } from '@/lib/i18n/client';

it.each(['es', 'en'] as const)('announces only the selected section and keeps selector focus (%s)', (locale) => {
    render(<LocaleProvider locale={locale}><ThesisNarrativePager sections={sections} /></LocaleProvider>);
    const toc = screen.getByRole('combobox');
    const status = screen.getByRole('status');
    expect(status).toHaveAttribute('aria-atomic', 'true');
    expect(status).toHaveTextContent('Negocio — 1/3');
    toc.focus();
    fireEvent.change(toc, { target: { value: '1' } });
    expect(status).toHaveTextContent('Riesgos — 2/3');
    expect(status).not.toHaveTextContent('Valoración');
    expect(toc).toHaveFocus();
});
