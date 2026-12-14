/**
 * Diseño 2026-12-12 (orden de Nicolás: fuera el texto pequeño que no sirve):
 * ProPicks con notas y tarjetas legibles y la puntuación grande, sin fecha
 * triplicada; estrategias con Sharpe/DSR en llano y veredicto grande;
 * track-record legible; Screener sin «Oportunidades» (no es recomendación)
 * y con precio/cambio grandes en móvil.
 */
import { readFileSync } from 'node:fs';
import { join } from 'node:path';

import { describe, expect, it } from 'vitest';

const ROOT = join(__dirname, '..', '..', '..');
const src = (path: string) => readFileSync(join(ROOT, path), 'utf8');

describe('ProPicks: legible, cifra principal grande', () => {
    it('notas una sola vez tras la (i) y puntuación a 30 px', () => {
        const s = src('components/proPicks/EnhancedProPicksContent.tsx');
        // Las notas ya no son un bloque visible: viven una sola vez dentro
        // del InfoTip del encabezado de resultados.
        expect(s).toContain('<InfoTip');
        for (const key of ['dcfExcludedNote', 'marginNote', 'confidenceNote', 'gradeLegend', 'naNote']) {
            expect(s.match(new RegExp(`propicks\\.content\\.${key}`, 'g')) ?? [], key).toHaveLength(1);
        }
        expect(s).toContain('text-3xl font-bold tabular-nums');
        expect(s).not.toContain("t('signals.asOf'");
    });

    it('track-record: panel de prueba a 14 px con título grande', () => {
        const s = src('components/proPicks/TrackRecordView.tsx');
        expect(s).toContain('p-4 text-sm leading-6 text-gray-300');
        expect(s).toContain('text-base font-semibold text-gray-100');
    });

    it('estrategias: veredicto grande y jerga explicada en llano', () => {
        const card = src('components/strategyLab/StrategyAuditCard.tsx');
        expect(card).toContain('text-base font-medium text-zinc-200');
        const es = src('lib/i18n/messages/es/propicks.json');
        expect(es).toContain('Rentabilidad por riesgo (Sharpe)');
        expect(es).toContain('Fiabilidad tras probar muchas variantes (DSR)');
        const en = src('lib/i18n/messages/en/propicks.json');
        expect(en).toContain('Return per unit of risk (Sharpe)');
    });
});

describe('Screener: sin sonar a recomendación, cifras grandes', () => {
    it('título llano y precio/cambio grandes en la tarjeta móvil', () => {
        const s = src('app/(root)/screener/page.tsx');
        expect(s).toContain('text-lg font-bold tabular-nums text-gray-100');
        expect(s).toContain('text-sm text-gray-400 md:hidden');
        expect(s).not.toContain('text-xs text-gray-500 md:hidden');
        const es = src('lib/i18n/messages/es/screener.json');
        expect(es).toContain('Grandes compañías — {sector}');
        expect(es).not.toContain('Oportunidades — {sector}');
    });
});
