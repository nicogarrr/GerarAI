/**
 * Las pestañas de ManualDemoPanel que no son la inicial (Divisas, Posiciones,
 * Historial) montan su contenido solo al activarse: FxTicket, SplitTicket,
 * PositionsTable y LedgerTable viajan en chunks diferidos (next/dynamic) y no
 * en el bundle inicial de /paper-trading. Un import estático los devolvería
 * al bundle inicial sin que ningún test funcional lo notara.
 *
 * Dos comprobaciones por pestaña:
 *  - cierre: NINGÚN import estático del módulo, con alias o sin él (un
 *    `import { FxTicket as FT }` esquivaba el pin anterior);
 *  - precarga: el TabsTrigger precarga su chunk en hover/focus para que el
 *    primer clic no vea un panel vacío un frame.
 *
 * Ejecución: node --experimental-strip-types --test scripts/paper-trading-lazy-tabs-guard.test.ts
 */
import { describe, it } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';

const panel = readFileSync('components/paper-trading/ManualDemoPanel.tsx', 'utf8');
const LAZY = ['FxTicket', 'SplitTicket', 'PositionsTable', 'LedgerTable'] as const;

describe('paper-trading: pestañas secundarias diferidas', () => {
    for (const name of LAZY) {
        it(`${name} se importa con next/dynamic, no estático`, () => {
            assert.ok(panel.includes('const ' + name + ' = dynamic(load' + name + ','), name + ' viaja con next/dynamic');
            assert.doesNotMatch(panel, new RegExp(`import \{ ${name} \} from`));
        });
        it(`${name}: cierre, ningún import estático del módulo ni con alias`, () => {
            // Cualquier import estático de './Nombre' (default, namespace,
            // named con o sin alias) vuelve a meter el chunk en el eager.
            assert.doesNotMatch(panel, new RegExp(`^import\\s[^'\"]*['\"]\\./${name}['\"]`, 'm'));
        });
    }
    it('la pestaña inicial (OrderTicket) sigue eager', () => {
        assert.ok(panel.includes("import { OrderTicket } from './OrderTicket'"));
    });
    it('cada pestaña diferida precarga su chunk en hover y foco', () => {
        for (const [value, preload] of [['divisas', 'preloadDivisas'], ['posiciones', 'preloadPosiciones'], ['historial', 'preloadHistorial']] as const) {
            assert.ok(
                panel.includes(`value="${value}" onPointerEnter={${preload}} onFocus={${preload}}`),
                `la pestaña ${value} precarga con ${preload} en hover/focus`,
            );
        }
        assert.ok(panel.includes('const preloadDivisas = () => { void loadFxTicket(); void loadSplitTicket(); };'));
        assert.ok(panel.includes('const preloadPosiciones = () => { void loadPositionsTable(); };'));
        assert.ok(panel.includes('const preloadHistorial = () => { void loadLedgerTable(); };'));
    });
});
