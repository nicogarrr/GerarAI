/**
 * Guard de primer pintado de /portfolio: la página solo espera la lectura
 * esencial (summary) antes de devolver JSX; las lecturas tolerantes viajan
 * como promesas y cada panel las desenvuelve con use() dentro de su propio
 * <Suspense> con reserva de espacio. Si alguien vuelve a `await Promise.all`,
 * la página entera queda bloqueada por el módulo más lento (medido en prod
 * 17-nov-2026: TTFB 0,3 s pero primer contenido a los 9,6 s) y este guard lo
 * pilla.
 * Ejecución: node --experimental-strip-types --test scripts/portfolio-streaming-first-paint-guard.test.ts
 */
import { describe, it } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { dirname, join } from 'node:path';

const here = dirname(fileURLToPath(import.meta.url));
const root = join(here, '..');
const source = (relativePath: string): string => readFileSync(join(root, relativePath), 'utf8');

describe('portfolio: primer pintado solo con la lectura esencial', () => {
    const page = source('app/(root)/portfolio/page.tsx');
    const tabs = source('components/portfolio/PortfolioTabs.tsx');

    it('la página no reintroduce await Promise.all', () => {
        assert.ok(!page.includes('await Promise.all'), 'page.tsx no debe volver a esperar a todas las lecturas');
        assert.match(page, /await (?:ssr\.measure\('summary', \(\) => )?summaryPromise/, 'page.tsx solo espera summaryPromise antes de devolver JSX');
        assert.equal((page.match(/\bawait\s+\w*Promise\b/g) ?? []).filter((m) => !m.includes('summaryPromise')).length, 0, 'ninguna otra promesa de lectura se espera en la pagina');
        assert.ok(page.includes("createSsrTimer") && page.includes("scope: 'page'"), 'la pagina deja su timing (scope=page)');
    });

    it('las lecturas tolerantes se pasan a PortfolioTabs como promesas', () => {
        assert.match(page, /const historyPromise = getPortfolioHistory\(userId, historyKind, offset, HISTORY_PAGE_SIZE\)\.then\(/);
        for (const prop of ['history', 'scores', 'tearsheet', 'forecast', 'dividends', 'moves', 'wealth', 'partialMessage']) {
            assert.match(page, new RegExp(`\\b${prop}:\\s*${prop}Promise\\b`), `la lectura ${prop} viaja como promesa tolerante`);
            assert.match(page, new RegExp(`\\b${prop}=\\{tolerant\\.${prop}\\}`), `PortfolioTabs recibe ${prop} sin resolver`);
        }
        assert.match(page, /<PortfolioXraySlot .*promise=\{tolerant\.xray\}/, 'X-Ray conserva su límite de streaming');
    });

    it('cada panel tolerante se desenvuelve con use() dentro de <Suspense>', () => {
        assert.ok(tabs.includes('use(promise)'), 'PortfolioTabs desenvuelve las lecturas con use()');
        const boundaries = (tabs.match(/<Suspense /g) ?? []).length;
        assert.ok(boundaries >= 8, `esperaba >= 8 límites <Suspense> (aviso, botonera, gráfico, tearsheet, previsión, dividendos, movimientos y factores), hay ${boundaries}`);
        assert.ok(tabs.includes('loading: TabFallback') && tabs.includes('skeleton={<TabSkeleton />}'), 'los paneles tolerantes reservan sitio con TabSkeleton');
        // La carga diferida declara el error del chunk y tiene plazo: sin
        // esto una pestaña quedaba en una tarjeta vacía para siempre.
        assert.ok(tabs.includes('error?: Error | null') && tabs.includes('retry?: () => void'), 'TabFallback recibe error/retry de next/dynamic');
        assert.ok(tabs.includes('skeleton={<TabSkeleton />}') && tabs.includes('<TimedTabFallback skeleton={<TabSkeleton />} />'), 'TabFallback pone plazo al esqueleto');
    });

    it('el gráfico NAV reserva su altura fija mientras llega la lectura', () => {
        assert.ok(tabs.includes('h-[200px]'), 'la caja de 200px del gráfico debe mantenerse para no desplazar el tearsheet');
        assert.ok(tabs.includes('NavChartLoading'), 'el fallback del gráfico anuncia la carga (role=status)');
    });
});
