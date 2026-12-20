import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

// QuickGlancePanel es un server component asincrono (getT lee la cookie de locale).
vi.mock('next/headers', () => ({ cookies: async () => ({ get: () => undefined }), headers: async () => ({ get: () => null }) }));
// La tarjeta canónica tiene su propio test; aquí no se llama al backend.
vi.mock('@/lib/research/fair-value', () => ({ getCanonicalFairValue: async () => null }));

import { QuickGlancePanel } from '@/components/research/QuickGlancePanel';
import type { ManagementCredibility } from '@/components/research/sections/ManagementCredibilitySection';
import type { ShareCapital } from '@/lib/actions/share-capital.actions';
import type { MoatScoreMetric, ResearchLongTermModel } from '@/lib/actions/research.actions';
import type { AnalystTargets } from '@/lib/research/analyst-targets';

// UBER retest 15-dic: la cifra oficial es el valor justo canónico; el
// escenario del modelo y el consenso de analistas van plegados tras
// «Reconciliación», no como filas rivales. Los tests que los leen abren el
// pliegue primero (y el primero fija que plegados no compiten a la vista).
const expandReconciliation = () => {
    const details = screen.getByTestId('glance-reconciliation');
    const summary = details.querySelector('summary');
    // Sin apertura artificial: exige summary y solo click; si el pliegue no
    // abre de verdad, las aserciones siguientes fallan (comportamiento roto).
    if (!summary) throw new Error('glance-reconciliation sin summary accionable');
    fireEvent.click(summary);
    expect(details).toHaveAttribute('open');
};

const model = (over: Record<string, unknown> = {}) =>
    ({
        status: 'generated',
        publishable: true,
        as_of_period: 'FY2025',
        scenarios: { base: { valuation: { value_per_share: 123.45, currency: 'EUR' } } },
        ...over,
    }) as unknown as ResearchLongTermModel;

const analysts = (over: Record<string, unknown> = {}) =>
    ({
        status: 'available',
        consensus: { median: 130, mean: 150 },
        currency: 'USD',
        fetched_at: 0,
        rows: [],
        source: 'Yahoo Finance (no oficial), agregado de analistas',
        symbol: 'TEST',
        ...over,
    }) as unknown as AnalystTargets;

const shareCapital = (over: Record<string, unknown> = {}) =>
    ({
        ticker: 'TEST',
        status: 'OFICIAL',
        as_of: '2025-12-31',
        share_basis: 'reported_unadjusted',
        series: [],
        annual_flows: [{ date: '2024-12-31', shares_repurchased: { value: 1000 } }],
        ...over,
    }) as unknown as ShareCapital;

const credibility = (over: Record<string, unknown> = {}) =>
    ({
        ticker: 'TEST',
        score: 0.8,
        grade: 'high',
        counts: { total: 5, open: 2, met: 3, partial: 0, missed: 0 },
        ...over,
    }) as unknown as ManagementCredibility;

const moat = (score: number | null) =>
    ({
        calculation_trace:
            score === null ? {} : { score, checks_evaluable: 8, checks_total: 8 },
    }) as unknown as MoatScoreMetric;

const base = {
    ticker: 'TEST',
    currency: 'USD',
    model: model(),
    analysts: analysts(),
    livePrice: 100,
    liveCurrency: 'USD',
    shareCapital: shareCapital(),
    credibility: credibility(),
    moatScore: moat(7),
};

type Props = Parameters<typeof QuickGlancePanel>[0];
const view = (over: Partial<Props> = {}) => QuickGlancePanel({ ...base, ...over } as Props);

