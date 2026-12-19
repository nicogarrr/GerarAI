import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { ProPick } from '@/lib/actions/proPicks.actions';
import { LocaleProvider } from '@/lib/i18n/client';

const { generateEnhancedProPicksWithRun, generateFunnelRunNow, addToWatchlist, removeFromWatchlist, toastSuccess, toastError } = vi.hoisted(() => ({
    generateEnhancedProPicksWithRun: vi.fn(),
    generateFunnelRunNow: vi.fn(),
    addToWatchlist: vi.fn(),
    removeFromWatchlist: vi.fn(),
    toastSuccess: vi.fn(),
    toastError: vi.fn(),
}));
vi.mock('@/lib/actions/proPicks.actions', () => ({ generateEnhancedProPicksWithRun }));
vi.mock('@/lib/actions/propicks-funnel.actions', () => ({ generateFunnelRunNow }));
vi.mock('@/lib/actions/watchlist.actions', () => ({ addToWatchlist, removeFromWatchlist }));
vi.mock('@/lib/lazy-toast', () => ({ lazyToast: { success: toastSuccess, error: toastError } }));

import EnhancedProPicksContent from '@/components/proPicks/EnhancedProPicksContent';

const pick = (over: Record<string, unknown> = {}): ProPick =>
    ({
        symbol: 'AAPL',
        company: 'Apple Inc',
        score: 82.5,
        grade: 'A-',
        categoryScores: { value: 75, growth: 70, profitability: 60, cashFlow: 65, momentum: 55, debtLiquidity: 50 },
        reasons: [],
        confidenceReasons: [{ text: 'Sube un 12% en 12 meses', metric: 'return12M', value: 12 }],
        confidence: 78,
        confidenceLevel: 'Media',
        asOf: '2026-10-27',
        facts: {},
        currentPrice: 150,
        priceAsOf: '2026-10-27',
        priceCurrency: 'USD',
        sector: 'Technology',
        ...over,
    }) as unknown as ProPick;

const result = (picks: ProPick[], extra: Record<string, unknown> = {}) => ({
    picks,
    runAsOf: '2026-10-28',
    passedCount: picks.length,
    ...extra,
});

beforeEach(() => {
    vi.clearAllMocks();
});

