import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { isPlaceholderThesisText } from '@/lib/research/thesis-placeholder';
import { ThesisSummary } from '@/components/research/ThesisSummary';
import { plainSummary } from '@/lib/research/plain-summary';

describe('isPlaceholderThesisText', () => {
  it.each([
    'Tesis de ASTS no publicable todavía: faltan ingresos. Ningún valor justo debe considerarse fiable.',
    'Tesis provisional de XYZ: faltan datos financieros basicos.',
    'Sin hipótesis comprobable todavía: hay precio de mercado, pero la valoración no es calculable.',
    'Hipótesis en formación: esta generación no tiene un cierre comparable.',
    'Pendiente: genera una nueva versión para registrar criterios de invalidación.',
    'Sin evidencia de clientes recurrentes en esta versión.',
    'Resumen [placeholder] de la empresa.',
    'Lorem ipsum dolor sit amet.',
    'Hipótesis sin confirmar: la constelación generaría ingresos recurrentes por operadora.',
    'Hipótesis aún sin confirmar sobre la demanda de conectividad directa al móvil.',
    'Sin confirmar: clientes y precios de la primera fase comercial del servicio.',
    '**Pendiente:** describir el negocio cuando haya evidencia suficiente.',
    '- Pendiente: completar la valoración con los datos del último trimestre.',
    '> Tesis provisional de XYZ: faltan datos financieros básicos.',
    '## Hipótesis sin confirmar: demanda de conectividad directa al móvil.',
    'Pendiente: completar con https://example.com/filing cuando se publique.',
    'Borrador de tesis: aún sin cierre comparable ni escenarios calculados.',
    'Draft thesis: no comparable close or scenarios calculated yet.',
  ])('marca plantilla: %s', (text) => {
    expect(isPlaceholderThesisText(text)).toBe(true);
  });

  it.each([
    'AST SpaceMobile vende conectividad satelital directa al móvil; el riesgo es la financiación.',
    'La compañía crece, aunque sin evidencia de márgenes estables todavía, según https://example.com/filing.',
    '',
    null,
    undefined,
  ])('no marca texto real ni vacío: %s', (text) => {
    expect(isPlaceholderThesisText(text)).toBe(false);
  });
});

describe('ThesisSummary con placeholder', () => {
  it('borrador plantilla: estado corto, sin cuerpo plantilla', () => {
    render(<ThesisSummary thesis={{ status: 'draft', version: 76, executive_summary: 'Tesis de ASTS no publicable todavía: faltan ingresos.' }} model={{ publishable: false }} />);
    expect(screen.getByRole('note')).toHaveTextContent('v76');
    expect(screen.queryByText(/no publicable todavía: faltan/)).not.toBeInTheDocument();
  });

  it('publicada plantilla tampoco se presenta como análisis real', () => {
    render(<ThesisSummary thesis={{ status: 'published', version: 3, executive_summary: 'Pendiente: completar la tesis.' }} model={{ publishable: true }} />);
    expect(screen.getByRole('note')).toHaveTextContent('v3');
    expect(screen.queryByText(/Pendiente: completar/)).not.toBeInTheDocument();
  });

  it('una salvedad inicial no oculta un resumen publicado con análisis en la misma frase', () => {
    const summary = 'Sin evidencia de que la subida de precios sea sostenible, el 10-Q registra 120 millones de dólares de ingresos recurrentes y una retención del 94 %. Una caída por debajo del 90 % invalidaría el escenario base.';
    expect(isPlaceholderThesisText(summary)).toBe(false);
    render(<ThesisSummary thesis={{ status: 'published', version: 42, executive_summary: summary }} model={{ publishable: true }} />);
    expect(screen.getByText(summary)).toBeVisible();
  });

  it('la salvedad después de un hecho se conserva y un hueco sin análisis sigue oculto', () => {
    const summary = 'El 10-Q registra 120 millones de dólares de ingresos recurrentes y una retención del 94 %. Sin evidencia de que la subida de precios sea sostenible, una caída por debajo del 90 % invalidaría el escenario base.';
    expect(isPlaceholderThesisText(summary)).toBe(false);
    expect(isPlaceholderThesisText('Sin evidencia de clientes recurrentes en esta versión.')).toBe(true);
    expect(isPlaceholderThesisText('No hay evidencia de demanda recurrente.')).toBe(true);
  });

  it('borrador real se sigue leyendo con aviso corto de borrador', () => {
    const summary = 'La empresa vende conectividad satelital y quema caja hasta desplegar la constelación.';
    render(<ThesisSummary thesis={{ status: 'draft', version: 76, executive_summary: summary }} model={{ publishable: false }} />);
    expect(screen.getByText(summary)).toBeInTheDocument();
    expect(screen.getByRole('note')).toHaveTextContent('Borrador v76 sin publicar');
  });
});

describe('plainSummary con placeholder', () => {
  it('las respuestas plantilla no salen en «En llano»', () => {
    const summary = plainSummary({
      executive_summary: 'Tesis de ASTS no publicable todavía: faltan ingresos y margen FCF.',
      narrative_sections: [
        { titulo: 'Qué hace', parrafos: ['Pendiente: describir el negocio cuando haya evidencia suficiente.'] },
        { titulo: 'Riesgos', parrafos: ['Sin evidencia de demanda recurrente en esta versión del borrador.'] },
      ],
    });
    expect(summary).toEqual({ what: null, how: null, risks: null, whatSource: null });
  });
});
