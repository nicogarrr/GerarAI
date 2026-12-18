import { fireEvent, render, screen } from '@testing-library/react';
import { prerender } from 'react-dom/static';
import { readFileSync } from 'node:fs';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

// Prerender de app/(root)/track-record/page.tsx (#6234, entró sin tests).
// La tarjeta se mockea a nivel de componente: sus ramas viven en
// tests/unit/research/ThesisTrackRecordCard*.test.tsx.
const mocks = vi.hoisted(() => ({ getTenantTrackRecord: vi.fn(), getDecisionLedger: vi.fn() }));
vi.mock('next/headers', () => ({
    cookies: async () => ({ get: () => undefined }),
    headers: async () => ({ get: () => null }),
}));
vi.mock('@/lib/actions/thesis-track-record.actions', () => ({
    getTenantTrackRecord: mocks.getTenantTrackRecord,
    getThesisTrackRecord: vi.fn(),
}));
vi.mock('@/components/research/ThesisTrackRecordCard', () => ({
    ThesisTrackRecordCard: () => <div data-testid="track-record-card-stub" />,
}));
vi.mock('@/lib/actions/decision-ledger.actions', () => ({
    getDecisionLedger: mocks.getDecisionLedger,
}));
vi.mock('@/components/research/DecisionLedgerPanel', () => ({
    DecisionLedgerPanel: () => <div data-testid="decision-ledger-stub" />,
}));

import TrackRecordPage from '@/app/(root)/track-record/page';
import { ExperienceModeProvider } from '@/components/ui/experience-mode';
import { LocaleProvider } from '@/lib/i18n/client';

const stats = (samples: number, hits = 0, hitRate: number | null = null, directionSamples?: number | null) => ({
    samples, hits, hit_rate: hitRate, direction_samples: directionSamples, median_abs_error: null, median_signed_error: null, touched_rate: null,
});

const tenant = {
    status: 'ready',
    best_horizon: null,
    best_horizon_reason: 'insufficient_samples',
    calibration: {},
    first_maturity_date: null,
    horizons: { '6M': stats(3, 2, 0.6667, 3), '12M': stats(0) },
    last_computed_at: null,
    min_samples_best_horizon: 3,
    versions_tracked: 5,
    tickers: [
        { ticker: 'ASTS', best_horizon_reason: 'insufficient_samples', horizons: { '6M': stats(3, 2, 0.6667, 3), '12M': stats(0) } },
    ],
};

const html = async () => {
    const page = await TrackRecordPage();
    const { prelude } = await prerender(page);
    return new Response(prelude).text();
};

const classTokens = (markup: string, href: string): string[] => {
    const tag = markup.match(new RegExp(`<a[^>]*href="${href.replace(/[/$]/g, '\\$&')}"[^>]*>`));
    expect(tag, `link ${href} encontrado`).not.toBeNull();
    const cls = tag![0].match(/class="([^"]*)"/);
    expect(cls, `link ${href} con class`).not.toBeNull();
    return cls![1].split(/\s+/);
};

beforeEach(() => {
    mocks.getTenantTrackRecord.mockReset().mockResolvedValue(tenant);
    mocks.getDecisionLedger.mockReset().mockResolvedValue(null);
});

