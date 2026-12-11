/**
 * Lote 31 de cobertura frontend: propicks/unified-response (guardia zod del
 * contrato propicks-unified-v1 antes de exponerlo al view-model).
 */
import { describe, expect, it } from 'vitest';
import { hasRenderableUnifiedShape } from '@/lib/propicks/unified-response';

function validDatum(value: unknown = 1) {
    return { status: 'ok', value };
}
function validPick() {
    return {
        instrumentId: 'ins-1', asOf: '2026-12-10',
        listing: {
            ticker: 'SAN', name: 'Banco Santander',
            status: 'active', instrumentStatus: 'active', tradingStatus: 'trading',
        },
        quality: { score: validDatum(80), passed: true, reasonCodes: ['ROE_ALTO'] },
        valuation: { status: 'ok', price: validDatum(4.5), marginOfSafety: validDatum(0.2) },
        dca: { status: 'ok', level: validDatum('neutral'), periodState: 'confirmed' },
        tracking: { held: false, watched: true },
        eligibility: { state: 'investigate' },
        reviewReasons: [],
    };
}
function validResponse() {
    return {
        schemaVersion: 'propicks-unified-v1', status: 'ok', asOf: '2026-12-10',
        blocks: {
            quality: { status: 'ok' },
            valuation: { status: 'partial', error: { kind: 'timeout' } },
            dca: { status: 'empty', error: null },
            tracking: { status: 'error', error: { kind: 'rate_limited' } },
        },
        items: [validPick()],
    };
}

describe('hasRenderableUnifiedShape: el view-model solo ve contrato validado', () => {
    it('una respuesta completa y bien formada es renderizable', () => {
        expect(hasRenderableUnifiedShape(validResponse())).toBe(true);
    });
    it('schemaVersion distinta de propicks-unified-v1 -> no renderizable', () => {
        const r = validResponse() as Record<string, unknown>;
        r.schemaVersion = 'propicks-unified-v2';
        expect(hasRenderableUnifiedShape(r)).toBe(false);
    });
    it('falta un bloque (tracking) o su error.kind no es del catalogo -> no renderizable', () => {
        const r = validResponse();
        delete (r.blocks as Record<string, unknown>).tracking;
        expect(hasRenderableUnifiedShape(r)).toBe(false);
        const r2 = validResponse();
        r2.blocks.valuation.error = { kind: 'cosa_rara' as 'timeout' };
        expect(hasRenderableUnifiedShape(r2)).toBe(false);
    });
    it('estados fuera de catalogo (status, dataStatus, eligibility) -> no renderizable', () => {
        const r = validResponse() as { status: string; items: { eligibility: { state: string } }[] };
        r.status = 'medio-ok';
        expect(hasRenderableUnifiedShape(r)).toBe(false);
        const r2 = validResponse();
        (r2.items[0].quality.score as { status: string }).status = 'inventado';
        expect(hasRenderableUnifiedShape(r2)).toBe(false);
        const r3 = validResponse();
        r3.items[0].eligibility.state = 'compra_ya';
        expect(hasRenderableUnifiedShape(r3)).toBe(false);
    });
    it('datum.value admite numero, string, booleano y null; un objeto no', () => {
        for (const v of [7, 'alto', false, null]) {
            const r = validResponse();
            (r.items[0].quality.score as { value: unknown }).value = v;
            expect(hasRenderableUnifiedShape(r)).toBe(true);
        }
        const r = validResponse();
        (r.items[0].quality.score as { value: unknown }).value = { precio: 7 };
        expect(hasRenderableUnifiedShape(r)).toBe(false);
    });
    it('campos nullish del contrato: name, passed, periodState, held/watched pueden faltar', () => {
        const r = validResponse();
        (r.items[0].listing as { name?: unknown }).name = undefined;
        (r.items[0].quality as { passed?: unknown }).passed = undefined;
        (r.items[0].dca as { periodState?: unknown }).periodState = undefined;
        expect(hasRenderableUnifiedShape(r)).toBe(true);
        // Pero un enum presente con valor fuera de catalogo no cuela.
        const r2 = validResponse();
        (r2.items[0].dca as { periodState?: string }).periodState = 'a_medias';
        expect(hasRenderableUnifiedShape(r2)).toBe(false);
    });
    it('items no-array o respuesta que no es objeto -> no renderizable', () => {
        expect(hasRenderableUnifiedShape(null)).toBe(false);
        expect(hasRenderableUnifiedShape('propicks-unified-v1')).toBe(false);
        const r = validResponse() as Record<string, unknown>;
        r.items = { 0: validPick() };
        expect(hasRenderableUnifiedShape(r)).toBe(false);
    });
});