describe('EnhancedProPicksContent: lista', () => {
    it('muestra cada pick con posición, símbolo, enlace a la ficha, nota, confianza y motivos verificables', () => {
        render(
            <EnhancedProPicksContent
                initialPicks={[pick(), pick({ symbol: 'MSFT', company: 'Microsoft', score: 72, grade: 'B', sector: 'Technology' })]}
                generatedAt="2026-10-27T10:00:00Z"
                initialPassedCount={2}
            />,
        );
        expect(screen.getByText('Top 2 para investigar')).toBeInTheDocument();
        const links = screen.getAllByRole('link');
        // Cada tarjeta tiene DOS enlaces a la ficha (#7973: el pie con
        // «Seguir» salió del <Link> y «Ver análisis completo» es otro <Link>).
        expect(links.map((l) => l.getAttribute('href'))).toEqual(['/research/AAPL', '/research/AAPL', '/research/MSFT', '/research/MSFT']);
        const first = within(links[0]);
        expect(first.getByText('#1')).toBeInTheDocument();
        expect(first.getByText('AAPL')).toBeInTheDocument();
        expect(first.getByText('A-')).toBeInTheDocument();
        // Antes: scripts/propicks-tarjetas-formato-guard.test.ts (regex de
        // formatNumber/formatCompanyName en el fuente): score con coma es-ES.
        expect(first.getByText(/82,5/)).toBeInTheDocument();
        expect(first.queryByText(/82\.5/)).not.toBeInTheDocument();
        expect(first.getByText('78/100')).toBeInTheDocument();
        expect(first.getByText(/Fuerza de la señal \(0-100, no es una probabilidad\)/)).toBeInTheDocument();
        // Ruido fuera (2026-12-13): la nota de confianza/heurística ya no
        // se pinta sobre el Top; vive tras la (i), una sola vez.
        expect(screen.queryByText(/No es una probabilidad/)).not.toBeInTheDocument();
        fireEvent.click(screen.getByRole('button', { name: /Más información/ }));
        expect(screen.getByText(/No es una probabilidad/)).toBeInTheDocument();
        expect(first.getByText('Sube un 12% en 12 meses').parentElement).toHaveAttribute(
            'title',
            'Dato verificado: return12M = 12',
        );
        expect(first.getByText(/Precio registrado/)).toBeInTheDocument();
        expect(screen.getByText(/Corte del embudo: /)).toBeInTheDocument();
        expect(screen.getByText(/puntuación mínima de 70, ordenadas por puntuación general/)).toBeInTheDocument();
    });

    it('el nombre de empresa en mayúsculas SEC se pinta legible', () => {
        render(<EnhancedProPicksContent initialPicks={[pick({ company: 'COCA-COLA CONSOLIDATED INC' })]} />);
        expect(screen.getByText('Coca-Cola Consolidated Inc')).toBeInTheDocument();
        expect(screen.queryByText('COCA-COLA CONSOLIDATED INC')).not.toBeInTheDocument();
    });

    it('muestra N/D sin señal heurística respaldada', () => {
        render(<EnhancedProPicksContent initialPicks={[pick({ confidence: null, confidenceLevel: null })]} />);
        expect(screen.getByText('N/D')).toBeInTheDocument();
        expect(screen.queryByText('50/100')).not.toBeInTheDocument();
    });

    it('el motivo verificable muestra la etiqueta de la métrica, no su clave interna (a9-ux P5)', () => {
        render(
            <EnhancedProPicksContent
                initialPicks={[pick({ confidenceReasons: [{ text: 'Spread de 43,9 puntos', metric: 'spread_cfroi_wacc', value: 43.9 }] })]}
                generatedAt="2026-10-27T10:00:00Z"
                initialPassedCount={1}
            />,
        );
        expect(screen.getByText('Spread de 43,9 puntos').parentElement).toHaveAttribute(
            'title',
            'Dato verificado: Rentabilidad del capital menos su coste = 43.9',
        );
    });

    it.each([
        ['es', 'Crecimiento anualizado de ingresos: 12,3 %'],
        ['en', 'Annualized revenue growth: 12.3%'],
    ] as const)('muestra el motivo nuevo en la tarjeta sin un periodo inventado (%s)', (locale, visibleReason) => {
        render(<LocaleProvider locale={locale}><EnhancedProPicksContent initialPicks={[pick({
            confidenceReasons: [{ text: 'Crecimiento anualizado de ingresos: 12,3 %', metric: 'revenue_cagr', value: 12.3 }],
        })]} /></LocaleProvider>);
        expect(screen.getByText(visibleReason)).toBeInTheDocument();
    });

    it('un pick con potencial >0 enseña el porcentaje con signo; sin precio registrado no inventa precio', () => {
        render(
            <EnhancedProPicksContent
                initialPicks={[pick({ upsidePotential: 20.4, priceAsOf: undefined })]}
                generatedAt="2026-10-27"
            />,
        );
        expect(screen.getByText(/\+20[,.]4/)).toBeInTheDocument();
        expect(screen.getByText('Potencial estimado a 12 meses')).toBeInTheDocument();
        expect(screen.queryByText(/Precio registrado/)).not.toBeInTheDocument();
    });

    it('una insignia «Destaca en el embudo» sustituye a la nota y las categorías sin datos salen N/D, nunca un 50', () => {
        render(
            <EnhancedProPicksContent
                initialPicks={[
                    pick({
                        isStrongBuy: true,
                        categoryScores: { value: 50, growth: 50, profitability: 50, cashFlow: 50, momentum: 50, debtLiquidity: 50 },
                        facts: { valoracion_neutral_sin_datos: 'si' },
                    }),
                ]}
                generatedAt="2026-10-27"
            />,
        );
        expect(screen.getByText('Destaca en el embudo')).toBeInTheDocument();
        expect(screen.queryByText('A-')).not.toBeInTheDocument();
        expect(screen.getAllByText('N/D').length).toBeGreaterThan(0);
        expect(screen.queryByText('n/d*')).not.toBeInTheDocument();
        // La nota N/D y el bloque DCF viven tras la (i) del Top, no en
        // cada tarjeta ni sobre la lista.
        expect(screen.queryByText(/La valoración \(DCF\) no entra en este ranking/)).not.toBeInTheDocument();
        fireEvent.click(screen.getByRole('button', { name: /Más información/ }));
        expect(screen.getByText(/queda fuera del score ponderado \(pesos renormalizados sobre el resto\)/)).toBeInTheDocument();
        expect(screen.getByText(/La valoración \(DCF\) no entra en este ranking/)).toBeInTheDocument();
    });

    it.each(['es', 'en'] as const)('mide cobertura parcial por categoría sin cambiar el ranking (%s)', (locale) => {
        render(<LocaleProvider locale={locale}><EnhancedProPicksContent initialPicks={[
            pick({ facts: { valoracion_neutral_sin_datos: 'si', momentum_neutral_sin_datos: 'si' } }),
            pick({ symbol: 'MSFT', facts: { momentum_neutral_sin_datos: 'si' } }),
        ]} generatedAt="2026-10-27" initialPassedCount={19} /></LocaleProvider>);
        expect(screen.getAllByText(locale === 'es' ? 'N/D' : 'N/A')).toHaveLength(3);
        // La cobertura vive tras la (i) del Top (ruido fuera, 2026-12-13).
        fireEvent.click(screen.getByRole('button', { name: locale === 'es' ? /Más información/ : /More information/ }));
        const note = screen.getByText(locale === 'es' ? /Faltan datos en las empresas mostradas/ : /Coverage gaps among the picks shown/);
        expect(note).toHaveTextContent(locale === 'es' ? /Rentabilidad sobre coste del capital: 1 de 2 sin datos.*Momentum: 2 de 2 sin datos/ : /Return over cost of capital: 1 of 2 without data.*Momentum: 2 of 2 without data/);
        expect(screen.queryByText(/Cobertura completa|Full coverage/)).not.toBeInTheDocument();
        // Dos enlaces por tarjeta (#7973): deduplicar antes de comparar.
        expect([...new Set(screen.getAllByRole('link').map((link) => link.getAttribute('href')))].slice(0, 2)).toEqual(['/research/AAPL', '/research/MSFT']);
    });

    it.each(['es', 'en'] as const)('no afirma cobertura si falta todo (%s)', (locale) => {
        const facts = { valoracion_neutral_sin_datos: 'si', moat_neutral_sin_datos: 'si', crecimiento_neutral_sin_datos: 'si', fcf_neutral_sin_datos: 'si', momentum_neutral_sin_datos: 'si', deuda_neutral_banco: 'si' };
        render(<LocaleProvider locale={locale}><EnhancedProPicksContent initialPicks={[pick({ facts })]} /></LocaleProvider>);
        fireEvent.click(screen.getByRole('button', { name: locale === 'es' ? /Más información/ : /More information/ }));
        expect(screen.getByText(locale === 'es' ? /No hay datos en ninguna categoría/ : /No category data for the picks shown/)).toBeInTheDocument();
        expect(screen.queryByText(/Cobertura completa|Full coverage/)).not.toBeInTheDocument();
    });

    it.each(['es', 'en'] as const)('solo afirma cobertura completa con todas las categorías medidas (%s)', (locale) => {
        render(<LocaleProvider locale={locale}><EnhancedProPicksContent initialPicks={[pick()]} /></LocaleProvider>);
        fireEvent.click(screen.getByRole('button', { name: locale === 'es' ? /Más información/ : /More information/ }));
        expect(screen.getByText(locale === 'es' ? /Cobertura completa: las 6 categorías/ : /Full coverage: all 6 funnel categories/)).toBeInTheDocument();
    });

    it('sin categorías neutrales no hay nota de «sin datos» en la tarjeta y la advertencia DCF vive tras la (i)', () => {
        render(<EnhancedProPicksContent initialPicks={[pick()]} generatedAt="2026-10-27" />);

        expect(screen.queryByText(/Sin datos para puntuar esta categoría/)).not.toBeInTheDocument();
        expect(screen.queryByText(/La valoración \(DCF\) no entra en este ranking/)).not.toBeInTheDocument();
        fireEvent.click(screen.getByRole('button', { name: /Más información/ }));
        expect(screen.getByText(/La valoración \(DCF\) no entra en este ranking/)).toBeInTheDocument();
    });
});

