import { describe, expect, it } from 'vitest';
import { mergeSnapshotBatches } from '@/lib/research/load-snapshots';

const norm = (ticker: string) => ticker.trim().toUpperCase();

describe('mergeSnapshotBatches', () => {
    it('un ticker pedido que no llega ni en snapshots ni en missing es no legible', () => {
        const out = mergeSnapshotBatches(['AAA', 'BBB', 'CCC'], 3, [{ snapshots: { AAA: 1 }, missing: ['CCC'] }], norm);
        expect(Object.keys(out.snapshots)).toEqual(['AAA']);
        expect([...out.unreadable].sort()).toEqual(['BBB', 'CCC']);
    });

    it('lote fallido (null): todos sus tickers no legibles, los demás lotes se conservan', () => {
        const out = mergeSnapshotBatches(['AAA', 'BBB', 'CCC'], 2, [null, { snapshots: { CCC: 3 } }], norm);
        expect([...out.unreadable].sort()).toEqual(['AAA', 'BBB']);
        expect(out.snapshots).toEqual({ CCC: 3 });
    });

    it('normaliza claves y descarta missing vacíos; nada se fabrica', () => {
        const out = mergeSnapshotBatches(['AAA', 'BBB'], 5, [{ snapshots: { aaa: 1 }, missing: [null, undefined, '', ' bbb '] }], norm);
        expect(out.snapshots).toEqual({ AAA: 1 });
        expect([...out.unreadable]).toEqual(['BBB']);
    });

    it('respuesta completa: sin no legibles', () => {
        const out = mergeSnapshotBatches(['AAA', 'BBB'], 5, [{ snapshots: { AAA: 1, BBB: 2 } }], norm);
        expect(out.unreadable.size).toBe(0);
    });

    it('sin tickers: nada', () => {
        expect(mergeSnapshotBatches([], 5, [], norm)).toEqual({ snapshots: {}, unreadable: new Set() });
    });
});
