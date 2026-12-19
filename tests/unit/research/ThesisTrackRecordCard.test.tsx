import type { ComponentProps } from 'react';
import { describe, expect, it } from 'vitest';
import { render, screen } from '@testing-library/react';
import { LocaleProvider } from '@/lib/i18n/client';
import { ThesisTrackRecordCard } from '@/components/research/ThesisTrackRecordCard';
import type { ThesisTrackRecord } from '@/lib/actions/thesis-track-record.actions';

const empty = { samples: 0, hits: 0, hit_rate: null, median_abs_error: null, median_signed_error: null, touched_rate: null };

const pending: ThesisTrackRecord = {
  ticker: 'TEST', status: 'pending', first_maturity_date: '2027-03-24', horizons: { '6M': empty, '12M': empty },
  best_horizon: null, best_horizon_reason: 'insufficient_samples', min_samples_best_horizon: 3, versions_tracked: 4, last_computed_at: null,
  calibration: {}, scope: 'tenant',
};

const ready: ThesisTrackRecord = {
  ...pending, status: 'ready', best_horizon: '12M', best_horizon_reason: 'hit_rate',
  horizons: {
    '6M': { samples: 5, hits: 3, direction_samples: 5, hit_rate: 0.6, median_abs_error: 0.2, median_signed_error: 0.15, touched_rate: 0.4 },
    '12M': { samples: 4, hits: 3, direction_samples: 4, hit_rate: 0.75, median_abs_error: 0.1, median_signed_error: -0.08, touched_rate: 0.5 },
  },
};