describe('EnhancedProPicksContent: estados vacíos', () => {
    it('sin run publicado ofrece generar la selección y la genera y consulta después', async () => {
        generateFunnelRunNow.mockResolvedValue({ passed_count: 3, universe_size: 500 });
        generateEnhancedProPicksWithRun.mockResolvedValue(result([pick()], { passedCount: 3 }));
        const onRunUpdated = vi.fn();
        render(<EnhancedProPicksContent initialPicks={[]} onRunUpdated={onRunUpdated} />);
        expect(screen.getByText('Sin selección')).toBeInTheDocument();
        expect(screen.getByText('Sin selección publicada')).toBeInTheDocument();
        fireEvent.click(screen.getByRole('button', { name: 'Generar selección ahora' }));
        expect(await screen.findByText('#1')).toBeInTheDocument();
        expect(generateFunnelRunNow).toHaveBeenCalledTimes(1);
        expect(generateEnhancedProPicksWithRun).toHaveBeenCalledTimes(1);
        expect(onRunUpdated).toHaveBeenCalledWith('2026-10-28');
        expect(screen.getByRole('status')).toHaveTextContent('Selección consultada: 1 empresa.');
    });

    it('si generar el run devuelve error lo dice y no consulta picks', async () => {
        generateFunnelRunNow.mockResolvedValue({ error: 'backend caído' });
        render(<EnhancedProPicksContent initialPicks={[]} />);
        fireEvent.click(screen.getByRole('button', { name: 'Generar selección ahora' }));
        expect(await screen.findByText('No se pudo generar la selección. Inténtalo de nuevo.')).toBeInTheDocument();
        expect(generateEnhancedProPicksWithRun).not.toHaveBeenCalled();
        expect(screen.getByText('Reintenta para consultar el último run disponible.')).toBeInTheDocument();
    });

    it('si generar el run lanza una excepción muestra el mismo error y se puede reintentar', async () => {
        generateFunnelRunNow.mockRejectedValueOnce(new Error('x'));
        render(<EnhancedProPicksContent initialPicks={[]} />);
        fireEvent.click(screen.getByRole('button', { name: 'Generar selección ahora' }));
        await screen.findByText('No se pudo generar la selección. Inténtalo de nuevo.');
        generateFunnelRunNow.mockResolvedValue({ passed_count: 0, universe_size: 400 });
        generateEnhancedProPicksWithRun.mockResolvedValue(result([], { passedCount: 0 }));
        fireEvent.click(screen.getAllByRole('button', { name: 'Reintentar' })[0]);
        expect(await screen.findByText(/0 empresas\. El último embudo no seleccionó ninguna/)).toBeInTheDocument();
    });

    it('run generado sin empresas aptas lo explica con las cifras del universo', async () => {
        generateFunnelRunNow.mockResolvedValue({ passed_count: 0, universe_size: 400 });
        let resolve!: (v: unknown) => void;
        generateEnhancedProPicksWithRun.mockReturnValue(new Promise((r) => (resolve = r)));
        render(<EnhancedProPicksContent initialPicks={[]} />);
        fireEvent.click(screen.getByRole('button', { name: 'Generar selección ahora' }));
        expect(await screen.findByText('Procesando...')).toBeInTheDocument();
        expect(screen.getByRole('status')).toHaveTextContent('Consultando selección...');
        await act(async () => resolve(result([], { passedCount: 0 })));
        expect(await screen.findByText('Sin candidatos aptos')).toBeInTheDocument();
        expect(screen.getByText(/La selección del .* no contiene candidatos/)).toBeInTheDocument();
    });

    it('run sin candidatos aptos ofrece GENERAR la selección (no «Actualizar») y ejecuta el embudo', async () => {
        // Regresión: con run existente y passedCount=0 el botón del estado
        // vacío decía «Actualizar selección» pero lanzaba handleGenerateRun.
        generateFunnelRunNow.mockResolvedValue({ passed_count: 2, universe_size: 500 });
        generateEnhancedProPicksWithRun.mockResolvedValue(result([pick()], { passedCount: 2 }));
        render(<EnhancedProPicksContent initialPicks={[]} generatedAt="2026-10-27" initialPassedCount={0} />);
        expect(screen.getByText('Sin candidatos aptos')).toBeInTheDocument();
        // El «Actualizar selección» del panel lateral ya no existe (#7973:
        // «Aplicar filtros» relee la selección); el estado vacío solo
        // ofrece generar.
        expect(screen.queryAllByRole('button', { name: 'Actualizar selección' })).toHaveLength(0);
        fireEvent.click(screen.getByRole('button', { name: 'Generar selección ahora' }));
        expect(await screen.findByText('#1')).toBeInTheDocument();
        expect(generateFunnelRunNow).toHaveBeenCalledTimes(1);
        expect(generateEnhancedProPicksWithRun).toHaveBeenCalledTimes(1);
    });

    it('run con candidatos pero filtros que excluyen todo sí ofrece «Actualizar» (relee el run)', async () => {
        render(<EnhancedProPicksContent initialPicks={[]} generatedAt="2026-10-27" initialPassedCount={12} />);
        expect(screen.queryByRole('button', { name: 'Generar selección ahora' })).not.toBeInTheDocument();
        // Solo queda el del estado vacío (#7973 quitó el del panel lateral).
        expect(screen.getAllByRole('button', { name: 'Actualizar selección' })).toHaveLength(1);
    });

    it('con run que seleccionó empresas pero filtros que excluyen todo, lo distingue de un embudo vacío', async () => {
        generateEnhancedProPicksWithRun.mockResolvedValue(result([], { passedCount: 12 }));
        render(<EnhancedProPicksContent initialPicks={[]} generatedAt="2026-10-27" initialPassedCount={12} />);
        expect(screen.getByText(/Ninguna acción de la selección del .* cumple los filtros actuales/)).toBeInTheDocument();
        fireEvent.click(screen.getAllByRole('button', { name: 'Actualizar selección' })[0]);
        expect(await screen.findByText(/Consulta completada: 0 empresas con estos filtros\. El último embudo sí seleccionó 12/)).toBeInTheDocument();
        expect(generateFunnelRunNow).not.toHaveBeenCalled();
    });
});

