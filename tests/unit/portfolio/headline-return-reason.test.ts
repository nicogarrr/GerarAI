import { describe, expect, it } from 'vitest';

import { headlineReturnReasonText, headlineReturnUnavailableText } from '@/lib/portfolio/headline-return-reason';
import type { TranslateFn } from '@/lib/i18n/translate';

// Traductor falso que devuelve la clave (y sus variables): el test fija
// QUÉ motivo se elige, no el texto, que vive en los diccionarios.
const t = ((key: string, vars?: Record<string, string | number>) =>
    vars ? `${key}:${Object.values(vars).join('|')}` : key) as TranslateFn;

describe('headlineReturnReasonText', () => {
    it('traduce el motivo declarado por el backend', () => {
        expect(headlineReturnReasonText(t, 'sin_tramo_continuo', null))
            .toBe('portfolio.tearsheetExtra.performanceReasons.noContinuousStretch');
        expect(headlineReturnReasonText(t, 'xirr_sin_raiz', null))
            .toBe('portfolio.tearsheetExtra.performanceReasons.noRoot');
        expect(headlineReturnReasonText(t, 'xirr_varias_raices', null))
            .toBe('portfolio.tearsheetExtra.performanceReasons.multipleRoots');
        expect(headlineReturnReasonText(t, 'xirr_raiz_no_verificable', null))
            .toBe('portfolio.tearsheetExtra.performanceReasons.unverifiedRoots');
        // Motivos accionables separados: caja antigua vs sin valorar.
        expect(headlineReturnReasonText(t, 'caja_antigua', null))
            .toBe('portfolio.tearsheetExtra.performanceReasons.staleCash');
        expect(headlineReturnReasonText(t, 'posiciones_sin_valorar', null))
            .toBe('portfolio.tearsheetExtra.performanceReasons.unvaluedPositions');
        // Motivos que el motor emitía y caían al genérico: cada uno con
        // su explicación accionable, no «faltan fotos».
        expect(headlineReturnReasonText(t, 'retornos_desalineados', null))
            .toBe('portfolio.tearsheetExtra.performanceReasons.misalignedReturns');
        expect(headlineReturnReasonText(t, 'retorno_no_finito', null))
            .toBe('portfolio.tearsheetExtra.performanceReasons.nonFiniteReturn');
        expect(headlineReturnReasonText(t, 'fechas_no_crecientes', null))
            .toBe('portfolio.tearsheetExtra.performanceReasons.nonIncreasingDates');
        expect(headlineReturnReasonText(t, 'flujo_no_finito', null))
            .toBe('portfolio.tearsheetExtra.performanceReasons.nonFiniteFlow');
    });

    it('el tramo corto declara sus días', () => {
        expect(headlineReturnReasonText(t, 'tramo_corto_sin_anualizar', 12))
            .toBe('portfolio.tearsheetExtra.performanceShort:12');
    });

    it('sin motivo conocido no inventa una causa', () => {
        expect(headlineReturnReasonText(t, null, null))
            .toBe('portfolio.tearsheetExtra.performanceReasons.unavailable');
        expect(headlineReturnReasonText(t, 'motivo_nuevo', null))
            .toBe('portfolio.tearsheetExtra.performanceReasons.unavailable');
    });

    it('la línea compacta lleva etiqueta y motivo', () => {
        expect(headlineReturnUnavailableText(t, 'flujos_ambiguos', null)).toContain(
            'portfolio.tearsheetExtra.performanceMissing:portfolio.tearsheetExtra.mwrrLabel|',
        );
    });
});