describe('/track-record', () => {
    it('con datos: tarjeta y filas por empresa; sin muestras va Pendiente, nunca un 0 % inventado', async () => {
        const markup = await html();
        expect(markup).toContain('track-record-card-stub');
        expect(markup).toContain('decision-ledger-stub');
        expect(markup).toContain('Por empresa');
        expect(markup).toContain('href="/research/ASTS"');
        // El espacio antes de % es NBSP en es-ES: \s* lo cubre.
        expect(markup).toMatch(/6M: 67\s*% \(2\/3\)/);
        expect(markup).toContain('Pendiente 12M');
        expect(markup).not.toContain('12M: N/D');
        expect(markup).not.toMatch(/12M: 0\s*%/);
        // La frontera es samples > 0: con >= 0 se pintaría «N/D (0/0)».
        expect(markup).not.toContain('(0/0)');
    });

    it.each(['es', 'en'] as const)('separa madurez y denominador de dirección, incluido el redondeo (%s)', async (locale) => {
        mocks.getTenantTrackRecord.mockResolvedValue({
            ...tenant,
            tickers: [{ ticker: 'MSFT', horizons: { '6M': stats(3, 1, 1, 1), '12M': stats(30, 1, 0.0385, 26) } }],
        });
        render(<LocaleProvider locale={locale}>{await TrackRecordPage()}</LocaleProvider>);
        const row = screen.getByRole('link', { name: 'MSFT' }).closest('li')!;
        expect(row).toHaveTextContent(/6M: 100\s*% \(1\/1\)/);
        expect(row).toHaveTextContent(/12M: 4\s*% \(1\/26\)/);
        expect(row).not.toHaveTextContent(/\(1\/3\)|\(1\/30\)|Pendiente|Pending/);
    });

    it('sin denominador declarado conserva la tasa compatible, pero nunca imprime un cociente supuesto', async () => {
        mocks.getTenantTrackRecord.mockResolvedValue({
            ...tenant,
            tickers: [{ ticker: 'LEGACY', horizons: { '6M': stats(3, 1, 1), '12M': stats(4, 1, 0.5, null) } }],
        });
        render(await TrackRecordPage());
        const row = screen.getByRole('link', { name: 'LEGACY' }).closest('li')!;
        expect(row).toHaveTextContent(/6M: 100\s*%/);
        expect(row).toHaveTextContent(/12M: 50\s*%/);
        expect(row).not.toHaveTextContent(/\(\d+\/\d+\)/);
    });

    it('un horizonte maduro sin observaciones evaluables no está pendiente ni acierta un 0 %', async () => {
        mocks.getTenantTrackRecord.mockResolvedValue({
            ...tenant,
            tickers: [{ ticker: 'DEMO', horizons: { '6M': stats(3, 0, null, 0), '12M': stats(0) } }],
        });
        const markup = await html();
        expect(markup).toContain('6M: N/D');
        expect(markup).toContain('Pendiente 12M');
        expect(markup).not.toContain('Pendiente 6M');
        expect(markup).not.toMatch(/6M: 0\s*%|\(0\/0\)/);
    });

    it.each([
        ['es', '6 y 12 meses (1)', 'Con resultado (1)', 'Pendientes (0)'],
        ['en', '6 and 12 months (1)', 'With results (1)', 'Pending (0)'],
    ] as const)('el filtro de dos horizontes maduros no promete resultados de dirección (%s)', async (locale, both, withResults, pending) => {
        const notEvaluable = stats(3, 0, null, 0);
        mocks.getTenantTrackRecord.mockResolvedValue({
            ...tenant,
            tickers: [{ ticker: 'NODIR', horizons: { '6M': notEvaluable, '12M': notEvaluable } }],
        });
        render(<LocaleProvider locale={locale}>{await TrackRecordPage()}</LocaleProvider>);
        expect(screen.queryByRole('button', { name: withResults })).not.toBeInTheDocument();
        expect(screen.getByRole('button', { name: pending })).toBeInTheDocument();
        fireEvent.click(screen.getByRole('button', { name: both }));
        const row = screen.getByRole('link', { name: 'NODIR' }).closest('li')!;
        const unavailable = locale === 'es' ? 'N/D' : 'N/A';
        expect(row).toHaveTextContent(`6M: ${unavailable}`);
        expect(row).toHaveTextContent(`12M: ${unavailable}`);
        expect(row).not.toHaveTextContent(/pendiente|pending|0\s*%/i);
    });

    it('rechaza un denominador explícito fuera de rango o incompatible con la tasa', async () => {
        mocks.getTenantTrackRecord.mockResolvedValue({
            ...tenant,
            tickers: [{ ticker: 'DEMO', horizons: { '6M': stats(3, 1, 1, 2), '12M': stats(3, 1, 0.25, 4) } }],
        });
        const markup = await html();
        expect(markup).toContain('Pendiente 6M · 12M');
        expect(markup).not.toMatch(/100\s*%|25\s*%/);
    });

    it('sin empresas medidas: estado vacío con acción hacia Research, no una lista vacía', async () => {
        mocks.getTenantTrackRecord.mockResolvedValue({ ...tenant, tickers: [] });
        const markup = await html();
        expect(markup).toContain('Aún no hay tesis con 6 o 12 meses cumplidos.');
        expect(markup).not.toContain('Por empresa');
        const cta = markup.match(/<a[^>]*href="([^"]*)"[^>]*>\s*Ir a Research\s*<\/a>/);
        expect(cta, 'CTA Ir a Research').not.toBeNull();
        expect(cta![1]).toBe('/research');
        expect(cta![0]).toContain('min-h-11');
    });

    it('empresa totalmente pendiente: cuenta en pendientes y se declara pendiente, no estado vacío', async () => {
        mocks.getTenantTrackRecord.mockResolvedValue({
            ...tenant,
            status: 'pending',
            horizons: { '6M': stats(0), '12M': stats(0) },
            tickers: [
                { ticker: 'PEND', best_horizon_reason: 'insufficient_samples', horizons: { '6M': stats(0), '12M': stats(0) } },
            ],
        });
        const markup = await html();
        expect(markup).toContain('1 pendientes de madurar');
        expect(markup).toContain('Por empresa');
        expect(markup).toContain('Pendiente 6M · 12M');
        expect(markup).not.toContain('6M: N/D');
        expect(markup).not.toContain('12M: N/D');
        expect(markup).not.toContain('Aún no hay tesis con 6 o 12 meses cumplidos.');
    });

    it('los links de ticker y «volver» son objetivo táctil de 44px (tokens exactos)', async () => {
        const markup = await html();
        for (const href of ['/research/ASTS', '/research']) {
            const tokens = classTokens(markup, href);
            for (const token of ['inline-flex', 'items-center']) {
                expect(tokens, `${href} lleva ${token}`).toContain(token);
            }
        }
    });

    it('el link de la ficha a /track-record también es objetivo táctil de 44px', () => {
        // Prerender de la ficha entera no cabe en el harness: chequeo de fuente
        // sobre el link que #6234 añadió junto al informe.
        const ficha = readFileSync('app/(root)/research/[ticker]/page.tsx', 'utf8');
        const tag = ficha.match(/<Link[^>]*href="\/track-record"[^>]*>/);
        expect(tag, 'link de la ficha a /track-record').not.toBeNull();
        const tokens = (tag![0].match(/className="([^"]*)"/)?.[1] ?? '').split(/\s+/);
        for (const token of ['inline-flex', 'min-h-11', 'items-center']) {
            expect(tokens, `ficha lleva ${token}`).toContain(token);
        }
    });

    it('fallo de la acción: aviso role=alert, sin sección por empresa ni cifras', async () => {
        mocks.getTenantTrackRecord.mockResolvedValue(null);
        const markup = await html();
        expect(markup).toContain('role="alert"');
        expect(markup).toContain('No se pudo cargar el track record. No es un cero: es un fallo de lectura.');
        expect(markup).not.toContain('Por empresa');
        expect(markup).not.toContain('track-record-card-stub');
        expect(markup).not.toMatch(/\d\s*%/);
    });
});

