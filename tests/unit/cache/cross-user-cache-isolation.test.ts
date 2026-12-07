/**
 * Aislamiento entre usuarios de las caches en memoria del front.
 *
 * requestCache/cachedFetch son un Map POR PROCESO compartido por todos los
 * usuarios del servidor: la unica barrera es la clave. Estas sondas llaman a
 * la misma accion como dos usuarios distintos en el mismo proceso y exigen
 * que el segundo reciba SUS datos (fetch nuevo), no los cacheados del
 * primero. Una clave sin userId hace fallar la sonda.
 */
import { beforeEach, describe, expect, it, vi } from 'vitest';

const { user, researchRequest } = vi.hoisted(() => ({
    user: vi.fn(),
    researchRequest: vi.fn(),
}));

vi.mock('@/lib/auth/require-user', () => ({ requireAuthenticatedUser: user }));
vi.mock('@/lib/research/client', () => ({ researchRequest }));

let currentUser = 'user-A';

beforeEach(() => {
    vi.resetModules();
    vi.clearAllMocks();
    currentUser = 'user-A';
    user.mockImplementation(async () => ({ id: currentUser }));
});

describe('aislamiento de cachedFetch entre usuarios', () => {
    it('getPortfolioTransactions: B no recibe las transacciones cacheadas de A', async () => {
        researchRequest.mockImplementation(async () => ({
            items: [{ id: `tx-${currentUser}`, ticker: 'MSFT', action: 'buy', quantity: 1, price: 1, trade_date: '2024-01-01' }],
            total: 1,
        }));
        const { getPortfolioTransactions } = await import('@/lib/actions/portfolio.actions');

        const a = await getPortfolioTransactions('user-A');
        expect(a[0]._id).toBe('tx-user-A');

        currentUser = 'user-B';
        const b = await getPortfolioTransactions('user-B');
        expect(b[0]._id).toBe('tx-user-B');
        // La lectura de B fue de verdad al backend: no sirvio la cache de A.
        expect(researchRequest).toHaveBeenCalledTimes(2);
    });

    it('getUserAlerts: B no recibe las reglas cacheadas de A', async () => {
        researchRequest.mockImplementation(async () => [{
            id: `rule-${currentUser}`,
            rule_type: 'price',
            condition: {},
            metadata: { ticker: 'MSFT' },
        }]);
        const { getUserAlerts } = await import('@/lib/actions/alerts.actions');

        const a = await getUserAlerts();
        expect(JSON.stringify(a)).toContain('rule-user-A');

        currentUser = 'user-B';
        const b = await getUserAlerts();
        expect(JSON.stringify(b)).toContain('rule-user-B');
        expect(JSON.stringify(b)).not.toContain('rule-user-A');
        expect(researchRequest).toHaveBeenCalledTimes(2);
    });

    it('getInsiderSignals: B no recibe las senales cacheadas de A', async () => {
        researchRequest.mockImplementation(async () => ({ marker: `sig-${currentUser}` }));
        const { getInsiderSignals } = await import('@/lib/actions/insider.actions');

        const a = await getInsiderSignals('MSFT');
        expect(JSON.stringify(a)).toContain('sig-user-A');

        currentUser = 'user-B';
        const b = await getInsiderSignals('MSFT');
        expect(JSON.stringify(b)).toContain('sig-user-B');
        expect(researchRequest).toHaveBeenCalledTimes(2);
    });

    it('getTelegramStatus: B no recibe el estado cacheado de A', async () => {
        researchRequest.mockImplementation(async () => ({ configured: true, marker: `tg-${currentUser}` }));
        const { getTelegramStatus } = await import('@/lib/actions/telegram.actions');

        const a = await getTelegramStatus();
        expect(JSON.stringify(a)).toContain('tg-user-A');

        currentUser = 'user-B';
        const b = await getTelegramStatus();
        expect(JSON.stringify(b)).toContain('tg-user-B');
        expect(researchRequest).toHaveBeenCalledTimes(2);
    });
});