describe('EnhancedProPicksContent: actualizar y filtros', () => {
    it('no inventa un universo si la consulta omite el total', async () => {
        generateEnhancedProPicksWithRun.mockResolvedValueOnce(result([pick()]));
        render(<EnhancedProPicksContent initialPicks={[pick()]} generatedAt="2026-10-27" initialPassedCount={1} initialUniverseSize={180} />);
        fireEvent.click(screen.getByRole('button', { name: /Aplicar filtros/ }));
        expect(await screen.findByText('Selección consultada: 1 empresa.')).toBeInTheDocument();
        expect(screen.getByText('Top 1 para investigar')).toBeInTheDocument();
        expect(screen.queryByText(/Universo de esta ejecución|El embudo dejó|undefined/)).not.toBeInTheDocument();
    });

    it('keeps the universe and date paired on initial render and refresh', async () => {
        generateEnhancedProPicksWithRun.mockResolvedValueOnce(result([pick()], { runAsOf: '2026-11-01T10:00:00Z', universeSize: 250 }))
            .mockResolvedValueOnce(result([], { runAsOf: null, universeSize: null }));
        render(<EnhancedProPicksContent initialPicks={[pick()]} generatedAt="2026-10-27T10:00:00Z" initialUniverseSize={180} />);
        const original = screen.getByText('Universo de esta ejecución: 180 empresas');
        expect(original.parentElement).toHaveTextContent(/Corte del embudo:/);
        const originalDate = screen.getByText(/Corte del embudo:/).textContent;
        // «Actualizar selección» ya no existe (#7973): la relectura es «Aplicar filtros».
        fireEvent.click(screen.getByRole('button', { name: /Aplicar filtros/ }));
        const refreshed = await screen.findByText('Universo de esta ejecución: 250 empresas');
        expect(refreshed.parentElement).toHaveTextContent(/Corte del embudo:/);
        expect(screen.getByText(/Corte del embudo:/).textContent).not.toBe(originalDate);
        expect(screen.queryByText('Universo de esta ejecución: 180 empresas')).not.toBeInTheDocument();
        fireEvent.click(screen.getByRole('button', { name: /Aplicar filtros/ }));
        await waitFor(() => expect(screen.queryByText(/Universo de esta ejecución:/)).not.toBeInTheDocument());
        expect(screen.queryByText(/Corte del embudo:/)).not.toBeInTheDocument();
    });

    it.each(['not-a-date', '2026-02-30', '2026-02-29T10:00:00Z', '2026-01-19T24:00:00Z'])('hides the universe for an invalid run date: %s', (generatedAt) => {
        render(<EnhancedProPicksContent initialPicks={[pick()]} generatedAt={generatedAt} initialUniverseSize={180} />);
        expect(screen.queryByText(/Universo de esta ejecución/)).not.toBeInTheDocument();
        expect(screen.queryByText(/Corte del embudo:/)).not.toBeInTheDocument();
    });

    it('does not print a normalized date in the empty result explanation', () => {
        render(<EnhancedProPicksContent initialPicks={[]} generatedAt="2026-02-30" initialPassedCount={0} initialUniverseSize={180} />);
        expect(screen.getByText('No se pudo verificar la fecha de esta ejecución.')).toBeInTheDocument();
        expect(screen.queryByText(/Universo de esta ejecución/)).not.toBeInTheDocument();
    });

    it('accepts a leap day and an explicit offset', () => {
        render(<EnhancedProPicksContent initialPicks={[pick()]} generatedAt="2024-02-29T10:00:00.123456+01:00" initialUniverseSize={180} />);
        expect(screen.getByText('Universo de esta ejecución: 180 empresas').parentElement).toHaveTextContent(/Corte del embudo:/);
    });

    it('Aplicar filtros consulta con los filtros por defecto y no avisa si el run no cambia', async () => {
        generateEnhancedProPicksWithRun.mockResolvedValue(result([pick(), pick({ symbol: 'MSFT' })], { runAsOf: '2026-10-27' }));
        const onRunUpdated = vi.fn();
        render(<EnhancedProPicksContent initialPicks={[pick()]} generatedAt="2026-10-27" onRunUpdated={onRunUpdated} />);
        fireEvent.click(screen.getByRole('button', { name: /Aplicar filtros/ }));
        expect(await screen.findByText('Top 2 para investigar')).toBeInTheDocument();
        expect(generateEnhancedProPicksWithRun).toHaveBeenCalledWith({
            timePeriod: 'month',
            limit: 20,
            minScore: 70,
            sector: 'all',
            sortBy: 'score',
        });
        expect(onRunUpdated).not.toHaveBeenCalled();
    });

    it('un segundo clic mientras hay una consulta en curso no lanza otra', async () => {
        let resolve!: (v: unknown) => void;
        generateEnhancedProPicksWithRun.mockReturnValue(new Promise((r) => (resolve = r)));
        render(<EnhancedProPicksContent initialPicks={[pick()]} generatedAt="2026-10-27" />);
        // «Actualizar selección» ya no existe (#7973): la relectura es
        // «Aplicar filtros», que no se deshabilita en carga pero la consulta
        // se guarda con el ref requestInFlight (segundo clic no-op).
        const button = screen.getByRole('button', { name: /Aplicar filtros/ });
        fireEvent.click(button);
        fireEvent.click(button);
        expect(generateEnhancedProPicksWithRun).toHaveBeenCalledTimes(1);
        await act(async () => resolve(result([pick()])));
        expect(await screen.findByText(/Selección consultada: 1 empresa/)).toBeInTheDocument();
        expect(button).toBeEnabled();
    });

    it('si la consulta falla conserva los resultados anteriores y permite reintentar', async () => {
        generateEnhancedProPicksWithRun.mockRejectedValueOnce(new Error('timeout'));
        render(<EnhancedProPicksContent initialPicks={[pick()]} generatedAt="2026-10-27" />);
        fireEvent.click(screen.getByRole('button', { name: /Aplicar filtros/ }));
        expect(await screen.findByText('No se pudo actualizar la selección. Los resultados anteriores se conservan.')).toBeInTheDocument();
        expect(screen.getByText('AAPL')).toBeInTheDocument();
        generateEnhancedProPicksWithRun.mockResolvedValueOnce(result([pick(), pick({ symbol: 'KO' })]));
        fireEvent.click(screen.getByRole('button', { name: 'Reintentar' }));
        expect(await screen.findByText('Top 2 para investigar')).toBeInTheDocument();
        expect(screen.queryByText(/No se pudo actualizar la selección/)).not.toBeInTheDocument();
    });

    it('si la consulta no responde en 60 s declara el error y conserva los resultados (A14)', async () => {
        vi.useFakeTimers();
        try {
            generateEnhancedProPicksWithRun.mockReturnValue(new Promise(() => {}));
            render(<EnhancedProPicksContent initialPicks={[pick()]} generatedAt="2026-10-27" />);
            fireEvent.click(screen.getByRole('button', { name: /Aplicar filtros/ }));
            await act(async () => { vi.advanceTimersByTime(60_000); });
            expect(screen.getByText('No se pudo actualizar la selección. Los resultados anteriores se conservan.')).toBeInTheDocument();
            expect(screen.getByText('AAPL')).toBeInTheDocument();
        } finally {
            vi.useRealTimers();
        }
    });

    it('Aplicar filtros consulta y el texto de cabecera refleja los filtros aplicados, no el borrador', async () => {
        generateEnhancedProPicksWithRun.mockResolvedValue(result([pick()]));
        render(<EnhancedProPicksContent initialPicks={[pick()]} generatedAt="2026-10-27" />);
        fireEvent.click(screen.getByRole('button', { name: /Aplicar filtros/ }));
        expect(await screen.findByText(/Selección consultada: 1 empresa/)).toBeInTheDocument();
        expect(screen.getByText(/puntuación mínima de 70/)).toBeInTheDocument();
    });
});

