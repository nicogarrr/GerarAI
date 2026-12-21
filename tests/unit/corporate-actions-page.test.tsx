// La página es un server component traducido con getT(): lib/i18n/server lee
// la cookie de locale vía next/headers; sin cookie se usa el idioma solicitado.
vi.mock('next/headers', () => ({
    cookies: async () => ({ get: () => undefined }),
    headers: async () => new Headers({ 'accept-language': 'es-ES' }),
}));
import { render, screen } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

/**
 * /corporate-actions: un fallo de red NUNCA se pinta como «0 eventos» (el
 * usuario no puede distinguir motor apagado de nada pendiente), la cuenta
 * respeta el filtro ?ticker y el vacío con ticker nombra el ticker.
 */
const getCorporateActions = vi.fn();
const getCorporateActionsSyncStatus = vi.fn();
vi.mock('@/lib/actions/corporate-actions.actions', () => ({
    getCorporateActions: () => getCorporateActions(),
    getCorporateActionsSyncStatus: () => getCorporateActionsSyncStatus(),
}));
vi.mock('@/lib/backend-offline', () => ({ isBackendUnavailableError: () => true }));
vi.mock('@/components/system/BackendOffline', () => ({ default: () => <p>backend caído</p> }));

let viewProps: Record<string, unknown> = {};
vi.mock('@/components/corporate-actions/CorporateActionsView', () => ({
    default: (props: Record<string, unknown>) => {
        viewProps = props;
        return <p>vista de acciones</p>;
    },
}));

import CorporateActionsPage from '@/app/(root)/corporate-actions/page';

const params = (ticker?: string | string[]) => Promise.resolve(ticker === undefined ? {} : { ticker });

beforeEach(() => {
    viewProps = {};
    getCorporateActions.mockReset();
    getCorporateActionsSyncStatus.mockReset();
    // La página llama a .catch() sobre la promesa: siempre debe ser una promesa.
    getCorporateActionsSyncStatus.mockResolvedValue(null);
});

describe('página de acciones corporativas', () => {
    it('backend caído: pantalla de reintento, nunca «0 eventos» con el motor apagado', async () => {
        getCorporateActions.mockRejectedValue(new Error('ECONNREFUSED'));
        render(await CorporateActionsPage({ searchParams: params() }));
        expect(screen.getByText('backend caído')).toBeInTheDocument();
        expect(screen.queryByText(/0 eventos/)).not.toBeInTheDocument();
    });

    it('la cuenta de la cabecera respeta el filtro ?ticker y pluraliza bien', async () => {
        getCorporateActions.mockResolvedValue([
            { ticker: 'TSLA', in_portfolio: true },
            { ticker: 'AAPL', in_portfolio: false, no_position: false },
        ]);
        const { unmount } = render(await CorporateActionsPage({ searchParams: params() }));
        // Alcance explícito y que cuadra: cartera + fuera = total.
        expect(screen.getByText('1 en tu cartera · 2 en total')).toBeInTheDocument();
        unmount();
        render(await CorporateActionsPage({ searchParams: params('tsla') }));
        expect(screen.getByText('1 evento')).toBeInTheDocument();
        expect(viewProps.ticker).toBe('TSLA');
    });

    it('conserva el evento del ticker exacto aunque exista su alias preferido', async () => {
        const event = { action_type: 'split', effective_date: '2020-05-04', ratio: 2, in_portfolio: true };
        const alias = { ...event, id: 1, ticker: 'FOO', applied: true };
        const exact = { ...event, id: 2, ticker: 'FOO.MC', applied: false };
        const duplicate = { ...exact, id: 3, in_portfolio: false };
        getCorporateActions.mockResolvedValue([alias, exact, duplicate]);

        const { unmount } = render(await CorporateActionsPage({ searchParams: params('foo.mc') }));
        expect(screen.getByText('1 evento')).toBeInTheDocument();
        expect(viewProps.initialActions).toEqual([exact]);

        unmount();
        render(await CorporateActionsPage({ searchParams: params() }));
        expect(viewProps.initialActions).toEqual([alias]);
    });

    it('acepta la misma empresa repetida sin ampliar el alcance', async () => {
        getCorporateActions.mockResolvedValue([{ ticker: 'FOO&B' }, { ticker: 'AAPL' }]);
        render(await CorporateActionsPage({ searchParams: params([' foo&b ', 'FOO&B']) }));
        expect(viewProps.ticker).toBe('FOO&B');
        expect(screen.getByText('1 evento')).toBeVisible();
        expect(screen.getByRole('link', { name: 'Volver a FOO&B' })).toHaveAttribute('href', '/research/FOO%26B');
    });

    it.each([['AAPL', 'MSFT'], ['AAPL', ' '], ['']])('un filtro ambiguo o vacío no abre otra empresa ni lee eventos (%s, %s)', async (...query) => {
        getCorporateActions.mockResolvedValue([{ ticker: 'AAPL' }]);
        render(await CorporateActionsPage({ searchParams: params(query.length === 1 ? query[0] : query) }));
        expect(screen.getByRole('alert')).toHaveTextContent('El enlace debe indicar una sola empresa.');
        expect(screen.getByRole('link', { name: 'Abrir sin filtro de empresa' })).toHaveAttribute('href', '/corporate-actions');
        expect(screen.queryByText('vista de acciones')).not.toBeInTheDocument();
        expect(getCorporateActions).not.toHaveBeenCalled();
        expect(getCorporateActionsSyncStatus).not.toHaveBeenCalled();
    });

    it('vacío con ?ticker: el mensaje nombra el ticker y enlaza de vuelta a su ficha', async () => {
        getCorporateActions.mockResolvedValue([{ ticker: 'AAPL' }]);
        render(await CorporateActionsPage({ searchParams: params('TSLA') }));
        expect(viewProps.emptyMessage).toBe('Sin eventos pendientes de TSLA.');
        expect(screen.getByRole('link', { name: 'Volver a TSLA' })).toHaveAttribute('href', '/research/TSLA');
    });

    it('vacío sin ticker: consulta el estado de importaciones para explicar el vacío', async () => {
        getCorporateActions.mockResolvedValue([]);
        getCorporateActionsSyncStatus.mockResolvedValue(null);
        render(await CorporateActionsPage({ searchParams: params() }));
        expect(getCorporateActionsSyncStatus).toHaveBeenCalled();
        expect(typeof viewProps.emptyMessage).toBe('string');
        expect(viewProps.emptyMessage).not.toBe('');
    });

    it('con eventos visibles no consulta el estado de importaciones', async () => {
        getCorporateActions.mockResolvedValue([{ ticker: 'AAPL' }]);
        render(await CorporateActionsPage({ searchParams: params() }));
        expect(getCorporateActionsSyncStatus).not.toHaveBeenCalled();
        expect(viewProps.emptyMessage).toBeUndefined();
    });
});