describe('/track-record: volver de una ficha', () => {
    const url = '/track-record?context=demo#keep';
    const original = { state: window.history.state, url: window.location.href };
    const mount = async () => render(<div onClick={(event) => event.preventDefault()}>{await TrackRecordPage()}</div>);
    const ticker = () => screen.getByRole('link', { name: 'ASTS' });
    beforeEach(() => window.history.replaceState({ other: 42 }, '', url));
    afterEach(() => window.history.replaceState(original.state, '', original.url));

    it('recupera la empresa una sola vez, sin reescribir ruta, consulta, ancla ni estado del router', async () => {
        const view = await mount();
        const length = window.history.length;
        fireEvent.click(ticker());
        expect(window.history.state.other).toBe(42);
        view.unmount();
        const back = await mount();
        expect(ticker()).toHaveFocus();
        expect(window.history.length).toBe(length);
        expect(window.history.state).toEqual({ other: 42 });
        expect(window.location.pathname + window.location.search + window.location.hash).toBe(url);
        back.unmount();
        await mount();
        expect(ticker()).not.toHaveFocus();
    });

    it('abrir en otra pestaña o seguir el enlace general de Research no deja una vuelta pendiente', async () => {
        await mount();
        fireEvent.click(ticker(), { ctrlKey: true });
        fireEvent.click(ticker(), { metaKey: true });
        fireEvent.click(ticker(), { button: 1 });
        fireEvent.click(screen.getByRole('link', { name: 'Volver a Research' }));
        expect(window.history.state).toEqual({ other: 42 });
    });

    it('mantiene la altura de lectura con teclado y no la impone si ya no cabe', async () => {
        const scroll = vi.spyOn(window, 'scrollBy').mockImplementation(() => {});
        let top = 180;
        vi.spyOn(HTMLAnchorElement.prototype, 'getBoundingClientRect').mockImplementation(
            () => new DOMRect(0, top, 44, 44),
        );
        const view = await mount();
        fireEvent.click(ticker(), { detail: 0 });
        view.unmount();
        top = 1380;
        const back = await mount();
        expect(scroll).toHaveBeenCalledWith({ top: 1200, behavior: 'instant' });
        scroll.mockClear();
        top = window.innerHeight - 20;
        fireEvent.click(ticker(), { detail: 0 });
        back.unmount();
        top = 1380;
        await mount();
        expect(ticker()).toHaveFocus();
        expect(scroll).not.toHaveBeenCalled();
    });

    it('no roba el foco si el usuario ya se ha movido', async () => {
        const view = await mount();
        fireEvent.click(ticker());
        view.unmount();
        render(<button>Menú</button>);
        const menu = screen.getByRole('button', { name: 'Menú' });
        menu.focus();
        await mount();
        expect(menu).toHaveFocus();
        expect(window.history.state).toEqual({ other: 42 });
    });

    it('si desaparece la empresa no salta a una distinta', async () => {
        const view = await mount();
        fireEvent.click(ticker());
        view.unmount();
        mocks.getTenantTrackRecord.mockResolvedValue({ ...tenant, tickers: [{ ...tenant.tickers[0], ticker: 'DEMO' }] });
        await mount();
        expect(screen.getByRole('link', { name: 'DEMO' })).not.toHaveFocus();
        expect(window.history.state).toEqual({ other: 42 });
    });

    it('un historial que rechaza escrituras no bloquea la ficha', async () => {
        const view = await mount();
        const write = vi.spyOn(window.history, 'replaceState').mockImplementationOnce(() => { throw new Error('blocked'); });
        fireEvent.click(ticker());
        expect(write).toHaveBeenCalledOnce();
        expect(ticker()).toHaveAttribute('href', '/research/ASTS');
        expect(window.history.state).toEqual({ other: 42 });
        fireEvent.click(ticker());
        view.unmount();
        // Si se bloquea solo al volver, no reutilizar una marca imposible de consumir.
        write.mockImplementationOnce(() => { throw new Error('blocked'); });
        await mount();
        expect(ticker()).not.toHaveFocus();
    });
});

