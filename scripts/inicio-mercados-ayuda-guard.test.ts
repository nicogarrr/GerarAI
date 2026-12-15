/**
 * Inicio/Mercados/Ayuda (auditoría móvil 2026-12-14, notas 6,5/7,5/7,0):
 * - La foto de mercado compartida (Inicio/Explorar/Descubrir) declara
 *   fuente y corte visibles en la rejilla, no solo tras la (i), y la
 *   cabecera de Inicio no duplica la fuente.
 * - Mercados: hijos del hub y accesos por horizonte en una fila
 *   scrollable en móvil, sin apelotonarse en varias filas de chips.
 * - Ayuda consciente de sesión: tour y primeros pasos (enlaces a
 *   /inicio) solo con sesión; el aviso de login solo sin sesión.
 * - «Tu cartera hoy»: el esqueleto móvil no reserva cuatro filas vacías.
 * Ejecución: node --experimental-strip-types --test scripts/inicio-mercados-ayuda-guard.test.ts
 */
import { describe, it } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';

const read = (path: string) => readFileSync(path, 'utf8');
const grid = read('components/market/MarketIndicesGrid.tsx');
const strip = read('components/market/HomeMarketStrip.tsx');
const mercados = read('app/(root)/mercados/page.tsx');
const hubChildren = read('components/layout/HubChildren.tsx');
const help = read('components/help/HelpTabs.tsx');
const home = read('components/PersonalizedOverview.tsx');
const esHome = JSON.parse(read('lib/i18n/messages/es/home.json'));
const enHome = JSON.parse(read('lib/i18n/messages/en/home.json'));
const esMarkets = JSON.parse(read('lib/i18n/messages/es/markets.json'));
const enMarkets = JSON.parse(read('lib/i18n/messages/en/markets.json'));

describe('foto de mercado única con fuente y corte visibles', () => {
    it('la rejilla compartida pinta fuente+corte y cae a solo fuente sin hora', () => {
        assert.match(grid, /data-testid="market-source-cut"/);
        assert.match(grid, /home\.market\.sourceCut/);
        assert.match(grid, /home\.market\.source'/);
        assert.match(esHome.market.sourceCut, /Yahoo Finance.*\{time\}.*Madrid/);
        assert.match(enHome.market.sourceCut, /Yahoo Finance.*\{time\}.*Madrid/);
    });

    it('Inicio no duplica la fuente en cabecera y Mercados la nombra en el pie', () => {
        assert.doesNotMatch(strip, /home\.market\.source'/);
        // Copy vigente: nombra la fuente y la excepción EUR/USD (referencia BCE).
        assert.match(esMarkets.live.footer, /^Yahoo Finance, salvo EUR\/USD: referencia diaria del BCE/);
        assert.match(enMarkets.live.footer, /^Yahoo Finance, except EUR\/USD: ECB daily reference/);
        assert.match(esMarkets.live.updatedAt, /Yahoo Finance/);
    });
});

describe('Mercados móvil sin chips apelotonados', () => {
    it('accesos por horizonte: fila scrollable en móvil, wrap en sm+', () => {
        // Forma vigente (#9383): sin scroll horizontal en móvil; wrap en todos
        // los viewports con objetivos de 48px.
        assert.match(mercados, /className="mb-4 flex flex-wrap gap-2"/);
        assert.match(mercados, /min-h-12 items-center rounded-lg border border-gray-800/);
    });

    it('hijos del hub compactos: misma fila scrollable', () => {
        // Misma decisión #9383 en los hijos del hub: wrap total, chips de 44px.
        assert.match(hubChildren, /<ul className="flex flex-wrap gap-2">/);
        assert.match(hubChildren, /<li key=\{href\} className="min-w-0 max-w-full">/);
        assert.match(hubChildren, /min-h-11 min-w-11/);
    });
});

describe('Ayuda consciente de sesión', () => {
    it('tour y primeros pasos solo con sesión; aviso de login solo sin ella', () => {
        const tour = help.indexOf('help.tourReplay');
        const gate = help.lastIndexOf('{signedIn ? (<>', tour);
        assert.ok(gate !== -1 && gate < tour, 'tourReplay debe ir tras la puerta signedIn');
        assert.match(help, /\{signedIn \? null : \(/);
    });
});

describe('Tu cartera hoy compacta en móvil', () => {
    it('el esqueleto reserva dos filas en móvil y cuatro en sm+', () => {
        assert.match(home, /index >= 2 \? 'hidden h-11 w-full sm:block'/);
    });
});