describe('«Nuestro acierto»', () => {
  it('pendiente: fecha del primer resultado (es)', () => {
    render(<LocaleProvider locale="es"><ThesisTrackRecordCard data={pending} /></LocaleProvider>);
    expect(screen.getByText('Nuestro acierto')).toBeInTheDocument();
    expect(screen.getByTestId('thesis-track-record-pending').textContent).toBe('Primer resultado el 24/03/2027.');
  });

  it('pendiente en inglés, sin castellano', () => {
    render(<LocaleProvider locale="en"><ThesisTrackRecordCard data={pending} /></LocaleProvider>);
    expect(screen.getByText('Our track record')).toBeInTheDocument();
    expect(screen.getByTestId('thesis-track-record-pending').textContent).toMatch(/^First result on 03\/24\/2027\.$/);
    expect(document.body.textContent).not.toMatch(/acierto|Primer|meses/);
  });

  it('con resultados: acierto, error, toque y mejor horizonte', () => {
    render(<LocaleProvider locale="es"><ThesisTrackRecordCard data={ready} /></LocaleProvider>);
    const h12 = screen.getByTestId('thesis-track-record-12M');
    expect(h12.textContent).toMatch(/75\s?%/);
    expect(h12.textContent).toContain('(3 de 4)');
    expect(h12.textContent).toContain('Mejor');
    expect(screen.getByTestId('thesis-track-record-6M').textContent).toMatch(/\+15\s?%/);
    expect(screen.getByTestId('thesis-track-record-best').textContent).toBe('Mejor horizonte para esta acción: A 12 meses, por acierto.');
  });

  it('pocas muestras: lo dice en vez de elegir horizonte', () => {
    render(<LocaleProvider locale="en"><ThesisTrackRecordCard data={{ ...ready, best_horizon: null, best_horizon_reason: 'insufficient_samples' }} /></LocaleProvider>);
    expect(screen.getByTestId('thesis-track-record-best').textContent).toBe('Not enough samples to pick a horizon (at least 3 per horizon).');
  });

  it('sin tesis con valor razonable no pinta nada', () => {
    const { container } = render(<LocaleProvider locale="es"><ThesisTrackRecordCard data={{ ...pending, status: 'no_data', first_maturity_date: null }} /></LocaleProvider>);
    expect(container.textContent).toBe('');
    const second = render(<LocaleProvider locale="es"><ThesisTrackRecordCard data={null} /></LocaleProvider>);
    expect(second.container.textContent).toBe('');
    // Una respuesta con otra forma (proxy o mock genérico) tampoco rompe la tesis.
    const third = render(<LocaleProvider locale="es"><ThesisTrackRecordCard data={{ ok: true } as unknown as ThesisTrackRecord} /></LocaleProvider>);
    expect(third.container.textContent).toBe('');
  });

  it('muestra la insignia cuando la muestra es compartida en es y en', () => {
    const sharedEs = { ...ready, scope: 'shared' } as unknown as ComponentProps<typeof ThesisTrackRecordCard>['data'];
    render(<LocaleProvider locale="es"><ThesisTrackRecordCard data={sharedEs} /></LocaleProvider>);
    expect(screen.getByTestId('thesis-track-record-shared').textContent).toBe('Muestra compartida');

    render(<LocaleProvider locale="en"><ThesisTrackRecordCard data={sharedEs} /></LocaleProvider>);
    expect(screen.getByText('Shared sample')).toBeInTheDocument();
  });
  it('no pinta la insignia con scope tenant ni sin scope', () => {
    const tenant = { ...ready, scope: 'tenant' } as unknown as ComponentProps<typeof ThesisTrackRecordCard>['data'];
    const first = render(<LocaleProvider locale="es"><ThesisTrackRecordCard data={tenant} /></LocaleProvider>);
    expect(screen.getByTestId('thesis-track-record')).toBeInTheDocument();
    expect(screen.queryByTestId('thesis-track-record-shared')).toBeNull();
    expect(first.container.textContent).not.toContain('Muestra compartida');
    first.unmount();

    const { scope: _omitted, ...withoutScope } = ready;
    expect(_omitted).toBe('tenant');
    const noScope = withoutScope as unknown as ComponentProps<typeof ThesisTrackRecordCard>['data'];
    const second = render(<LocaleProvider locale="es"><ThesisTrackRecordCard data={noScope} /></LocaleProvider>);
    expect(screen.getByTestId('thesis-track-record')).toBeInTheDocument();
    expect(screen.queryByTestId('thesis-track-record-shared')).toBeNull();
    expect(second.container.textContent).not.toContain('Muestra compartida');
  });

  it('extremos r63: mejor horizonte incoherente no se corona y error imposible es pendiente', () => {
    const incoherent = {
      ...ready,
      horizons: {
        '6M': { samples: 10, hits: 1, hit_rate: 0.9, median_abs_error: 0.2, median_signed_error: 0.15, touched_rate: 0.4 },
        '12M': { samples: 4, hits: 3, hit_rate: 0.75, median_abs_error: 0.1, median_signed_error: -2, touched_rate: 0.5 },
      },
      best_horizon: '6M' as const,
    };
    render(<LocaleProvider locale="es"><ThesisTrackRecordCard data={incoherent} /></LocaleProvider>);
    expect(screen.getByTestId('thesis-track-record-6M').textContent).not.toMatch(/90\s?%/);
    expect(screen.getByTestId('thesis-track-record-12M').textContent).not.toMatch(/-200\s?%/);
    expect(screen.getByTestId('thesis-track-record-best').textContent).toMatch(/Faltan muestras para elegir horizonte/);
  });
  it('shows directional hits over classifiable observations, not all matured cases', () => {
    const half = { ...ready.horizons['6M'], samples: 5, hits: 2, hit_rate: 0.6667, direction_samples: 3 };
    const miss = { ...ready.horizons['12M'], samples: 5, hits: 0, hit_rate: 0, direction_samples: 4 };
    render(<LocaleProvider locale="en"><ThesisTrackRecordCard data={{ ...ready, horizons: { '6M': half, '12M': miss } }} /></LocaleProvider>);
    expect(screen.getByTestId('thesis-track-record-6M')).toHaveTextContent('67% direction hit rate (2 of 3)');
    expect(screen.getByTestId('thesis-track-record-12M')).toHaveTextContent('0% direction hit rate (0 of 4)');
    expect(screen.queryByText(/(2|0) of 5/)).not.toBeInTheDocument();
  });

  it('does not infer the denominator for a legacy payload', () => {
    const half = { ...ready.horizons['6M'], samples: 5, hits: 2, hit_rate: 0.6667, direction_samples: undefined };
    render(<LocaleProvider locale="en"><ThesisTrackRecordCard data={{ ...ready, horizons: { '6M': half, '12M': empty } }} /></LocaleProvider>);
    const horizon = screen.getByTestId('thesis-track-record-6M');
    expect(horizon).toHaveTextContent(/67%.*Direction hit rate/i);
    expect(horizon).not.toHaveTextContent(/2 of [35]/);
  });

  it('never displays 0 of 0 or an explicit denominator contradicted by the rate', () => {
    const invalid = { ...ready.horizons['6M'], samples: 5, hits: 2, hit_rate: 0.6667, direction_samples: 5 };
    const unscored = { ...ready.horizons['12M'], samples: 3, hits: 0, hit_rate: null, direction_samples: 0 };
    render(<LocaleProvider locale="en"><ThesisTrackRecordCard data={{ ...ready, horizons: { '6M': invalid, '12M': unscored } }} /></LocaleProvider>);
    expect(screen.getByTestId('thesis-track-record-6M')).not.toHaveTextContent('67%');
    expect(screen.getByTestId('thesis-track-record-12M')).toHaveTextContent(/Direction hit rate/i);
    expect(screen.getByTestId('thesis-track-record-12M')).not.toHaveTextContent('0 of 0');
  });

});

it('does not crown one direction hit among three matured theses', () => {
  const thin = { ...ready.horizons['6M'], samples: 3, direction_samples: 1, hits: 1, hit_rate: 1 };
  render(<LocaleProvider locale="es"><ThesisTrackRecordCard data={{ ...ready, best_horizon: '6M', horizons: { '6M': thin, '12M': empty } }} /></LocaleProvider>);
  expect(screen.getByTestId('thesis-track-record-6M')).toHaveTextContent('(1 de 1)');
  expect(screen.getByTestId('thesis-track-record-best')).toHaveTextContent('Faltan muestras');
});

it('does not let an unqualified rival invalidate a qualified winner', () => {
  const thin = { ...ready.horizons['6M'], samples: 3, direction_samples: 1, hits: 1, hit_rate: 1 };
  render(<LocaleProvider locale="en"><ThesisTrackRecordCard data={{ ...ready, horizons: { '6M': thin, '12M': ready.horizons['12M'] } }} /></LocaleProvider>);
  expect(screen.getByTestId('thesis-track-record-12M')).toHaveTextContent('Best');
});
