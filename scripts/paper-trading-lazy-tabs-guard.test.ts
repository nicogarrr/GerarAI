/**
 * Las pestañas de ManualDemoPanel que no son la inicial (Divisas, Posiciones,
 * Historial) montan su contenido solo al activarse: FxTicket, SplitTicket,
 * PositionsTable y LedgerTable viajan en chunks diferidos (next/dynamic) y no
 * en el bundle inicial de /paper-trading. Un import estático los devolvería
 * al bundle inicial sin que ningún test funcional lo notara.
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
            assert.match(panel, new RegExp(`const ${name} = dynamic\\(\\(\\) => import\\('\\./${name}'\\)`));
            assert.doesNotMatch(panel, new RegExp(`import \\{ ${name} \\} from`));
        });
    }
    it('la pestaña inicial (OrderTicket) sigue eager', () => {
        assert.match(panel, /import \{ OrderTicket \} from '\.\/OrderTicket'/);
    });
});
