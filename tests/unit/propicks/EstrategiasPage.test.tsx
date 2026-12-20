import { fireEvent, render, screen, within } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

import Page from '@/app/(root)/propicks/estrategias/page';
import { createFormatters } from '@/lib/format';
import { createTranslator } from '@/lib/i18n/translate';

const getStrategyVerdicts = vi.hoisted(() => vi.fn());
const runStrategyAudit = vi.hoisted(() => vi.fn());
vi.mock('@/lib/actions/strategy-lab.actions', () => ({ getStrategyVerdicts, runStrategyAudit }));
vi.mock('@/lib/i18n/server', () => ({
    getT: async () => createTranslator('es'),
    getFormat: async () => createFormatters('es'),
}));
vi.mock('@/components/layout/HubChildren', () => ({ HubChildren: () => null }));
vi.mock('@/components/research/FinancialGoalsPanel', () => ({ FinancialGoalsPanel: () => null }));

async function emptyState(panel?: unknown, canRun?: boolean) {
    getStrategyVerdicts.mockResolvedValueOnce({ count: 0, verdicts: [], panel, puede_ejecutar: canRun });
    render(await Page());
    const card = screen.getByTestId('audit-empty');
    expect(screen.queryByTestId('strategy-comparison')).toBeNull();
    expect(screen.queryByTestId('strategy-audit-card')).toBeNull();
    expect(within(card).getByRole('link')).toHaveAttribute('href', '/propicks?tab=backtest');
    return card;
}

describe('Estrategia sin veredictos', () => {
    it('datos listos: muestra las sesiones y ambas fechas, sin prometer una auditoría', async () => {
        const card = await emptyState({
            estado: 'listo', faltan: [], sesiones_comunes: 1753, desde: '2019-12-10', hasta: '2026-12-11',
        }, true);
        expect(card).toHaveTextContent(/datos listos.*sin veredicto/i);
        expect(card).toHaveTextContent(/1\.753 sesiones comunes.*10 dic 2019.*11 dic 2026/);
        // Qué falta, cuándo y frescura: sin inventar veredicto ni fecha.
        expect(card).toHaveTextContent(/Todavía no se ha ejecutado la auditoría/);
        expect(card).toHaveTextContent(/Puedes lanzar la auditoría desde esta página/);
        expect(within(card).getByRole('button', { name: /Ejecutar auditoría ahora/ })).toBeInTheDocument();
        expect(card).toHaveTextContent(/Última sesión común: 11 dic 2026/);
        expect(card).not.toHaveTextContent(/comprobaciones|fallos/i);
    });

    it.each([['DTB3'], ['GLD', 'DTB3'], ['GLD']].map((faltan) => ({ faltan })))(
        'solo explica que están los ocho ETF cuando falta únicamente DTB3: $faltan', async ({ faltan }) => {
            const card = await emptyState({ estado: 'datos_pendientes', faltan });
            expect(card).toHaveTextContent(faltan.join(', '));
            expect(card.textContent?.includes('DTB3')).toBe(faltan.includes('DTB3'));
            fireEvent.click(within(card).getByRole('button', { name: /estado de la auditoría/i }));
            const tip = await screen.findByRole('dialog');
            expect(tip.textContent?.includes('Los 8 ETF ya están')).toBe(faltan.length === 1 && faltan[0] === 'DTB3');
        },
    );

    it('no atribuye un problema de fechas a una respuesta incompleta', async () => {
        const card = await emptyState({ estado: 'listo', faltan: [] });
        expect(card).toHaveTextContent(createTranslator('es')('propicks.audit.empty'));
        expect(card).not.toHaveTextContent(/fechas|sesiones|DTB3/i);
    });

    it('las sesiones no coinciden: no confunde el marcador con una serie', async () => {
        const card = await emptyState({ estado: 'datos_pendientes', faltan: ['fechas_comunes'] });
        expect(card).toHaveTextContent(/sesiones/i);
        expect(card).not.toHaveTextContent(/fechas_comunes|DTB3/);
    });

    it.each([false, undefined])('no ofrece ejecutar si el servidor no lo confirma (%s)', async (canRun) => {
        const card = await emptyState({
            estado: 'listo', faltan: [], sesiones_comunes: 1753, desde: '2019-12-10', hasta: '2026-12-11',
        }, canRun);
        expect(within(card).queryByTestId('strategy-audit-run')).toBeNull();
        expect(card).not.toHaveTextContent(/Puedes lanzar la auditoría/);
        expect(card).toHaveTextContent(canRun === false ? /desactivada/ : /no se ha podido confirmar si se puede ejecutar/i);
    });

    it('sin panel pero con ejecucion confirmada, el vacio no es callejon sin salida', async () => {
        const card = await emptyState(undefined, true);
        expect(within(card).getByTestId('strategy-audit-run')).toBeInTheDocument();
    });

    it('no ofrece ejecutar mientras el propio panel informa que faltan datos', async () => {
        const card = await emptyState({ estado: 'datos_pendientes', faltan: ['DTB3'] }, true);
        expect(within(card).queryByTestId('strategy-audit-run')).toBeNull();
    });

    it('el botón dispara la auditoría y declara las series que faltan sin inventar veredicto', async () => {
        runStrategyAudit.mockResolvedValueOnce({ estado: 'datos_pendientes', faltan: ['DTB3'] });
        const card = await emptyState({ estado: 'listo', faltan: [], sesiones_comunes: 1753, desde: '2019-12-10', hasta: '2026-12-11' }, true);
        fireEvent.click(within(card).getByTestId('strategy-audit-run'));
        expect(await within(card).findByRole('status')).toHaveTextContent(/faltan datos para auditar: DTB3/);
        expect(runStrategyAudit).toHaveBeenCalledTimes(1);
    });
});

describe('Estrategia con series rezagadas', () => {
    it('nombra las series por detrás y el motivo: sin clave Tiingo no hay actualización diaria', async () => {
        const card = await emptyState({
            estado: 'listo', faltan: [], sesiones_comunes: 1753,
            desde: '2019-12-10', hasta: '2026-12-07',
            rezagadas: ['EFA', 'EEM'], actualizacion_etf: 'sin_clave_tiingo',
        }, true);
        const note = within(card).getByTestId('strategy-stale-note');
        expect(note).toHaveTextContent(/Datos rezagados/);
        expect(note).toHaveTextContent(/EFA, EEM/);
        expect(note).toHaveTextContent(/clave de Tiingo/);
        expect(card).toHaveTextContent(/se repite sola cada semana/);
    });
});