describe('EnhancedProPicksContent: seguir en watchlist', () => {
    it('añade a la watchlist sin navegar, avisa y es un toggle: volver a pulsar quita', async () => {
        addToWatchlist.mockResolvedValue({ success: true });
        removeFromWatchlist.mockResolvedValue({ success: true });
        render(<EnhancedProPicksContent initialPicks={[pick()]} generatedAt="2026-10-27" />);
        // El botón ya no vive dentro del <Link> de la tarjeta (#7973):
        // es un toggle fuera del enlace, con aria-pressed.
        const button = screen.getByRole('button', { name: 'Seguir' });
        fireEvent.click(button);
        await vi.waitFor(() => expect(toastSuccess).toHaveBeenCalledWith('AAPL añadido a la watchlist'));
        expect(addToWatchlist).toHaveBeenCalledWith('AAPL', 'Apple Inc');
        expect(screen.getByRole('button', { name: 'Siguiendo' })).toBeEnabled();
        expect(screen.getByRole('button', { name: 'Siguiendo' })).toHaveAttribute('aria-pressed', 'true');
        fireEvent.click(screen.getByRole('button', { name: 'Siguiendo' }));
        await vi.waitFor(() => expect(removeFromWatchlist).toHaveBeenCalledWith('AAPL'));
        await vi.waitFor(() => expect(toastSuccess).toHaveBeenCalledWith('AAPL eliminado de la watchlist'));
        // findByRole: la actualización de estado del toggle es asíncrona;
        // esperar a que el botón vuelva a «Seguir» en vez de leerlo en el
        // mismo tick en que se resolvió el aviso.
        const unfollowed = await screen.findByRole('button', { name: 'Seguir' });
        expect(unfollowed).toBeEnabled();
        expect(unfollowed).toHaveAttribute('aria-pressed', 'false');
    });

    it('si el servidor dice que no, o lanza, avisa del error y se puede volver a intentar', async () => {
        addToWatchlist.mockResolvedValueOnce({ success: false });
        render(<EnhancedProPicksContent initialPicks={[pick()]} generatedAt="2026-10-27" />);
        const button = screen.getByRole('button', { name: 'Seguir' });
        fireEvent.click(button);
        await vi.waitFor(() => expect(toastError).toHaveBeenCalledWith('No se pudo añadir a la watchlist'));
        expect(button).toBeEnabled();
        addToWatchlist.mockRejectedValueOnce(new Error('x'));
        fireEvent.click(button);
        await vi.waitFor(() => expect(toastError).toHaveBeenCalledTimes(2));
        expect(toastSuccess).not.toHaveBeenCalled();
    });

    it('marca de inicio como Siguiendo (toggle habilitado) cualquier ticker recibido en initialFollowedSymbols', () => {
        render(
            <EnhancedProPicksContent
                initialPicks={[pick({ symbol: 'NVDA', company: 'NVIDIA' }), pick({ symbol: 'AAPL', company: 'Apple Inc' })]}
                initialFollowedSymbols={['nvda']}
                generatedAt="2026-10-27"
            />,
        );
        // «Seguir» ya no se deshabilita al seguir (#7973: es un toggle).
        const following = screen.getByRole('button', { name: 'Siguiendo' });
        expect(following).toBeEnabled();
        expect(following).toHaveAttribute('aria-pressed', 'true');
        const follow = screen.getByRole('button', { name: 'Seguir' });
        expect(follow).toBeEnabled();
        expect(follow).toHaveAttribute('aria-pressed', 'false');
    });
});

