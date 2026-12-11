const BLOCK_REASONS = {
    conflicts: {
        reason: 'research.auditBlockReason.conflicts',
        fix: 'Resolve data conflicts before saving final thesis.',
        next: 'research.auditBlockNext.conflicts',
    },
    unsupported: {
        reason: 'research.auditBlockReason.unsupported',
        fix: 'Add source_id to every material claim.',
        next: 'research.auditBlockNext.unsupported',
    },
    valuation: {
        reason: 'research.auditBlockReason.valuation',
        fix: /^No calculation trace -> no valuation\.$/,
        next: 'research.auditBlockNext.valuation',
    },
} as const;

type BlockReason = keyof typeof BLOCK_REASONS;
type BlockAudit = {
    passed: boolean;
    created_at?: string | null;
    required_fixes: readonly string[];
    unsupported_claims: readonly string[];
    data_conflicts: readonly string[];
};

function hasBlockReason(audit: BlockAudit, reason: BlockReason): boolean {
    const fix = BLOCK_REASONS[reason].fix;
    if (audit.required_fixes.some((item) => typeof fix === 'string' ? item === fix : fix.test(item))) return true;
    if (reason === 'conflicts') return audit.data_conflicts.length > 0;
    if (reason === 'unsupported') return audit.unsupported_claims.length > 0;
    return audit.required_fixes.some((fix) => /^Missing valuation inputs:\s*\S/i.test(fix) || /^Faltan entradas de valoración \(variables del modelo\):\s*\S/i.test(fix));
}

function auditTimestamp(value: string | null | undefined): number {
    // DB timestamps are ISO datetimes with an explicit timezone. Reject
    // normalized impossible dates, and don't guess a timezone for old rows.
    const day = value?.match(/^(\d{4}-\d{2}-\d{2})T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})$/)?.[1];
    if (!day || !value) return NaN;
    const midnight = new Date(`${day}T00:00:00Z`);
    return Number.isFinite(midnight.getTime()) && midnight.toISOString().startsWith(day) ? Date.parse(value) : NaN;
}

/** Summarize only the returned rows and shared, documented blocking categories. */
export function auditBlockSummary(audits: readonly BlockAudit[]) {
    const blocked = audits.filter((audit) => audit.passed === false);
    if (blocked.length < 2) return null;
    const common = (Object.keys(BLOCK_REASONS) as BlockReason[])
        .filter((reason) => blocked.every((audit) => hasBlockReason(audit, reason)));
    if (!common.length) return null;
    const dates = blocked.map((audit) => auditTimestamp(audit.created_at));
    if (dates.some((date) => !Number.isFinite(date))) return null;
    return {
        blocked: blocked.length,
        total: audits.length,
        oldest: new Date(Math.min(...dates)),
        reasons: common.map((reason) => BLOCK_REASONS[reason].reason),
        nextSteps: common.map((reason) => BLOCK_REASONS[reason].next),
    };
}
