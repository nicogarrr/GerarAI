import { describe, expect, it, vi } from 'vitest';

import {
    classifyScreenState,
    isLastGoodSnapshot,
    lastGoodRouteEvidence,
    resolveWithLastGood,
    sanitizeSnapshotHtml,
    screenForPathname,
    shouldSaveSnapshot,
    shouldServeSnapshot,
    LastGoodTimeoutError,
} from '@/lib/cache/last-good';

it('iguala el sello con claves reordenadas, pero distingue valores repetidos en otro orden', () => {
    const original = lastGoodRouteEvidence('/screener', new URLSearchParams('z=%C3%BAltimo&a=dos%20palabras&a=b'));
    expect(original).toBe(lastGoodRouteEvidence('/screener', [['a', 'dos palabras'], ['a', 'b'], ['z', 'último']]));
    expect(original).not.toBe(lastGoodRouteEvidence('/screener', new URLSearchParams('a=b&a=dos+palabras&z=%C3%BAltimo')));
});

describe('registro de pantallas motor', () => {
    it('cubre las pantallas pedidas', () => {
        const cases: Array<[string, string]> = [
            ['/screener', 'screener'],
            ['/screeners/abc', 'screener'],
            ['/propicks', 'propicks'],
            ['/propicks/estrategias', 'propicks'],
            ['/insider', 'insider'],
            ['/watchlist', 'watchlist'],
            ['/ownership', '13f'],
            ['/inversores', '13f'],
            ['/inversores/berkshire', '13f'],
            ['/temas', 'temas'],
            ['/cuellos', 'cuellos'],
            ['/research/news', 'noticias'],
            ['/recomendaciones', 'recomendaciones'],
            ['/track-record', 'track-record'],
            ['/knowledge', 'biblioteca'],
            ['/research/NVDA', 'ficha'],
            ['/research/NVDA/tesis', 'ficha'],
            ['/stocks/NVDA', 'ficha'],
            ['/comunidad', 'comunidad'],
            ['/macro-calendar', 'macro'],
            ['/mercados', 'macro'],
            ['/cripto', 'cripto'],
            ['/resumenes', 'resumenes'],
        ];
        for (const [path, screen] of cases) expect(screenForPathname(path), path).toBe(screen);
    });

    it('no toca cartera, alertas, DCA, calendario, acciones, impuestos ni ajustes', () => {
        for (const path of [
            '/portfolio',
            '/portfolio/riesgo',
            '/alerts',
            '/dca',
            '/calendar',
            '/calendar/resultados',
            '/corporate-actions',
            '/taxes',
            '/taxes/cosecha',
            '/settings',
            '/research/assistant',
            '/research',
            '/inicio',
            null,
            undefined,
        ]) {
            expect(screenForPathname(path), String(path)).toBeNull();
        }
        // La pestaña DCA embebida en ProPicks tampoco se captura.
        expect(screenForPathname('/propicks', '?tab=dca')).toBeNull();
        expect(screenForPathname('/propicks', '?tab=radar')).toBe('propicks');
    });
});

describe('clasificación de pantalla', () => {
    const rich = 'Datos de la pantalla con contenido real y suficiente detalle. '.repeat(10);

    it('buena solo con contenido y sin caída', () => {
        expect(classifyScreenState({ text: rich })).toBe('good');
        expect(shouldSaveSnapshot('good')).toBe(true);
        expect(shouldSaveSnapshot('partial')).toBe(false);
    });

    it('motor desconectado, error corto y vacío son caída servible', () => {
        expect(classifyScreenState({ text: rich, hasBackendOffline: true })).toBe('degraded');
        expect(classifyScreenState({ text: 'No se pudo cargar la pantalla.' })).toBe('degraded');
        expect(classifyScreenState({ text: 'Watchlist' })).toBe('empty');
        expect(shouldServeSnapshot('degraded')).toBe(true);
        expect(shouldServeSnapshot('empty')).toBe(true);
    });

    it('carga solo se sustituye vencido el plazo corto', () => {
        expect(classifyScreenState({ text: 'Cargando…', isBusy: true })).toBe('loading');
        expect(shouldServeSnapshot('loading')).toBe(false);
        expect(shouldServeSnapshot('loading', true)).toBe(true);
    });

    it('sección caída dentro de página con datos es parcial: ni guarda ni sustituye', () => {
        const state = classifyScreenState({ text: `${rich.repeat(4)} El motor no responde.` });
        expect(state).toBe('partial');
        expect(shouldSaveSnapshot(state)).toBe(false);
        expect(shouldServeSnapshot(state, true)).toBe(false);
    });
});