describe('EnhancedProPicksContent: probar con puntuación mínima 50', () => {
    it('con candidatos y mínimo 70 ofrece 50; pulsarlo consulta con 50 y actualiza el filtro y el corte aplicado', async () => {
        generateEnhancedProPicksWithRun.mockResolvedValue(result([], { passedCount: 12 }));
        render(<EnhancedProPicksContent initialPicks={[]} generatedAt="2026-10-27" initialPassedCount={12} />);
        fireEvent.click(screen.getByRole('button', { name: /Probar con puntuación mínima 50/i }));
        await vi.waitFor(() => expect(generateEnhancedProPicksWithRun).toHaveBeenCalledWith(expect.objectContaining({ minScore: 50 })));
        await vi.waitFor(() => expect(screen.queryByRole('button', { name: /Probar con puntuación mínima 50/i })).toBeNull());
        expect(screen.getByRole('slider', { name: /Puntuación mínima/i })).toHaveAttribute('aria-valuenow', '50');
        expect(screen.getByText(/Ninguna acción de la selección del .*50/)).toBeInTheDocument();
        fireEvent.click(screen.getByRole('button', { name: /Aplicar filtros/ }));
        await vi.waitFor(() => expect(generateEnhancedProPicksWithRun).toHaveBeenCalledTimes(2));
        expect(generateEnhancedProPicksWithRun).toHaveBeenLastCalledWith(expect.objectContaining({ minScore: 50 }));
    });

    it('sin candidatos del embudo no ofrece bajar la puntuación', () => {
        render(<EnhancedProPicksContent initialPicks={[]} generatedAt="2026-10-27" initialPassedCount={0} />);
        expect(screen.getByRole('slider', { name: /Puntuación mínima/i })).toHaveAttribute('aria-valuenow', '70');
        expect(screen.queryByRole('button', { name: /Probar con puntuación mínima 50/i })).toBeNull();
    });
});

describe('EnhancedProPicksContent: leyenda y «por qué» (a9-ux P1)', () => {
    it('con picks: leyenda de grados tras la (i), y cada tarjeta dice por qué es pick', () => {
        render(
            <EnhancedProPicksContent
                initialPicks={[pick()]}
                generatedAt="2026-10-27T10:00:00Z"
                initialPassedCount={1}
            />,
        );
        expect(screen.queryByText(/Grados: A \(verde\)/)).not.toBeInTheDocument();
        fireEvent.click(screen.getByRole('button', { name: /Más información/ }));
        expect(screen.getByText(/Grados: A \(verde\)/)).toBeInTheDocument();
        expect(screen.getByText(/n\/d\* = sin datos/)).toBeInTheDocument();
        expect(screen.getByText('Por qué aparece en la lista')).toBeInTheDocument();
        expect(screen.getByText(/Lista para investigar, no para comprar/)).toBeInTheDocument();
    });
});
