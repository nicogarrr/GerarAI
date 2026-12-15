import { describe, expect, it } from 'vitest';
import { render, screen } from '@testing-library/react';
import { LocaleProvider } from '@/lib/i18n/client';
import { ThesisTrackRecordCard } from '@/components/research/ThesisTrackRecordCard';

// El tipo refactorizado de #6234 (forma común empresa/agregado) ya no exige
// ticker, versions_tracked ni calibration: el agregado del tenant se pinta
// con la forma mínima.
const minimo = {
  status: 'ready' as const,
  best_horizon: null,
  best_horizon_reason: 'insufficient_samples',
  min_samples_best_horizon: 3,
  horizons: {
    '6M': { samples: 8, hits: 5, direction_samples: 8, hit_rate: 0.625, median_abs_error: 0.2, median_signed_error: 0.1, touched_rate: 0.5 },
    '12M': { samples: 0, hits: 0, hit_rate: null, median_abs_error: null, median_signed_error: null, touched_rate: null },
  },
};

describe('«Nuestro acierto» con la forma agregada (tipo refactorizado)', () => {
  it('pinta el estado listo con la forma mínima, sin campos de empresa', () => {
    render(<LocaleProvider locale="es"><ThesisTrackRecordCard data={minimo} /></LocaleProvider>);
    expect(screen.getByText('Nuestro acierto')).toBeInTheDocument();
    expect(screen.getByTestId('thesis-track-record-6M').textContent).toMatch(/63\s?%/);
    expect(screen.getByTestId('thesis-track-record-12M').textContent).toContain('Pendiente de vencer.');
    expect(screen.getByTestId('thesis-track-record-best').textContent).toBe('Faltan muestras para elegir horizonte (mínimo 3 por horizonte).');
  });

  it('no_data no pinta nada: una respuesta sin forma no es un cero', () => {
    const { container } = render(
      <LocaleProvider locale="es"><ThesisTrackRecordCard data={{ ...minimo, status: 'no_data' }} /></LocaleProvider>,
    );
    expect(container).toBeEmptyDOMElement();
  });
});
