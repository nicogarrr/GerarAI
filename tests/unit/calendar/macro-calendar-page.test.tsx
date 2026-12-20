import { renderToReadableStream } from 'react-dom/server';
import { prerender } from 'react-dom/static';
import { t } from '@/lib/i18n/t';
import { getT } from '@/lib/i18n/server';
import { AppError } from '@/lib/types/errors';
vi.mock('next/navigation', () => ({ useRouter: () => ({ refresh: vi.fn() }) }));
// La página es un server component traducido con getT(): lib/i18n/server lee
// la cookie de locale y, si falta, negocia el idioma con Accept-Language.
const request = vi.hoisted(() => ({ locale: '' }));
vi.mock('next/headers', () => ({
    cookies: async () => ({ get: () => request.locale ? { value: request.locale } : undefined }),
    headers: async () => new Headers({ 'accept-language': 'es-ES' }),
}));
import { render, screen, within } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

/**
 * /macro-calendar: fuentes caídas o parciales se declaran (nunca fechas
 * inventadas), el pie de extractos dice lo que hay (Tester 6), la paginación
 * conserva la página de la otra sección y los parámetros basura caen a 1.
 */
const getMacroEvents = vi.fn();
const getEightKDigest = vi.fn();
const getEurostatIndicators = vi.fn();
const getEcbIndicators = vi.fn();
const getCotIndicators = vi.fn();
const getBeaIndicators = vi.fn();
const getCensusIndicators = vi.fn();
const getTreasuryIndicators = vi.fn();
const getSofrIndicators = vi.fn();
const getWorldBankIndicators = vi.fn();
const getOecdIndicators = vi.fn();
const getBlsIndicators = vi.fn();
const getFedLiquidityIndicators = vi.fn();
const getSofrIorbIndicators = vi.fn();
const getCpiEffectsIndicators = vi.fn();
const getTreasuryAuctionsIndicators = vi.fn();
vi.mock('@/lib/actions/macro-calendar.actions', () => ({
    getMacroEvents: (...a: unknown[]) => getMacroEvents(...a),
    getEightKDigest: (...a: unknown[]) => getEightKDigest(...a),
    getEurostatIndicators: (...a: unknown[]) => getEurostatIndicators(...a),
    getEcbIndicators: (...a: unknown[]) => getEcbIndicators(...a),
    getCotIndicators: (...a: unknown[]) => getCotIndicators(...a),
    getBeaIndicators: (...a: unknown[]) => getBeaIndicators(...a),
    getCensusIndicators: (...a: unknown[]) => getCensusIndicators(...a),
    getTreasuryIndicators: (...a: unknown[]) => getTreasuryIndicators(...a),
    getSofrIndicators: (...a: unknown[]) => getSofrIndicators(...a),
    getWorldBankIndicators: (...a: unknown[]) => getWorldBankIndicators(...a),
    getOecdIndicators: (...a: unknown[]) => getOecdIndicators(...a),
    getBlsIndicators: (...a: unknown[]) => getBlsIndicators(...a),
    getFedLiquidityIndicators: (...a: unknown[]) => getFedLiquidityIndicators(...a),
    getSofrIorbIndicators: (...a: unknown[]) => getSofrIorbIndicators(...a),
    getCpiEffectsIndicators: (...a: unknown[]) => getCpiEffectsIndicators(...a),
    getTreasuryAuctionsIndicators: (...a: unknown[]) => getTreasuryAuctionsIndicators(...a),
}));
vi.mock('@/lib/backend-offline', () => ({ isBackendUnavailableError: (error: unknown) => error instanceof Error && ['offline', 'ECONNREFUSED'].includes(error.message) }));

import MacroCalendarPage from '@/app/(root)/macro-calendar/page';

// Render real de servidor: los indicadores son componentes asíncronos.
async function renderPage(query: Record<string, string> = {}) {
    const { prelude: stream } = await prerender(await MacroCalendarPage({ searchParams: Promise.resolve(query) }));
    const view = render(<div />);
    const root = view.container.firstElementChild!;
    root.innerHTML = await new Response(stream).text();
    // innerHTML no ejecuta las instrucciones de streaming de React. Los
    // segmentos tardíos viven en contenedores ocultos; colocarlos donde irían
    // en el navegador permite probar sus roles y contenido final.
    for (const boundary of root.querySelectorAll('template[id^="B:"]')) {
        const segment = root.querySelector(`[hidden][id="S:${boundary.id.slice(2)}"]`);
        if (!segment) continue;
        boundary.replaceWith(...segment.childNodes);
        segment.remove();
    }
    return view;
}

const macroOk = (over: object = {}) => ({
    status: 'ok', events: [], page: 1, page_size: 10, total: 0, sources: [], ...over,
});
const digestOk = (over: object = {}) => ({
    status: 'ready', reason: null, page: 1, page_size: 5, total: 0, scanned: 0, items: [], ...over,
});
// Dos informes distintos también tienen URL distinta: la vista agrupa por id o por URL SEC.
let documentId = 0;
const entry = (items: object[] = [], over: object = {}) => {
    const id = ++documentId;
    return {
        document_id: id, ticker: 'KO', company: 'Coca-Cola', filed_at: null,
        matching: ['2.02'], source_url: `https://sec.gov/x/${id}`, status: 'ready', reason: null, items, ...over,
    };
};
const excerptItem = { code: '2.02', title: 'Results', excerpts: [{ chunk_id: 'c1', text: 'Net income rose.' }] };

