import { describe, it } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';

/**
 * El panel DCA no anuncia «evaluación desactivada en el servidor»
 * (decisión del dueño 15-dic-2026: textos de no activado fuera).
 * El botón «Ejecutar pendientes ahora» sigue ahí para recalcular.
 */
const panel = readFileSync('components/watchlist/DcaSignalsPanel.tsx', 'utf8');

describe('panel DCA sin textos de no activado', () => {
    it('no pinta el aviso de evaluación desactivada ni sus claves', () => {
        assert.ok(!panel.includes('dca-evaluation-disabled'));
        assert.ok(!panel.includes('evalOffStale'));
        assert.ok(!panel.includes('evalOffEmpty'));
        const esPanel = JSON.parse(readFileSync('lib/i18n/messages/es/watchlist.json', 'utf8')).dca.panel;
        assert.equal(esPanel.evalOffStale, undefined);
        assert.equal(esPanel.evalOffEmpty, undefined);
    });
    it('el botón de ejecutar pendientes sigue presente', () => {
        assert.match(panel, /DcaEvaluateButton/);
    });
});
