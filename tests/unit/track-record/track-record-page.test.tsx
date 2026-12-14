import { prerender } from 'react-dom/static';
import { readFileSync } from 'node:fs';
import { beforeEach, describe, expect, it, vi } from 'vitest';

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

const stats = (samples: number, hits = 0, hitRate: number | null = null) => ({
    samples, hits, hit_rate: hitRate, median_abs_error: null, median_signed_error: null, touched_rate: null,
});

const tenant = {
    status: 'ready',
    best_horizon: null,
    best_horizon_reason: 'insufficient_samples',
    calibration: {},
    first_maturity_date: null,
    horizons: { '6M': stats(3, 2, 0.67), '12M': stats(0) },
    last_computed_at: null,
    min_samples_best_horizon: 3,
    versions_tracked: 5,
    tickers: [
        { ticker: 'ASTS', best_horizon_reason: 'insufficient_samples', horizons: { '6M': stats(3, 2, 0.67), '12M': stats(0) } },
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
    it('con datos: tarjeta y filas por empresa; sin muestras va N/D, nunca un 0 % inventado', async () => {
        const markup = await html();
        expect(markup).toContain('track-record-card-stub');
        expect(markup).toContain('decision-ledger-stub');
        expect(markup).toContain('Por empresa');
        expect(markup).toContain('href="/research/ASTS"');
        // El espacio antes de % es NBSP en es-ES: \s* lo cubre.
        expect(markup).toMatch(/6M: 67\s*% \(2\/3\)/);
        expect(markup).toContain('12M: N/D');
        expect(markup).not.toMatch(/12M: 0\s*%/);
        // La frontera es samples > 0: con >= 0 se pintaría «N/D (0/0)».
        expect(markup).not.toContain('(0/0)');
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

    it('los links de ticker y «volver» son objetivo táctil de 44px (tokens exactos)', async () => {
        const markup = await html();
        for (const href of ['/research/ASTS', '/research']) {
            const tokens = classTokens(markup, href);
            for (const token of ['inline-flex', 'min-h-11', 'items-center']) {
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