beforeEach(() => {
    request.locale = '';
    documentId = 0;
    getMacroEvents.mockReset();
    getEightKDigest.mockReset();
    getEurostatIndicators.mockReset();
    getEcbIndicators.mockReset();
    getEcbIndicators.mockResolvedValue({ status: 'unavailable', indicators: [] });
    getEurostatIndicators.mockResolvedValue({ status: 'unavailable', indicators: [] });
    getCotIndicators.mockReset();
    getCotIndicators.mockResolvedValue({ status: 'unavailable', indicators: [] });
    getBeaIndicators.mockReset();
    getBeaIndicators.mockResolvedValue({ status: 'unavailable', indicators: [] });
    getCensusIndicators.mockReset();
    getCensusIndicators.mockResolvedValue({ status: 'unavailable', disclaimer: '', indicators: [] });
    getTreasuryIndicators.mockReset();
    getTreasuryIndicators.mockResolvedValue({ status: 'unavailable', indicators: [] });
    getSofrIndicators.mockReset();
    getSofrIndicators.mockResolvedValue({ status: 'unavailable', atribucion: '', aviso_dtcc: '', indicators: [] });
    getWorldBankIndicators.mockReset();
    getWorldBankIndicators.mockResolvedValue({ status: 'unavailable', atribucion: '', indicators: [] });
    getBlsIndicators.mockReset();
    getBlsIndicators.mockResolvedValue({ status: 'unavailable', atribucion: '', indicators: [] });
    getOecdIndicators.mockReset();
    getOecdIndicators.mockResolvedValue({ status: 'unavailable', atribucion: '', indicators: [] });
    getMacroEvents.mockResolvedValue(macroOk());
    getFedLiquidityIndicators.mockReset().mockResolvedValue(null);
    getSofrIorbIndicators.mockReset().mockResolvedValue(null);
    getCpiEffectsIndicators.mockReset().mockResolvedValue(null);
    getTreasuryAuctionsIndicators.mockReset().mockResolvedValue(null);
    getEightKDigest.mockResolvedValue(digestOk());
});

function primaryRetryLinks() {
    return ['macro-title', 'k8-title'].flatMap((id) => {
        const heading = document.getElementById(id);
        const section = heading?.closest('section');
        return section ? within(section).queryAllByRole('link', { name: 'Reintentar' }) : [];
    });
}

