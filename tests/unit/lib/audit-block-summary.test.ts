import { describe, expect, it } from 'vitest';
import { auditBlockSummary } from '@/lib/research/audit-block-summary';

type Audit = Parameters<typeof auditBlockSummary>[0][number];
const conflict = (over: Partial<Audit> = {}): Audit => ({
    passed: false, created_at: '2026-11-13T10:00:00Z', data_conflicts: ['Conflicting claim'],
    unsupported_claims: [], required_fixes: [], ...over,
});

describe('source audit summary', () => {
    it('counts only returned audits, including a passed result between blocked ones', () => {
        const rows = [conflict(), conflict({ passed: true }), conflict({ created_at: '2026-10-07T10:00:00.000000+00:00' }), ...Array.from({ length: 97 }, () => conflict())];
        expect(auditBlockSummary(rows)).toEqual({
            total: 100, blocked: 99, oldest: new Date('2026-10-07T10:00:00Z'),
            reasons: ['research.auditBlockReason.conflicts'], nextSteps: ['research.auditBlockNext.conflicts'],
        });
    });

    it('uses only shared categories and never incorporates raw claims or fixes', () => {
        const rows = [conflict({ data_conflicts: ['sec_fmp_mismatch'], required_fixes: ['Other fix'] }), conflict({ data_conflicts: ['Unrelated claim'], unsupported_claims: ['Only one row'] })];
        const summary = auditBlockSummary(rows);
        expect(summary?.reasons).toEqual(['research.auditBlockReason.conflicts']);
        expect(JSON.stringify(summary)).not.toMatch(/sec_fmp_mismatch|Unrelated claim|Other fix|Only one row/);
    });

    it('mentions each category shared by all, not merely the first reason or most common fix', () => {
        const rows = [conflict({ data_conflicts: [], unsupported_claims: ['x'], required_fixes: ['No calculation trace -> no valuation.'] }),
            conflict({ data_conflicts: [], required_fixes: ['Faltan entradas de valoración (variables del modelo): terminal_growth', 'Add source_id to every material claim.'] })];
        expect(auditBlockSummary(rows)?.reasons).toEqual(['research.auditBlockReason.unsupported', 'research.auditBlockReason.valuation']);
    });

    it('suppresses weak-only records, mixed causes, one blocked record, and empty history', () => {
        const weakOnly = { ...conflict({ data_conflicts: [] }), weak_claims: ['SEC/FMP reconciliation missing for reported financial facts.'] };
        expect(auditBlockSummary([weakOnly, weakOnly])).toBeNull();
        expect(auditBlockSummary([conflict(), conflict({ data_conflicts: [], unsupported_claims: ['X'] })])).toBeNull();
        expect(auditBlockSummary([conflict(), conflict({ passed: true })])).toBeNull();
        expect(auditBlockSummary([])).toBeNull();
    });

    it.each([null, '', '2026-02-31T12:00:00Z', '2026-11-10T00:00:00', 'unparseable'])('does not infer an oldest date when any blocked date is %s', (created_at) => {
        expect(auditBlockSummary([conflict(), conflict({ created_at })])).toBeNull();
    });
});
