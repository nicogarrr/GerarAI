import React from 'react';
import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { LocaleProvider } from '@/lib/i18n/client';
import TaxHarvestView from '@/components/taxes/TaxHarvestView';
import type { TaxRecord } from '@/lib/actions/taxes.actions';

// Reserva del auditor en #7338: la vista REAL (sin mock) con el locale activo.
// Antes eur()/precio usaban formatMoney/formatPrice sin locale y la cosecha
// fiscal salía en formato en-US (1,234.56) con la UI en castellano.
const HARVEST = {
    available: true,
    as_of: '2026-12-10',
    disclaimer: 'Simulación orientativa, no es asesoramiento fiscal.',
    realized: { net_gyp_base: 0 },
    candidates: [
        {
            ticker: 'ACS',
            quantity: 10,
            currency: 'EUR',
            price_native: 1234.56,
            price_date: '2026-12-09',
            price_source: 'cotizacion',
            price_stale: false,
            proceeds_eur: 1234.56,
            cost_eur: 2500,
            latent_loss_eur: -1265.44,
            blocked_loss_eur: 0,
            computable_loss_eur: -1265.44,
        },
    ],
} as unknown as TaxRecord;

describe('TaxHarvestView: moneda con el idioma activo', () => {
    it('en castellano: miles con punto y decimales con coma («1.234,56 €»)', () => {
        const { container } = render(
            <LocaleProvider locale="es">
                <TaxHarvestView harvest={HARVEST} year={2026} force={false} />
            </LocaleProvider>,
        );
        const text = container.textContent ?? '';
        expect(text).toContain('1.234,56');
        expect(text).not.toContain('1,234.56');
    });

    it('móvil: tarjeta por candidato (computable y recompra sin scroll lateral) y glosario en pantalla', () => {
        const { container } = render(
            <LocaleProvider locale="es">
                <TaxHarvestView harvest={HARVEST} year={2026} force={false} />
            </LocaleProvider>,
        );
        const text = container.textContent ?? '';
        // Glosario latente/bloqueada/computable junto a las cifras.
        expect(text).toContain('Qué significan estas cifras');
        expect(text).toContain('aún no es real porque no has vendido');
        expect(text).toContain('dos meses antes o después');
        // Tarjeta móvil (sm:hidden) con el candidato; la tabla queda para >=sm.
        const cards = container.querySelector('div.sm\\:hidden');
        expect(cards?.textContent).toContain('ACS');
        expect(cards?.textContent).toContain('Computable');
        expect(cards?.textContent).toContain('Fin estimado de la ventana');
        const tableWrap = container.querySelector('table')?.parentElement;
        expect(tableWrap?.className).toContain('hidden');
        expect(tableWrap?.className).toContain('sm:block');
    });

    it('en inglés: el mismo dato sale «1,234.56» (formato no incrustado a fuego)', () => {
        const { container } = render(
            <LocaleProvider locale="en">
                <TaxHarvestView harvest={HARVEST} year={2026} force={false} />
            </LocaleProvider>,
        );
        const text = container.textContent ?? '';
        expect(text).toContain('1,234.56');
        expect(text).not.toContain('1.234,56');
    });
});

describe('TaxHarvestView: día de corte del escaneo', () => {
    it.each([
        ['es', 'Datos a 1 ene 2027', 'Calculado bajo demanda (fuera de temporada)'],
        ['en', 'Data as of Jan 1, 2027', 'Computed on demand (out of season)'],
    ] as const)('localiza la fecha de calendario en %s sin desplazar el día', (locale, cutoff, note) => {
        render(<LocaleProvider locale={locale}><TaxHarvestView harvest={{ ...HARVEST, as_of: '2027-01-01' }} year={2027} force /></LocaleProvider>);
        expect(screen.getByText(`${cutoff} · ${note}`)).toBeVisible();
        expect(screen.queryByText(/2027-01-01/)).not.toBeInTheDocument();
    });

    it.each([undefined, '2026-02-30', 'invalid'])('sin corte válido (%s), conserva sólo el ejercicio', (asOf) => {
        render(<LocaleProvider locale="es"><TaxHarvestView harvest={{ ...HARVEST, as_of: asOf }} year={2026} force={false} /></LocaleProvider>);
        expect(screen.getByText('Datos a 2026')).toBeVisible();
    });
});


describe('TaxHarvestView: guía orientativa, no orden de operar', () => {
    it.each([
        ['es', /dos meses antes o después/, /un año antes o después/, /Cosecha sólo simula la ventana de dos meses/, /no garantiza el ahorro/i, /Fin estimado de la ventana/],
        ['en', /two months before or after/, /one year before or after/, /Harvesting only models the two-month window/, /does not guarantee any tax savings/, /Estimated end of the window/],
    ] as const)('distingue las dos ventanas del IRPF y el alcance de Cosecha (%s)', (locale, short, long, scope, noPromise, deadline) => {
        const [candidate] = HARVEST.candidates as [{ [key: string]: unknown }];
        const harvest = { ...HARVEST, candidates: [{ ...candidate, repurchase_deadline: '2027-02-10', fully_blocked: true, note: 'No recompres valores homogéneos hasta 2027-02-10: una recompra dentro de los dos meses posteriores a la venta bloquearía la pérdida (art. 33.5.f LIRPF).' }] };
        const { container } = render(<LocaleProvider locale={locale}><TaxHarvestView harvest={harvest} year={2026} force={false} /></LocaleProvider>);
        expect(screen.getByText(short)).toBeVisible();
        expect(screen.getByText(long)).toBeVisible();
        expect(screen.getByText(scope)).toBeVisible();
        expect(screen.getByText(noPromise)).toBeVisible();
        expect(screen.getAllByText(deadline)).toHaveLength(2);
        expect(screen.getAllByText(locale === 'es' ? /simulación difiere toda la pérdida/ : /simulation defers the full loss/)).toHaveLength(2);
        expect(screen.getAllByText(locale === 'es' ? '10 feb 2027' : 'Feb 10, 2027')).toHaveLength(2);
        expect(container).not.toHaveTextContent(/No recompres valores homogéneos hasta|No recomprar hasta|Do not repurchase before/i);
    });
});