describe('página de calendario macro y 8-K', () => {
    it('la agenda y los 8-K se leen antes de que responda cualquiera de los indicadores', async () => {
        const optional = [
            getEurostatIndicators, getEcbIndicators, getCotIndicators, getBeaIndicators,
            getCensusIndicators, getTreasuryIndicators, getSofrIndicators, getWorldBankIndicators,
            getOecdIndicators, getBlsIndicators, getFedLiquidityIndicators, getSofrIorbIndicators,
            getCpiEffectsIndicators, getTreasuryAuctionsIndicators,
        ];
        let release!: (data: null) => void;
        const pending = new Promise<null>((resolve) => { release = resolve; });
        let releaseEurostat!: (data: null) => void;
        const eurostat = new Promise<null>((resolve) => { releaseEurostat = resolve; });
        for (const read of optional) read.mockReturnValue(read === getEurostatIndicators ? eurostat : pending);
        getMacroEvents.mockResolvedValue(macroOk({ events: [{
            kind: 'jolts', date: '2026-11-03', title: 'JOLTS: ofertas de empleo',
            source_url: 'https://www.bls.gov/jlt/', label: 'OFICIAL',
        }] }));
        getEightKDigest.mockResolvedValue(digestOk({ items: [entry([excerptItem])] }));

        // Leemos lo que entrega el servidor, no el árbol de React sin resolver.
        let html = '';
        const delivery = (async () => {
            const stream = await renderToReadableStream(await MacroCalendarPage({ searchParams: Promise.resolve({}) }));
            const reader = stream.getReader();
            const decoder = new TextDecoder();
            for (;;) {
                const { done, value } = await reader.read();
                if (done) break;
                html += decoder.decode(value, { stream: true });
            }
        })();
        try {
            await vi.waitFor(() => {
                expect(html).toContain('https://www.bls.gov/jlt/');
                expect(html).toContain('Net income rose.');
            }, { timeout: 5000 });
            expect(html).not.toContain('company-header-quote-skeleton');
            expect(html).not.toContain(t('calendar.macro.eurostatUnavailable'));
            for (const read of optional) expect(read).toHaveBeenCalledOnce();
            // Una sola fuente puede completarse aunque el resto siga pendiente.
            releaseEurostat(null);
            await vi.waitFor(() => expect(html).toContain(t('calendar.macro.eurostatUnavailable')));
            expect(html).not.toContain('id="ecb-title"');
        } finally {
            releaseEurostat(null);
            release(null);
            await delivery;
        }
        expect(html).toContain('id="ecb-title"');
    });

    it('transmite un indicador ya disponible mientras los 8-K siguen pendientes', async () => {
        let finish!: (data: ReturnType<typeof digestOk>) => void;
        getEightKDigest.mockReturnValue(new Promise((resolve) => { finish = resolve; }));
        getEcbIndicators.mockResolvedValue({
            status: 'ok',
            indicators: [{
                id: 'bono_aaa_10a', nombre: 'x', unidad: '%', fuente: 'BCE', fuente_url: 'https://data.ecb.europa.eu/x',
                tipo: 'diaria', valor: 3.27, periodo: '2026-12-04', estado: 'ok', aviso: null,
            }],
        });
        let html = '';
        const delivery = (async () => {
            const stream = await renderToReadableStream(await MacroCalendarPage({ searchParams: Promise.resolve({}) }));
            const reader = stream.getReader();
            const decoder = new TextDecoder();
            for (;;) {
                const { done, value } = await reader.read();
                if (done) break;
                html += decoder.decode(value, { stream: true });
            }
        })();
        try {
            await vi.waitFor(() => expect(html).toContain('3,27 %'), { timeout: 500 });
            expect(html).not.toContain('id="k8-title"');
        } finally {
            finish(digestOk());
            await delivery;
        }
        expect(html).toContain('id="k8-title"');
    });

    it('declara las fuentes caídas y las parciales, con su nombre', async () => {
        getMacroEvents.mockResolvedValue(
            macroOk({ sources: [{ name: 'FOMC', status: 'unavailable' }, { name: 'BLS', status: 'partial' }] }),
        );
        await renderPage();
        // Vacío degradado: el motivo va en el cuerpo con reintento, no solo
        // en la viñeta (i) (la sección quedaba en blanco tras el título).
        expect(screen.getByText(/Sin datos de: FOMC/)).toBeInTheDocument();
        expect(screen.getByText(/no cubre todo el rango/)).toBeInTheDocument();
        expect(screen.queryByText(/Sin eventos oficiales/)).not.toBeInTheDocument();
    });

    it('con la fuente caída no dice «sin eventos» (sería inventar); con fuente sana sí', async () => {
        getMacroEvents.mockResolvedValue(macroOk({ status: 'unavailable', sources: [{ name: 'FOMC', status: 'unavailable' }] }));
        const { unmount } = await renderPage();
        expect(screen.queryByText(/Sin eventos oficiales/)).not.toBeInTheDocument();
        // Nunca en blanco: motivo y reintento en el cuerpo.
        expect(screen.getByText(/Sin datos de: FOMC/)).toBeInTheDocument();
        const section = screen.getByRole('region', { name: 'Próximos eventos macro' });
        expect(within(section).getByRole('link', { name: 'Reintentar' })).toHaveAttribute('href', '/macro-calendar');
        unmount();
        getMacroEvents.mockResolvedValue(macroOk());
        await renderPage();
        expect(screen.getByText(/Sin eventos oficiales en los próximos 60 días/)).toBeInTheDocument();
    });

    it('agenda caída pero 8-K vivos: no tumba la página ni inventa conteos', async () => {
        // getMacroEvents rechaza por backend caído (macro null) y el
        // digest responde: la cabecera leía macro.total sin guarda y
        // la página entera caía pese a tener los 8-K.
        getMacroEvents.mockRejectedValue(new Error('offline'));
        getEightKDigest.mockResolvedValue(digestOk({ items: [entry([excerptItem])], total: 1 }));
        const { container } = await renderPage();
        expect(container.textContent).toContain('Net income rose.');
        expect(container.textContent).not.toContain('eventos en esta página');
        const section = screen.getByRole('region', { name: 'Próximos eventos macro' });
        expect(within(section).getByRole('link', { name: 'Reintentar' })).toHaveAttribute('href', '/macro-calendar');
    });

    it('8-K vacío sin razón: texto por defecto', async () => {
        await renderPage();
        expect(screen.getByText('Sin 8-K relevantes.')).toBeInTheDocument();
    });

    it('el pie indica si hay extractos y no atribuye causas cuando falta el motivo', async () => {
        getEightKDigest.mockResolvedValue(digestOk({ items: [entry([excerptItem]), entry([excerptItem])], total: 2 }));
        const first = await renderPage();
        expect(screen.getByRole('button', { name: /8-K de tus compañías/ })).toBeInTheDocument();
        expect(screen.queryByText(/Extractos literales del 8-K, en inglés/)).toBeNull();
        first.unmount();
        getEightKDigest.mockResolvedValue(digestOk({ items: [entry([excerptItem]), entry([])], total: 2 }));
        const second = await renderPage();
        expect(screen.getByRole('button', { name: /8-K de tus compañías/ })).toBeInTheDocument();
        expect(screen.queryByText(/cuando el texto completo está disponible/)).toBeNull();
        second.unmount();
        getEightKDigest.mockResolvedValue(digestOk({ items: [entry([])], total: 1 }));
        await renderPage();
        expect(screen.getByRole('button', { name: /8-K de tus compañías/ })).toBeInTheDocument();
        expect(screen.queryByText(/Sin extractos en esta página/)).toBeNull();
    });

    it.each(['es', 'en'])('cinco 8-K sin texto: cada tarjeta informa, no se repite el aviso al pie (%s)', async (locale) => {
        request.locale = locale;
        const es = locale === 'es';
        const cards = Array.from({ length: 5 }, (_, i) => entry([], {
            document_id: i, ticker: 'T' + i, status: 'insufficient_data', filed_at: '2026-03-16',
            source_url: 'https://www.sec.gov/Archives/' + i,
            reason: 'Sin texto completo disponible; revisa el documento oficial.',
        }));
        getMacroEvents.mockResolvedValue(macroOk({ sources: [{ name: 'BLS', status: 'partial' }] }));
        getEightKDigest.mockResolvedValue(digestOk({ items: cards, total: 5 }));
        await renderPage();
        const section = screen.getByRole('region', { name: es ? '8-K de tus compañías' : '8-Ks of your companies' });
        const rows = within(section).getAllByRole('listitem');
        expect(rows).toHaveLength(5);
        rows.forEach((row, i) => {
            // El motivo vive en la viñeta (i) con punto de aviso de cada tarjeta.
            expect(within(row).getByRole('button', { name: es ? /hay avisos de cobertura/ : /there are coverage notices/ })).toBeInTheDocument();
            expect(row).toHaveTextContent(es ? '16 mar 2026' : 'Mar 16, 2026');
            expect(within(row).getByRole('link', { name: es ? 'Documento en SEC' : 'Document on SEC' }))
                .toHaveAttribute('href', 'https://www.sec.gov/Archives/' + i);
        });
        expect(section).not.toHaveTextContent(/extractos|excerpts/i);
        expect(screen.queryByText(es ? /Sin texto completo disponible/ : /Full text not available/)).toBeNull();
        expect(screen.getByText(es ? /no cubre todo el rango/ : /does not cover the whole range/)).toBeInTheDocument();
    });

    it.each(['es', 'en'])('un apartado declarado sin citas no es un extracto, ni se borra el motivo (%s)', async (locale) => {
        request.locale = locale;
        const es = locale === 'es';
        const declared = entry([{ ...excerptItem, excerpts: [] }], {
            status: 'insufficient_data',
            reason: 'No se identificaron apartados legibles en el 8-K; se muestran los declarados ante la SEC.',
        });
        getEightKDigest.mockResolvedValue(digestOk({ items: [declared], total: 1 }));
        const first = await renderPage();
        expect(screen.getByRole('button', { name: es ? /KO · .*hay avisos de cobertura/ : /KO · .*there are coverage notices/ })).toBeInTheDocument();
        expect(screen.queryByText(/extractos|excerpts/i)).toBeNull();
        first.unmount();
        getEightKDigest.mockResolvedValue(digestOk({ items: [declared, entry([excerptItem])], total: 2 }));
        const mixed = await renderPage();
        expect(screen.getByRole('button', { name: es ? /KO · .*hay avisos de cobertura/ : /KO · .*there are coverage notices/ })).toBeInTheDocument();
        expect(screen.getByRole('button', { name: es ? /^Más información: 8-K de tus compañías$/ : /^Más información: 8-Ks of your companies$/ })).toBeInTheDocument();
        expect(mixed.container.querySelectorAll('blockquote[lang="en"]')).toHaveLength(1);
    });

    it('con 8-K caído conserva la agenda sana y reintenta el mismo tramo', async () => {
        getMacroEvents.mockResolvedValue(macroOk({ events: [{
            kind: 'jolts', date: '2026-11-03', title: 'Agenda sintética', source_url: 'https://www.bls.gov/jlt/', label: 'OFICIAL',
        }] }));
        getEightKDigest.mockRejectedValue(new Error('offline'));
        await renderPage({ macro: '2', k8: '3' });
        expect(screen.getByText('Agenda sintética')).toBeVisible();
        const failed = screen.getByRole('region', { name: '8-K de tus compañías' });
        expect(within(failed).getByRole('status')).toBeVisible();
        expect(within(failed).getByRole('link', { name: 'Reintentar' })).toHaveAttribute('href', '/macro-calendar?macro=2&k8=3');
        expect(screen.queryByText(/Sin extractos|Sin 8-K relevantes|Sin texto completo/)).toBeNull();
    });

    it('con agenda caída conserva los 8-K sanos', async () => {
        getMacroEvents.mockRejectedValue(new Error('offline'));
        getEightKDigest.mockResolvedValue(digestOk({ items: [entry([excerptItem])] }));
        await renderPage();
        expect(screen.getByText('Net income rose.')).toBeVisible();
        const failed = screen.getByRole('region', { name: 'Próximos eventos macro' });
        expect(within(failed).getByRole('status')).toBeVisible();
        expect(within(failed).queryByText(/Sin eventos oficiales/)).toBeNull();
    });

    it('con 8-K caído conserva también el orden y conteo de agenda de la página', async () => {
        const event = { kind: 'jolts', date: '2026-11-03', title: 'Sin hora sintético', source_url: 'https://www.bls.gov/jlt/', label: 'OFICIAL' };
        getMacroEvents.mockResolvedValue(macroOk({ events: [event, { ...event, title: 'Con hora sintético', time_et: '08:30' }] }));
        getEightKDigest.mockRejectedValue(new Error('offline'));
        await renderPage();
        const agenda = screen.getByRole('region', { name: 'Próximos eventos macro' });
        expect(within(agenda).getByRole('status')).toHaveTextContent('2');
        const rows = within(agenda).getAllByRole('listitem');
        expect(rows[0]).toHaveTextContent('Con hora sintético');
        expect(rows[1]).toHaveTextContent('Sin hora sintético');
    });

    it('un 429 definitivo de 8-K conserva la agenda y bloquea el reintento durante Retry-After', async () => {
        getMacroEvents.mockResolvedValue(macroOk({ events: [{
            kind: 'jolts', date: '2026-11-03', title: 'Evento sintético visible',
            source_url: 'https://www.bls.gov/jlt/', label: 'OFICIAL',
        }] }));
        getEightKDigest.mockRejectedValue(new AppError('private upstream detail', 'RESEARCH_API_ERROR', 429, { retryAfterSeconds: 75 }));
        await renderPage({ macro: '2', k8: '3' });
        expect(screen.getByText('Evento sintético visible')).toBeInTheDocument();
        expect(screen.getByRole('button', { name: /Reintentar en 75 s/ })).toBeDisabled();
        expect(screen.queryByText('private upstream detail')).not.toBeInTheDocument();
        expect(getMacroEvents).toHaveBeenCalledExactlyOnceWith(2);
        expect(getEightKDigest).toHaveBeenCalledExactlyOnceWith(3);
    });

    it('un 429 definitivo de agenda conserva los extractos de 8-K', async () => {
        getMacroEvents.mockRejectedValue(new AppError('private upstream detail', 'RESEARCH_API_ERROR', 429));
        getEightKDigest.mockResolvedValue(digestOk({ items: [entry([excerptItem])] }));
        await renderPage();
        expect(screen.getByText('Net income rose.')).toBeInTheDocument();
        expect(screen.getByRole('button', { name: /Reintentar en 60 s/ })).toBeDisabled();
        expect(screen.queryByText(/Sin eventos oficiales/)).not.toBeInTheDocument();
    });

    it('dos 429 conservan el calendario y muestran una sola espera con el mayor plazo', async () => {
        getMacroEvents.mockRejectedValue(new AppError('limited', 'RESEARCH_API_ERROR', 429, { retryAfterSeconds: 80 }));
        getEightKDigest.mockRejectedValue(new AppError('limited', 'RESEARCH_API_ERROR', 429, { retryAfterSeconds: 140 }));
        await renderPage();
        expect(screen.getByRole('region', { name: 'Próximos eventos macro' })).toBeInTheDocument();
        expect(screen.getByRole('button', { name: /Reintentar en 140 s/ })).toBeDisabled();
        expect(primaryRetryLinks()).toHaveLength(0);
    });

    it('el vacío del feed sano no ofrece otro reintento antes de terminar la espera', async () => {
        getEightKDigest.mockRejectedValue(new AppError('limited', 'RESEARCH_API_ERROR', 429));
        await renderPage();
        expect(screen.getByText(/Sin eventos oficiales/)).toBeInTheDocument();
        expect(screen.getByRole('button', { name: /Reintentar en 60 s/ })).toBeDisabled();
        expect(primaryRetryLinks()).toHaveLength(0);
    });

    it.each([
        new AppError('sesión no válida', 'RESEARCH_API_ERROR', 401),
        new AppError('permiso denegado', 'RESEARCH_API_ERROR', 403),
        new AppError('consulta no válida', 'RESEARCH_API_ERROR', 422),
        new TypeError('unexpected bug'),
    ])('no oculta errores ajenos a la disponibilidad: %s', async (unexpected) => {
        getMacroEvents.mockRejectedValue(unexpected);
        getEightKDigest.mockRejectedValue(new AppError('limited', 'RESEARCH_API_ERROR', 429));
        const onError = vi.fn();
        const page = await MacroCalendarPage({ searchParams: Promise.resolve({}) });
        const stream = await renderToReadableStream(page, { onError });
        await new Response(stream).text();
        expect(onError.mock.calls.map(([error]) => error)).toContain(unexpected);
    });

    it('parámetros de página basura o fuera de rango caen a 1', async () => {
        await renderPage({ macro: 'abc', k8: '1001' });
        expect(getMacroEvents).toHaveBeenCalledWith(1);
        expect(getEightKDigest).toHaveBeenCalledWith(1);
        getMacroEvents.mockClear();
        getEightKDigest.mockClear();
        await renderPage({ macro: '2', k8: '3' });
        expect(getMacroEvents).toHaveBeenCalledWith(2);
        expect(getEightKDigest).toHaveBeenCalledWith(3);
    });

    it.each(['es', 'en'])('la ayuda de BCE y BLS declara la precisión de pantalla (%s)', async (locale) => {
        request.locale = locale;
        const ti = await getT();
        expect(ti('calendar.macro.ecbNote')).toContain(locale === 'es' ? 'hasta 2 decimales' : 'up to 2 decimals');
        expect(ti('calendar.macro.blsNote')).toContain(locale === 'es' ? 'IPC redondeado a 2 decimales' : 'CPI rounded to 2 decimals');
    });

    it('mantiene una sola tarjeta para dos copias de la misma URL oficial', async () => {
        const first = entry([excerptItem]);
        getEightKDigest.mockResolvedValue(digestOk({ total: 2, items: [
            first, entry([excerptItem], { source_url: first.source_url }),
        ] }));
        await renderPage();
        expect(screen.getAllByText('Net income rose.')).toHaveLength(1);
    });

    it.each(['es', 'en'])('una página caducada no declara vacía la agenda ni los 8-K y conserva el otro tramo (%s)', async (locale) => {
        request.locale = locale;
        const es = locale === 'es';
        getMacroEvents.mockResolvedValue(macroOk({ page: 17, total: 11 }));
        getEightKDigest.mockResolvedValue(digestOk({ page: 8, total: 1 }));
        await renderPage({ macro: '17', k8: '8' });

        const macro = within(screen.getByRole('region', { name: es ? 'Próximos eventos macro' : 'Upcoming macro events' }));
        const digest = within(screen.getByRole('region', { name: es ? '8-K de tus compañías' : '8-Ks of your companies' }));
        for (const [section, href] of [
            [macro, '/macro-calendar?macro=1&k8=8#macro-title'],
            [digest, '/macro-calendar?macro=17&k8=1#k8-title'],
        ] as const) {
            expect(section.getByRole('status')).toHaveTextContent(es ? 'Esta página ya no está disponible.' : 'This page is no longer available.');
            expect(section.getByRole('link', { name: es ? 'Ir a la primera página' : 'Go to the first page' })).toHaveAttribute('href', href);
            expect(section.queryByRole('navigation')).toBeNull();
        }
        expect(screen.queryByText(/Sin eventos oficiales|Sin 8-K relevantes|No official events|No relevant 8-Ks/)).toBeNull();
        expect(getMacroEvents).toHaveBeenCalledTimes(1);
        expect(getEightKDigest).toHaveBeenCalledTimes(1);
    });

    it.each(['es', 'en'])('la segunda página no presenta su primer evento como el próximo y reintentar 8-K conserva la agenda (%s)', async (locale) => {
        request.locale = locale;
        const es = locale === 'es';
        const event = { kind: 'jolts', date: '2026-12-20', time_et: '10:00', title: 'JOLTS', source_url: 'https://example.test/jobs' };
        getMacroEvents.mockResolvedValue(macroOk({ page: 2, total: 11, events: [event] }));
        await renderPage({ macro: '2' });
        const agenda = within(screen.getByRole('region', { name: es ? 'Próximos eventos macro' : 'Upcoming macro events' }));
        expect(agenda.getByRole('status')).not.toHaveTextContent(/Próximo:|Next:/);
        expect(agenda.getByRole('listitem')).toHaveTextContent('JOLTS');
        const digest = within(screen.getByRole('region', { name: es ? '8-K de tus compañías' : '8-Ks of your companies' }));
        expect(digest.getByRole('link', { name: es ? 'Reintentar' : 'Retry' })).toHaveAttribute('href', '/macro-calendar?macro=2&k8=1');
    });

    it.each(['es', 'en'])('ordena horas del mismo día por reloj, no por texto; el reintento conserva los 8-K (%s)', async (locale) => {
        request.locale = locale;
        const es = locale === 'es';
        const event = { kind: 'jobs', date: '2026-12-20', source_url: 'https://example.test/jobs' };
        getMacroEvents.mockResolvedValue(macroOk({ total: 3, events: [
            { ...event, title: 'JOLTS', time_et: '10:00' },
            { ...event, title: 'IPC', time_et: '8:30' },
            { ...event, title: 'FOMC', time_et: null },
        ] }));
        const first = await renderPage({ k8: '2' });
        const agenda = within(screen.getByRole('region', { name: es ? 'Próximos eventos macro' : 'Upcoming macro events' }));
        expect(agenda.getByRole('status')).toHaveTextContent(es ? 'Próximo: IPC' : 'Next: IPC');
        expect(agenda.getAllByRole('listitem')[0]).toHaveTextContent('IPC');
        first.unmount();
        getMacroEvents.mockResolvedValue(macroOk({ status: 'unavailable' }));
        await renderPage({ k8: '2' });
        const empty = within(screen.getByRole('region', { name: es ? 'Próximos eventos macro' : 'Upcoming macro events' }));
        expect(empty.getByRole('link', { name: es ? 'Reintentar' : 'Retry' })).toHaveAttribute('href', '/macro-calendar?macro=1&k8=2');
    });

    it('el paginador conserva la página de la otra sección', async () => {
        getMacroEvents.mockResolvedValue(macroOk({ total: 30, page_size: 10 }));
        await renderPage({ k8: '3' });
        expect(screen.getByText('Página 1 de 3')).toBeInTheDocument();
        expect(screen.getByRole('link', { name: 'Siguiente' })).toHaveAttribute('href', '/macro-calendar?macro=2&k8=3');
    });

    it.each(['es', 'en'])('el enlace de cada sello oficial identifica solo su evento y no inventa la hora (%s)', async (locale) => {
        request.locale = locale;
        const es = locale === 'es';
        const events = [
            { kind: 'jolts', date: '2026-11-03', time_et: '10:00', title: 'JOLTS: ofertas de empleo', source_url: 'https://example.test/jobs' },
            { kind: 'fomc', date: '2026-12-09', time_et: null, title: 'Reunión del FOMC (decisión de tipos)', detail: 'Con proyecciones económicas', source_url: 'https://example.test/fomc' },
        ];
        getMacroEvents.mockResolvedValue(macroOk({ events, total: events.length }));
        await renderPage();
        const links = screen.getAllByRole('link', { name: es ? /Abrir el documento oficial/ : /Open the event's official document/ });
        expect(links).toHaveLength(2);
        links.forEach((link, index) => {
            expect(link).toHaveAttribute('href', events[index].source_url);
            expect(within(link).getByText(es ? 'Oficial' : 'Official')).toBeInTheDocument();
        });
        expect(links[0]).toHaveAccessibleDescription(es ? '3 nov 2026 10:00 ET JOLTS: ofertas de empleo' : 'Nov 3, 2026 10:00 AM ET JOLTS: job openings');
        expect(links[1]).toHaveAccessibleDescription(es
            ? '9 dic 2026 Reunión del FOMC (decisión de tipos) Con proyecciones económicas'
            : 'Dec 9, 2026 FOMC meeting (rate decision) With economic projections');
    });

    it.each(['es', 'en'])('el 8-K conserva la cita literal y los destinos de los dos controles de página (%s)', async (locale) => {
        request.locale = locale;
        const es = locale === 'es';
        const text = 'Filed as Exhibit 99.1: https://www.sec.gov/Archives/edgar/data/0000000000/000000000026000001/example-20261205.htm';
        const items = [entry([{ ...excerptItem, excerpts: [{ chunk_id: 1, text }] }])];
        getEightKDigest.mockResolvedValue(digestOk({ items, page: 24, total: 300 }));
        await renderPage({ macro: '2', k8: '24' });
        expect(screen.getByText(text, { selector: 'blockquote[lang="en"]' }).textContent).toBe(text);
        const nav = within(screen.getByRole('navigation', { name: /8-K/ }));
        expect(nav.getByText(es ? 'Página 24 de 60' : 'Page 24 of 60')).toBeInTheDocument();
        expect(nav.getByRole('link', { name: es ? 'Anterior' : 'Previous' })).toHaveAttribute('href', '/macro-calendar?k8=23&macro=2');
        expect(nav.getByRole('link', { name: es ? 'Siguiente' : 'Next' })).toHaveAttribute('href', '/macro-calendar?k8=25&macro=2');
    });

    it('distingue ambos paginadores sin perder la otra página', async () => {
        getMacroEvents.mockResolvedValue(macroOk({ page: 2, total: 40 }));
        getEightKDigest.mockResolvedValue(digestOk({ page: 3, total: 20 }));
        await renderPage({ macro: '2', k8: '3' });
        const macro = screen.getByRole('navigation', { name: 'Paginación: Próximos eventos macro' });
        const digest = screen.getByRole('navigation', { name: 'Paginación: 8-K de tus compañías' });
        expect(within(macro).getByRole('link', { name: 'Siguiente' })).toHaveAttribute('href', '/macro-calendar?macro=3&k8=3');
        expect(within(digest).getByRole('link', { name: 'Anterior' })).toHaveAttribute('href', '/macro-calendar?k8=2&macro=2');
    });

    it('eventos duplicados y anteriores al rango no salen como próximos', async () => {
        const ev = { kind: 'jolts', date: '2026-12-20', time_et: '10:00', title: 'JOLTS: ofertas de empleo', detail: null, source_url: 'https://example.test/jobs' };
        getMacroEvents.mockResolvedValue(macroOk({
            from: '2026-12-15', to: '2027-02-13', total: 3,
            events: [ev, { ...ev }, { ...ev, date: '2026-12-01', title: 'JOLTS pasado' }],
        }));
        await renderPage();
        const section = screen.getByRole('region', { name: 'Próximos eventos macro' });
        expect(within(section).getAllByRole('listitem')).toHaveLength(1);
        expect(section).not.toHaveTextContent('JOLTS pasado');
    });

    it('si fallan ambos feeds principales conserva un indicador sano con su dato y fuente', async () => {
        getMacroEvents.mockRejectedValue(new Error('ECONNREFUSED'));
        getEightKDigest.mockRejectedValue(new Error('ECONNREFUSED'));
        getEurostatIndicators.mockResolvedValue({
            status: 'ok',
            indicators: [{
                id: 'paro_area_euro', nombre: 'x', unidad: '%', fuente: 'Eurostat',
                fuente_url: 'https://ec.europa.eu/eurostat/x', territorio: 'EA21',
                actualizado: '2026-12-02', valor: 6.6, periodo: '2026-10', periodo_texto: 'x',
                estado: 'ok', aviso: null,
            }],
        });
        await renderPage({ macro: '2', k8: '3' });
        const indicator = screen.getByRole('region', { name: 'Área euro: paro y PIB' });
        expect(indicator).toHaveTextContent('6,6');
        expect(indicator).toHaveTextContent('Dato de octubre de 2026');
        expect(within(indicator).getByRole('link', { name: /Eurostat/ })).toHaveAttribute('href', 'https://ec.europa.eu/eurostat/x');
        const agenda = screen.getByRole('region', { name: 'Próximos eventos macro' });
        const filings = screen.getByRole('region', { name: '8-K de tus compañías' });
        expect(within(agenda).getByRole('status')).toBeVisible();
        expect(within(filings).getByRole('status')).toBeVisible();
        expect(screen.queryByText(/Sin eventos oficiales|Sin 8-K relevantes/)).not.toBeInTheDocument();
        expect(primaryRetryLinks()).toHaveLength(1);
        expect(primaryRetryLinks()[0]).toHaveAttribute('href', '/macro-calendar?macro=2&k8=3');
    });

    it('ambos feeds y un indicador caídos: avisa por bloque sin duplicar el reintento', async () => {
        getMacroEvents.mockRejectedValue(new Error('ECONNREFUSED'));
        getEightKDigest.mockRejectedValue(new Error('ECONNREFUSED'));
        getEurostatIndicators.mockRejectedValue(new Error('ECONNREFUSED'));
        await renderPage();
        expect(screen.getByText('Sin datos de Eurostat ahora mismo. No se muestra ninguna cifra.')).toBeInTheDocument();
        const agenda = screen.getByRole('region', { name: 'Próximos eventos macro' });
        const filings = screen.getByRole('region', { name: '8-K de tus compañías' });
        expect(within(agenda).getByRole('status')).toBeVisible();
        expect(within(filings).getByRole('status')).toBeVisible();
        expect(primaryRetryLinks()).toHaveLength(1);
        expect(primaryRetryLinks()[0]).toHaveAttribute('href', '/macro-calendar');
        expect(screen.queryByText('ECONNREFUSED')).not.toBeInTheDocument();
    });

    it('Eurostat y SOFR-IORB caídos avisan en sus bloques y el resto sigue', async () => {
        getEurostatIndicators.mockRejectedValue(new Error('boom'));
        getSofrIorbIndicators.mockRejectedValue(new Error('unavailable'));
        await renderPage();
        expect(screen.getByRole('heading', { name: 'Área euro: paro y PIB' })).toBeInTheDocument();
        expect(screen.getByText(t('calendar.macro.sofrIorbUnavailable'))).toBeInTheDocument();
        expect(screen.getByText('Sin datos de Eurostat ahora mismo. No se muestra ninguna cifra.')).toBeInTheDocument();
        expect(screen.getByRole('heading', { name: 'Próximos eventos macro' })).toBeInTheDocument();
    });

    it('Eurostat con datos: cifra, periodo y fuente visibles', async () => {
        getEurostatIndicators.mockResolvedValue({
            status: 'ok',
            indicators: [{
                id: 'paro_area_euro', nombre: 'x', unidad: 'x', fuente: 'Eurostat', fuente_url: 'https://ec.europa.eu/eurostat/x',
                territorio: 'EA21', actualizado: '2026-12-02', valor: 6.6, periodo: '2026-10', periodo_texto: 'x', estado: 'ok', aviso: null,
            }],
        });
        const { container } = await renderPage();
        expect(container.textContent).toContain('6,6 %');
        expect(container.textContent).toContain('Dato de octubre de 2026');
        expect(screen.getByRole('link', { name: 'Fuente: Eurostat' })).toHaveAttribute('href', 'https://ec.europa.eu/eurostat/x');
    });

    it('BCE caido no tumba la pagina y no aparece ninguna cifra del BCE', async () => {
        getEcbIndicators.mockRejectedValue(new Error('boom'));
        await renderPage();
        expect(screen.getByRole('heading', { name: 'Tipos y curva del euro' })).toBeInTheDocument();
        expect(screen.getByText('Sin datos del BCE ahora mismo. No se muestra ninguna cifra.')).toBeInTheDocument();
    });

    it('BCE con datos: cifra, periodo y fuente visibles', async () => {
        getEcbIndicators.mockResolvedValue({
            status: 'ok',
            indicators: [{
                id: 'bono_aaa_10a', nombre: 'x', unidad: '%', fuente: 'BCE', fuente_url: 'https://data.ecb.europa.eu/x',
                tipo: 'diaria', valor: 3.27, periodo: '2026-12-04', estado: 'ok', aviso: null,
            }],
        });
        const { container } = await renderPage();
        expect(container.textContent).toContain('3,27 %');
        expect(screen.getByRole('link', { name: 'Fuente: Banco Central Europeo' })).toHaveAttribute('href', 'https://data.ecb.europa.eu/x');
    });

    it('BCE: respeta el tope de pantalla de dos decimales y redondea (no trunca)', async () => {
        getEcbIndicators.mockResolvedValue({
            status: 'ok',
            indicators: [{
                id: 'bono_aaa_10a', nombre: 'x', unidad: '%', fuente: 'BCE', fuente_url: 'https://data.ecb.europa.eu/x',
                tipo: 'diaria', valor: 3.265, periodo: '2026-12-04', estado: 'ok', aviso: null,
            }],
        });
        const { container } = await renderPage();
        expect(container.textContent).toContain('3,27 %');
        expect(container.textContent).not.toContain('3,265 %');
    });

    it('BCE: la nota que explica la precisión no se repite fuera de la ayuda', async () => {
        getEcbIndicators.mockResolvedValue({
            status: 'ok',
            indicators: [{
                id: 'bono_aaa_10a', nombre: 'x', unidad: '%', fuente: 'BCE', fuente_url: 'https://data.ecb.europa.eu/x',
                tipo: 'diaria', valor: 2.6346818, periodo: '2026-12-04', estado: 'ok', aviso: null,
            }],
        });
        const { container } = await renderPage();
        expect(container.textContent).toContain('2,63 %');
        // La nota vive en la viñeta (i) de la sección BCE (cubierta en
        // ecb-indicators.test.tsx); en la vista por defecto no sale.
        expect(container.textContent).not.toContain('mostrados con hasta 2 decimales');
        expect(container.textContent).not.toContain('tal como los publica el BCE');
    });

    it('BLS: decimales en pantalla por serie (paro 1, empleo 0, CPI 2) y fecha de consulta visible', async () => {
        const mk = (id: string, valor: number) => ({
            id, nombre: id, unidad: 'u', fuente: 'BLS', fuente_url: 'https://data.bls.gov/x', territorio: 'Estados Unidos',
            actualizado: '2026-11', valor, periodo: '2026-11', periodo_texto: 'noviembre de 2026', estado: 'ok', aviso: null,
        });
        getBlsIndicators.mockResolvedValue({
            status: 'ok', atribucion: 'consultados el 8 de diciembre de 2026',
            indicators: [mk('bls_paro', 4), mk('bls_empleo', 159209), mk('bls_cpi', 337.511)],
        });
        const { container } = await renderPage();
        expect(container.textContent).toContain('4,0');
        expect(container.textContent).toContain('159.209');
        expect(screen.getByText('337,51')).toBeInTheDocument();
        expect(container.textContent).not.toContain('337,511');
        expect(container.textContent).toContain('consultados el 8 de diciembre de 2026');
    });

    it('BLS caido no tumba la pagina', async () => {
        getBlsIndicators.mockRejectedValue(new Error('boom'));
        await renderPage();
        expect(screen.getByText(t('calendar.macro.blsUnavailable'))).toBeInTheDocument();
    });
});