describe('instantánea', () => {
    it('valida la forma y descarta copias corruptas', () => {
        const good = {
            v: 1,
            screen: 'screener',
            route: '/screener',
            savedAt: '2026-12-15T07:00:00.000Z',
            html: '<p>copia</p>',
            textLength: 200,
        };
        expect(isLastGoodSnapshot(good)).toBe(true);
        expect(isLastGoodSnapshot({ ...good, screen: 'portfolio' })).toBe(false);
        expect(isLastGoodSnapshot({ ...good, savedAt: 'ayer' })).toBe(false);
        expect(isLastGoodSnapshot(null)).toBe(false);
    });

    it('sanea a solo lectura conservando enlaces de navegación', () => {
        const html = sanitizeSnapshotHtml(
            '<div id="x" onclick="evil()"><script>evil()</script>' +
                '<form><input value="secreto"></form><button>Comprar</button>' +
                '<a href="/research/NVDA">NVDA</a><a href="javascript:evil()">mal</a></div>',
            document,
        );
        expect(html).toContain('href="/research/NVDA"');
        expect(html).not.toContain('script');
        expect(html).not.toContain('onclick');
        expect(html).not.toContain('secreto');
        expect(html).not.toContain('Comprar');
        expect(html).not.toContain('javascript:');
        expect(html).not.toContain('id=');
    });
});

describe('resolveWithLastGood', () => {
    const snapshot = { data: ['copia'], savedAt: '2026-12-15T07:00:00.000Z' };

    it('dato vivo bueno se devuelve y se guarda como nueva copia', async () => {
        const write = vi.fn();
        const result = await resolveWithLastGood({
            load: async () => ['vivo'],
            read: () => snapshot,
            write,
            isGood: (data) => data.length > 0,
        });
        expect(result).toEqual({ data: ['vivo'], source: 'live' });
        expect(write).toHaveBeenCalledWith(['vivo']);
    });

    it('timeout corto, error y vacío sirven la última copia fechada', async () => {
        const timedOut = await resolveWithLastGood({
            load: () => new Promise<string[]>(() => undefined),
            read: () => snapshot,
            timeoutMs: 10,
        });
        expect(timedOut).toMatchObject({ data: ['copia'], source: 'last-good', failure: 'timeout', savedAt: snapshot.savedAt });

        const failed = await resolveWithLastGood({
            load: async () => { throw new Error('motor caído'); },
            read: () => snapshot,
        });
        expect(failed).toMatchObject({ source: 'last-good', failure: 'error' });

        const empty = await resolveWithLastGood({
            load: async () => [] as string[],
            read: () => snapshot,
            isGood: (data) => data.length > 0,
        });
        expect(empty).toMatchObject({ source: 'last-good', failure: 'empty' });
    });

    it('sin copia el fallo se propaga y el vacío vivo se devuelve honesto', async () => {
        await expect(
            resolveWithLastGood({
                load: () => new Promise<string[]>(() => undefined),
                read: () => null,
                timeoutMs: 10,
            }),
        ).rejects.toBeInstanceOf(LastGoodTimeoutError);
        await expect(
            resolveWithLastGood({ load: async () => [] as string[], read: () => null, isGood: (d) => d.length > 0 }),
        ).resolves.toEqual({ data: [], source: 'live', failure: 'empty' });
    });
});
