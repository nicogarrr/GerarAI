import { render, screen } from '@testing-library/react';
import { expect, it } from 'vitest';
import { SourceAuditBlockNotice } from '@/components/research/SourceAuditBlockNotice';

const rows = ['2026-11-10T12:00:00Z', '2026-11-15T12:00:00Z'].map(created_at => ({
    passed: false, created_at, required_fixes: [], unsupported_claims: [], data_conflicts: ['Raw claim'],
}));

it.each([
    ['es', 'Bloqueadas: 2 de las 2 auditorías consultadas', 'datos en conflicto', 'resolver las discrepancias entre fuentes'],
    ['en', 'Blocked: 2 of 2 audits retrieved', 'conflicting data', 'resolve discrepancies between sources'],
] as const)('summarizes the observed scope and localized next step in %s', (locale, scope, reason, step) => {
    render(<SourceAuditBlockNotice audits={rows} locale={locale} />);
    expect(screen.getByRole('status')).toHaveTextContent(scope);
    expect(screen.getByRole('status')).toHaveTextContent(reason);
    expect(screen.getByRole('status')).toHaveTextContent(step);
    expect(screen.queryByText(/Raw claim/)).not.toBeInTheDocument();
});