describe('i18n: emptyTitle ajenos intactos', () => {
    it('solo cambia el de trackRecordPage; las otras 5 pantallas conservan su texto', () => {
        const expected: Record<string, string[]> = {
            es: ['Aún no hay tesis con 6 o 12 meses cumplidos.', 'Todavía no hay ninguna empresa con research.', 'Sin eventos de noticias todavía.', 'Aún no hay lecciones de decisiones.', 'Sin operaciones simuladas para esta empresa.', 'Todavía no hay hechos financieros persistidos.'],
            en: ['No theses have reached 6 or 12 months yet.', 'There are no companies with research yet.', 'No news events yet.', 'No decision lessons yet.', 'No paper trades for this company.', 'There are no stored financial facts yet.'],
        };
        for (const lang of ['es', 'en']) {
            const src = readFileSync(`lib/i18n/messages/${lang}/research.json`, 'utf8');
            const values = [...src.matchAll(/"emptyTitle": "([^"]*)"/g)].map((m) => m[1]);
            expect(values).toEqual(expected[lang]);
        }
    });
});

describe('extremos r62: duplicados y conteos imposibles', () => {
    it('asts/ASTS cuenta una vez y hits>samples cuenta como pendiente', async () => {
        mocks.getTenantTrackRecord.mockResolvedValue({
            ...tenant,
            tickers: [
                { ticker: 'ASTS', best_horizon_reason: 'x', horizons: { '6M': stats(2, 5, 2.5), '12M': stats(0) } },
                { ticker: 'asts', best_horizon_reason: 'x', horizons: { '6M': stats(2, 5, 2.5), '12M': stats(0) } },
            ],
        });
        const markup = await html();
        expect(markup.match(/href="\/research\/ASTS"/g)).toHaveLength(1); // una sola lista, sin duplicar pendientes
        expect(markup).toContain('Pendiente 6M · 12M');
        expect(markup).not.toContain('(5/2)');
        expect(markup).not.toMatch(/250\s*%/);
    });
});

