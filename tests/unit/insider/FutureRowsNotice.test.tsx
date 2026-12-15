import { render, screen } from '@testing-library/react';
import { renderToReadableStream } from 'react-dom/server';
import { afterEach, describe, expect, it, vi } from 'vitest';

const api = vi.hoisted(() => ({ feed: vi.fn(), operations: vi.fn(), locale: 'es' }));
vi.mock('next/headers', () => ({ cookies: async () => ({ get: () => ({ value: api.locale }) }), headers: async () => new Headers() }));
vi.mock('@/lib/auth/require-user', () => ({ requireAuthenticatedUser: async () => ({ id: 'u1' }) }));
vi.mock('next/navigation', () => ({ useRouter: () => ({ refresh: vi.fn() }) }));
vi.mock('@/lib/actions/insider.actions', () => ({
    getInsiderFeed: api.feed,
    getInsiderOperations: api.operations,
    getInsiderSignals: async () => null,
    getInsiderFilings: async () => null,
}));
vi.mock('@/components/insider/PoliticiansListSection', () => ({ loadPoliticiansSection: async () => null }));
vi.mock('@/components/insider/InsiderSignalsView', () => ({ default: () => null }));

import InsiderPage from '@/app/(root)/insider/page';
import { LocaleProvider } from '@/lib/i18n/client';

async function openPage(locale: 'es' | 'en', feed: number | null, operations: number | null, ticker?: string) {
    api.locale = locale;
    if (feed === null) api.feed.mockRejectedValue(new Error('feed unavailable'));
    else api.feed.mockResolvedValue({
        status: 'ok', days: 30, side: 'sell', excluded_future_rows: feed,
        totals: { buy_count: 0, sell_count: 1, buy_value: 0, sell_value: 10 },
        clusters: [], c_suite_buys: [], transactions: [{
            ticker: 'AAPL', insider: 'Doe Jane', role: 'Officer', side: 'venta', date: '2026-10-25',
            form: '4', shares: 1, price: 10, value: 10, currency: 'USD', accession_number: 'test',
        }],
    });
    if (operations === null) api.operations.mockRejectedValue(new Error('operations unavailable'));
    else api.operations.mockResolvedValue({
        status: 'ok', days: 365, as_of: '2026-09-01', excluded_future_rows: operations,
        companies: [], companies_without_data: [],
    });
    const page = await InsiderPage({ searchParams: Promise.resolve({ lado: 'sell', dias: '30', ticker }) });
    // The notice sits in the async feed below Suspense, not in the shell.
    const stream = await renderToReadableStream(<LocaleProvider locale={locale}>{page}</LocaleProvider>);
    await stream.allReady;
    const view = render(<div />);
    view.container.firstElementChild!.innerHTML = await new Response(stream).text();
}

function futureNotices() {
    return screen.queryAllByRole('status').filter((status) =>
        /excluidas por fecha futura|future-dated transactions excluded/i.test(status.textContent ?? ''),
    );
}

afterEach(() => {
    vi.clearAllMocks();
    vi.useRealTimers();
});

describe('/insider: un aviso de fechas futuras para dos lecturas independientes', () => {
    it.each([
        { locale: 'es', feed: 2, operations: null, text: 'Histórico · Operaciones excluidas por fecha futura: 2.' },
        { locale: 'en', feed: 1, operations: 0, text: 'Activity feed · Future-dated transactions excluded: 1.' },
        { locale: 'es', feed: null, operations: 1, text: 'Agregado por empresa · Operaciones excluidas por fecha futura: 1.' },
        { locale: 'en', feed: 0, operations: 2, text: 'Company totals · Future-dated transactions excluded: 2.' },
        { locale: 'es', feed: 3, operations: 2, text: 'Histórico y agregado · Operaciones excluidas por fecha futura: al menos 3.' },
        { locale: 'en', feed: 2, operations: 3, text: 'Activity feed and company totals · Future-dated transactions excluded: at least 3.' },
        { locale: 'es', feed: 2, operations: 2, text: 'Histórico y agregado · Operaciones excluidas por fecha futura: al menos 2.' },
    ] as const)('conserva el ámbito sin sumar ni duplicar: %s', async ({ locale, feed, operations, text }) => {
        await openPage(locale, feed, operations);
        expect(api.feed).toHaveBeenCalledWith('sell', 30);
        expect(api.operations).toHaveBeenCalledWith(365);
        const notices = futureNotices();
        expect(notices).toHaveLength(1);
        expect(notices[0]).toBeVisible();
        expect(notices[0].textContent).toBe(text);
    });

    it('un corte anterior y el cambio de día local no convierten una fecha civil en una exclusión', async () => {
        vi.useFakeTimers({ toFake: ['Date'] });
        vi.setSystemTime(new Date('2026-10-25T00:30:00+02:00'));
        await openPage('es', 0, 0);
        expect(screen.getByText('25 oct 2026')).toBeVisible();
        expect(futureNotices()).toHaveLength(0);
    });

    it('la ficha por ticker no consulta ni reutiliza los recuentos generales', async () => {
        await openPage('es', 2, 3, 'AAPL');
        expect(api.feed).not.toHaveBeenCalled();
        expect(api.operations).not.toHaveBeenCalled();
        expect(futureNotices()).toHaveLength(0);
    });
});
