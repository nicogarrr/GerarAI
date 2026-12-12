import { beforeEach, describe, expect, it, vi } from 'vitest';

// Fetchers cliente de las lecturas de la ficha migradas de server actions a
// route handlers GET: URL exacta (ticker codificado), contrato {data, error}
// y degradación por lanzo (los componentes degradan como cuando la action
// rechazaba).

import { fetchLatestThesisJob } from '@/lib/research/thesis-jobs-fetch';
import { fetchChartEvents } from '@/lib/research/chart-events-fetch';
import { fetchAiAvailability } from '@/lib/ai/ai-availability-fetch';

const fetchMock = vi.fn();
vi.stubGlobal('fetch', fetchMock);

const jsonResponse = (body: unknown, status = 200) =>
    new Response(JSON.stringify(body), { status, headers: { 'content-type': 'application/json' } });

beforeEach(() => fetchMock.mockReset());

describe('fetchLatestThesisJob', () => {
    it('pide GET con el ticker codificado y devuelve data (o null)', async () => {
        const job = { id: 71, ticker: 'CGEO.L', status: 'running' };
        fetchMock.mockResolvedValue(jsonResponse({ data: job, error: null }));
        expect(await fetchLatestThesisJob('CGEO.L')).toEqual(job);
        expect(fetchMock).toHaveBeenCalledWith('/api/companies/CGEO.L/thesis-jobs/latest', expect.objectContaining({ cache: 'no-store', signal: expect.any(AbortSignal) }));
        fetchMock.mockResolvedValue(jsonResponse({ data: null, error: null }));
        expect(await fetchLatestThesisJob('KO')).toBeNull();
    });

    it('error de sección o HTTP lanza (el botón entra en recuperación como antes)', async () => {
        fetchMock.mockResolvedValueOnce(jsonResponse({ data: null, error: 'ui.sectionError.network' }));
        await expect(fetchLatestThesisJob('KO')).rejects.toThrow();
        fetchMock.mockResolvedValueOnce(jsonResponse({}, 500));
        await expect(fetchLatestThesisJob('KO')).rejects.toThrow();
    });
});

describe('fetchLatestThesisJob (codificación del ticker)', () => {
    it('BRK/B viaja codificado: /api/companies/BRK%2FB/thesis-jobs/latest', async () => {
        fetchMock.mockResolvedValue(jsonResponse({ data: null, error: null }));
        await fetchLatestThesisJob('BRK/B');
        expect(fetchMock).toHaveBeenCalledWith('/api/companies/BRK%2FB/thesis-jobs/latest', expect.anything());
        expect(fetchMock.mock.calls[0][0]).not.toContain('BRK/B');
    });
});

describe('fetchChartEvents', () => {
    it('pide GET con ticker y rango codificados y devuelve data', async () => {
        const events = { events: [], averageCost: null, firstBuyDate: null, holdingNotice: null, eventsNotice: null, target: 70, targetCurrency: 'USD' };
        fetchMock.mockResolvedValue(jsonResponse({ data: events, error: null }));
        expect(await fetchChartEvents('CGEO.L', '2026-01-01', '2026-02-01')).toEqual(events);
        const url = fetchMock.mock.calls[0][0] as string;
        // A15: plazo cliente acotado, como ai-availability (sin signal, un
        // Next/proxy colgado dejaba la promesa pendiente para siempre).
        expect(fetchMock.mock.calls[0][1]).toEqual(expect.objectContaining({ cache: 'no-store', signal: expect.any(AbortSignal) }));
        expect(url.startsWith('/api/companies/CGEO.L/chart-events?')).toBe(true);
        expect(url).toContain('desde=2026-01-01');
        expect(url).toContain('hasta=2026-02-01');
    });

    it('BRK/B viaja codificado: /api/companies/BRK%2FB/chart-events?...', async () => {
        fetchMock.mockResolvedValue(jsonResponse({ data: { events: [] }, error: null }));
        await fetchChartEvents('BRK/B', '2026-01-01', '2026-02-01');
        const url = fetchMock.mock.calls[0][0] as string;
        expect(url.startsWith('/api/companies/BRK%2FB/chart-events?')).toBe(true);
        expect(url).not.toContain('BRK/B');
    });

    it('error de sección o HTTP lanza (el gráfico se queda sin eventos, como antes)', async () => {
        fetchMock.mockResolvedValueOnce(jsonResponse({ data: null, error: 'ui.sectionError.server' }));
        await expect(fetchChartEvents('KO', '2026-01-01', '2026-02-01')).rejects.toThrow();
        fetchMock.mockResolvedValueOnce(jsonResponse({}, 401));
        await expect(fetchChartEvents('KO', '2026-01-01', '2026-02-01')).rejects.toThrow();
    });
});

describe('fetchAiAvailability', () => {
    it('pide GET con la feature y devuelve data', async () => {
        // Estado coherente con can_start: 'off' con can_start true lo rechaza la
        // validacion de fetchAiAvailability (#8065); resets_at se normaliza a null.
        const availability = { feature: 'thesis', state: 'unverified', can_start: true, reason: 'not_probed', retry_after_seconds: null, resets_at: null };
        fetchMock.mockResolvedValue(jsonResponse({ data: availability, error: null }));
        expect(await fetchAiAvailability('thesis')).toEqual(availability);
        expect(fetchMock).toHaveBeenCalledWith('/api/ai/availability?feature=thesis', expect.objectContaining({ cache: 'no-store' }));
    });

    it('la feature viaja codificada en la query (defensa en profundidad)', async () => {
        fetchMock.mockResolvedValue(jsonResponse({ data: null, error: 'x' }));
        await expect(fetchAiAvailability('a&b' as never)).rejects.toThrow();
        expect(fetchMock).toHaveBeenCalledWith('/api/ai/availability?feature=a%26b', expect.anything());
    });

    it('error de sección, 400 u otro HTTP lanza (el hook marca failed como antes)', async () => {
        fetchMock.mockResolvedValueOnce(jsonResponse({ data: null, error: 'ui.sectionError.server' }));
        await expect(fetchAiAvailability('chat')).rejects.toThrow();
        fetchMock.mockResolvedValueOnce(jsonResponse({}, 400));
        await expect(fetchAiAvailability('chat')).rejects.toThrow();
    });
});