describe('extremos r63: tasa incoherente y lista paginada con buscador', () => {
    it('90 % con 1/10 no cuadra con ningún denominador: pendiente', async () => {
        mocks.getTenantTrackRecord.mockResolvedValue({
            ...tenant,
            tickers: [
                { ticker: 'INCO', best_horizon_reason: 'x', horizons: { '6M': stats(10, 1, 0.9), '12M': stats(0) } },
            ],
        });
        const markup = await html();
        expect(markup).toContain('Pendiente 6M · 12M');
        expect(markup).not.toMatch(/90\s*%/);
        expect(markup).not.toContain('(1/10)');
    });

    it('855 pendientes: una página de 25, buscador y grupos con conteos', async () => {
        const tickers = Array.from({ length: 855 }, (_, i) => ({
            ticker: `T${String(i).padStart(3, '0')}`,
            best_horizon_reason: 'x',
            horizons: { '6M': stats(0), '12M': stats(0) },
        }));
        mocks.getTenantTrackRecord.mockResolvedValue({ ...tenant, tickers });
        render(<>{await TrackRecordPage()}</>);
        expect(screen.getByText(/855 empresas: 0 con 6 y 12 meses/)).toBeTruthy();
        expect(screen.getByRole('link', { name: 'T000' })).toBeTruthy();
        expect(screen.queryByRole('link', { name: 'T025' })).toBeNull();
        expect(screen.getByText('Página 1 de 35 · 855 empresas')).toBeTruthy();
        fireEvent.click(screen.getByRole('button', { name: 'Siguiente' }));
        expect(screen.getByRole('link', { name: 'T025' })).toBeTruthy();
        fireEvent.change(screen.getByLabelText('Buscar empresa por ticker'), { target: { value: 't854' } });
        expect(screen.getByRole('link', { name: 'T854' })).toBeTruthy();
        expect(screen.queryByRole('link', { name: 'T025' })).toBeNull();
        fireEvent.change(screen.getByLabelText('Buscar empresa por ticker'), { target: { value: '' } });
        fireEvent.click(screen.getByRole('button', { name: '6 y 12 meses (0)' }));
        expect(screen.getByText('Ninguna empresa coincide con la búsqueda y el grupo elegidos.')).toBeTruthy();
        fireEvent.click(screen.getByRole('button', { name: 'Pendientes (855)' }));
        expect(screen.getByRole('link', { name: 'T000' })).toBeTruthy();
    });
});

describe('perfiles: principiante llano, experto detalle abierto', () => {
    it('principiante: resumen llano y siguiente paso, página de 10', async () => {
        const tickers = Array.from({ length: 30 }, (_, i) => ({
            ticker: `P${String(i).padStart(2, '0')}`,
            best_horizon_reason: 'x',
            horizons: { '6M': stats(0), '12M': stats(0) },
        }));
        mocks.getTenantTrackRecord.mockResolvedValue({ ...tenant, tickers });
        render(
            <ExperienceModeProvider mode="principiante">{await TrackRecordPage()}</ExperienceModeProvider>,
        );
        expect(screen.getByText(/todavía no ha pasado tiempo suficiente/)).toBeTruthy();
        expect(screen.getByText(/Siguiente paso:/)).toBeTruthy();
        expect(screen.getByRole('link', { name: 'P09' })).toBeTruthy();
        expect(screen.queryByRole('link', { name: 'P10' })).toBeNull();
        // Detalle técnico plegado tras desplegable, no de entrada.
        expect(document.querySelector('details')).not.toBeNull();
        expect(document.querySelector('details')?.open).toBe(false);
    });

    it('experto: sin resumen llano y detalle de cálculo abierto', async () => {
        render(
            <ExperienceModeProvider mode="avanzado">{await TrackRecordPage()}</ExperienceModeProvider>,
        );
        expect(screen.queryByText(/Siguiente paso:/)).toBeNull();
        expect(screen.getByText(/Acierto: el precio real/)).toBeTruthy();
        expect(document.querySelector('details')).toBeNull();
    });
});
