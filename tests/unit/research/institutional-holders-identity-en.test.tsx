import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';

import { InstitutionalHoldersPanel } from '@/components/research/InstitutionalHoldersPanel';
import { createTranslator } from '@/lib/i18n/translate';
import type { InstitutionalHolders } from '@/lib/research/institutional-holders';

const noIdentity: InstitutionalHolders = {
  status: 'sin_identificador', ticker: 'DEMO.A', name: 'Demo A', cusip: null,
  identity_source: null, top_holders: [], buyers: [], sellers: [], limitations: [],
};
const es = createTranslator('es');

const reasons = [
  [es('ownership.backendText.sameShareClassConflict'), 'Identity conflict: the references for the same share class do not match.'],
  [es('ownership.backendText.sharedCusipConflict'), 'Identity conflict: two share classes share the same CUSIP.'],
] as const;

describe('InstitutionalHoldersPanel: identity reason', () => {
  it.each(reasons)('shows the specific backend reason in ES and EN: %s', (reason, translated) => {
    const data = { ...noIdentity, identity_source: reason };
    const { rerender } = render(<InstitutionalHoldersPanel data={data} locale="es" />);
    expect(screen.getByRole('status')).toHaveTextContent(reason);
    rerender(<InstitutionalHoldersPanel data={data} locale="en" />);
    expect(screen.getByRole('status')).toHaveTextContent(translated);
    expect(screen.getByRole('status')).not.toHaveTextContent(reason);
    expect(screen.queryByRole('list')).not.toBeInTheDocument();
  });

  it.each([null, '', '  ', 'Un motivo nuevo del backend'])('keeps the EN generic fallback without a known translation (%s)', (identity_source) => {
    render(<InstitutionalHoldersPanel data={{ ...noIdentity, identity_source }} locale="en" />);
    expect(screen.getByRole('status')).toHaveTextContent('No verified CUSIP: cannot match against 13F.');
  });

  it('does not use the identity reason for an unlinked snapshot', () => {
    const data = { ...noIdentity, status: 'sin_snapshot_vinculado' as const, identity_source: reasons[0][0] };
    render(<InstitutionalHoldersPanel data={data} locale="en" />);
    expect(screen.getByRole('status')).toHaveTextContent('Data is pending recalculation for the current identifier.');
    expect(screen.getByRole('status')).not.toHaveTextContent('Identity conflict');
  });
});