describe('QuickGlancePanel', () => {
    it('pinta cada fila con dato real enlazada a su sección', async () => {
        render(await view());
        expect(screen.getByRole('heading', { name: 'Vistazo rápido' })).toBeVisible();
        // Sin fila base del modelo: la base oficial es la de la corrida
        // canónica (FairValueCard, misma que el margen); la del modelo a
        // largo plazo era una segunda «base» en el mismo Resumen.
        expect(screen.queryByText('123,45 €')).toBeNull();
        expect(screen.queryByRole('link', { name: /Escenario base del modelo/ })).toBeNull();
        expandReconciliation();
        expect(screen.getByRole('link', { name: /Recompras \(registros SEC\)/ }))
            .toHaveAttribute('href', '/research/TEST?view=valoracion#dilucion');
        expect(screen.getByText('Sí, en 2024')).toBeVisible();
        expect(screen.getByRole('link', { name: /Compromisos de la directiva/ }))
            .toHaveAttribute('href', '/research/TEST?view=fuentes#directiva');
        expect(screen.getByText(/2 abiertas por comprobar/)).toBeVisible();
        expect(screen.getByRole('link', { name: /Calidad financiera \(marco de foso\)/ }))
            .toHaveAttribute('href', '/research/TEST#foso'); // #7299: el foso vive en la vista Tesis
        expect(screen.getByText('7/8')).toBeVisible();
    });

    it('el título se anuncia una sola vez: heading sin landmark complementary que lo repita (QA 15-dic-2026)', async () => {
        // Era <aside aria-label="Vistazo rápido"> con el h2 homónimo dentro:
        // el árbol de accesibilidad leía el título dos veces, la misma clase
        // de duplicado que «Resumen de decisión».
        render(await view());
        expect(screen.getAllByRole('heading', { name: 'Vistazo rápido' })).toHaveLength(1);
        expect(screen.queryByRole('complementary')).toBeNull();
    });

    it('does not price a legacy base valuation in the quote currency', async () => {
        render(await view({ model: model({ scenarios: { base: { valuation: { value_per_share: 123.45 } } } }) }));
        expect(screen.queryByRole('link', { name: /Escenario base del modelo/ })).not.toBeInTheDocument();
    });

    it('las filas envuelven el valor a su propia línea cuando no cabe con la etiqueta (móvil)', async () => {
        // A 375px «Compromisos de la directiva» quedaba comprimida a ~73px por un
        // valor shrink-0 de ~224px («N/D · historial insuficiente») y desbordaba su
        // caja (medido en prod, 3 dic 2026). flex-wrap + ml-auto: el valor cae a su
        // línea alineado a la derecha y la etiqueta respira.
        render(await view({
            keyStats: { next_earnings: { date: '2026-02-05', confirmed: true } } as unknown as Props['keyStats'],
        }));
        // Fila con enlace: el <li> envuelve y el valor (enlace estirado a
        // toda la fila) cae a la derecha; la etiqueta queda fuera del <a>
        // para poder llevar glosario enfocable sin anidar interactivos.
        const link = screen.getByRole('link', { name: /Compromisos de la directiva/ });
        const row = link.closest('li');
        expect(row!.className).toContain('flex-wrap');
        expect(link.className).toContain('ml-auto');
        expect(link.className).toContain('after:absolute');
        // Fila informativa (sin enlace): mismo comportamiento.
        const infoRow = screen.getByText('Próximos resultados').closest('li');
        expect(infoRow).not.toBeNull();
        expect(infoRow!.className).toContain('flex-wrap');
        expect(infoRow!.querySelector('span.ml-auto')).not.toBeNull();
    });

    it('etiqueta el ROIC del modelo como proyectado (A13 H-3)', async () => {
        render(await view({
            model: model({
                scenarios: { base: { terminal_year: { roic: 1.429 } } },
                assumptions: { wacc: { value: 0.157 } },
            }),
        }));
        // Sin «proyectado», NVDA 142,9 % y AAPL 104,7 % parecen errores de cálculo.
        expect(screen.getByRole('link', { name: /ROIC \(modelo, proyectado\) \/ WACC/ }))
            .toHaveAttribute('href', '/research/TEST?view=valoracion#modelo');
        expect(screen.getByText(/Escenario base proyectado · FY2025/)).toBeVisible();
        // ROIC lleva glosario enfocable, fuera del enlace de la fila.
        const roicLabel = screen.getByText('ROIC (modelo, proyectado) / WACC');
        expect(roicLabel.closest('button')).not.toBeNull();
        expect(roicLabel.closest('a')).toBeNull();
    });

    it('etiqueta el objetivo de analistas como la media del consenso, con firmas y fecha (A13 H-5)', async () => {
        render(await view({
            analysts: analysts({
                fetched_at: 1793120400,
                rows: [{ firm: 'A' }, { firm: 'B' }, { firm: 'C' }],
            }),
        }));
        expandReconciliation();
        expect(screen.getByRole('link', { name: /Objetivo de analistas \(media del consenso, agregado no oficial\)/ }))
            .toHaveAttribute('href', '/research/TEST?view=valoracion#analistas');
        expect(screen.getByText('Media 150,00 US$')).toBeVisible();
        expect(screen.getByText(/Recorrido a la media \(media − precio\) \/ precio: \+50,0 % vs 100,00 US\$ · 3 firmas en el detalle ·/)).toBeVisible();
    });

    it('etiqueta el consenso como agregado no oficial (sin proveedor en el titulo) con su recorrido', async () => {
        render(await view());
        expandReconciliation();
        expect(screen.getByRole('link', { name: /Objetivo de analistas \(media del consenso, agregado no oficial\)/ }))
            .toHaveAttribute('href', '/research/TEST?view=valoracion#analistas'); // #7299: analistas movidos a Valoracion (enlace con vista explicita)
        expect(screen.getByText('Media 150,00 US$')).toBeVisible();
        // Recorrido de la media contra el precio en vivo: (150-100)/100 = +50 %.
        expect(screen.getByText(/Recorrido a la media \(media − precio\) \/ precio: \+50,0 % vs 100,00 US\$/)).toBeVisible();
    });

    it('usa la divisa propia del objetivo, sin comparar unidades distintas', async () => {
        render(await view({ analysts: analysts({ currency: 'EUR' }) }));
        expandReconciliation();
        expect(screen.getByText('Media 150,00 €')).toBeVisible();
        expect(screen.queryByText(/Recorrido a la media/)).toBeNull();
    });

    it('sin recorrido cuando falta el precio en vivo (nada inventado)', async () => {
        render(await view({ livePrice: null }));
        expandReconciliation();
        expect(screen.getByText('Media 150,00 US$')).toBeVisible();
        expect(screen.queryByText(/Recorrido a la media/)).toBeNull();
    });

    it('no pinta filas sin dato real', async () => {
        const { rerender } = render(
            await view({ model: model({ publishable: false }) }),
        );
        expect(screen.queryByText(/Escenario base del modelo/)).toBeNull();

        rerender(await view({ model: model({ status: 'not_generated' }) }));
        expect(screen.queryByText(/Escenario base del modelo/)).toBeNull();

        rerender(await view({ analysts: analysts({ status: 'unavailable' }) }));
        expect(screen.queryByText(/Analistas/)).toBeNull();

        rerender(await view({ analysts: analysts({ consensus: { median: 150 } }) }));
        expect(screen.queryByText(/Analistas/)).toBeNull();

        rerender(await view({ shareCapital: shareCapital({ status: 'SIN_DATOS' }) }));
        expect(screen.queryByText(/Recompras/)).toBeNull();

        rerender(await view({ credibility: null }));
        expect(screen.queryByText(/Compromisos de la directiva/)).toBeNull();

        rerender(await view({ moatScore: moat(null) }));
        expect(screen.queryByText(/Calidad financiera/)).toBeNull();
    });

    it('declara sin recompras cuando el registro SEC oficial no recoge ninguna', async () => {
        render(await view({ shareCapital: shareCapital({ annual_flows: [] }) }));
        expect(screen.getByText('Sin recompras declaradas')).toBeVisible();
    });

    it('devuelve null cuando ninguna fila tiene dato', async () => {
        const { container } = render(
            await view({ model: null, analysts: null, livePrice: null, shareCapital: null, credibility: null, moatScore: null }),
        );
        expect(container).toBeEmptyDOMElement();
        expect(screen.queryByText('Vistazo rápido')).toBeNull();
    });
});
