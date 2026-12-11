import { render, screen } from '@testing-library/react';
import { expect, it, vi } from 'vitest';

vi.mock('@/components/research/ExternalNewsHeadline', () => ({
    ExternalNewsHeadline: ({ headline }: { headline: string }) => <span data-testid="external-translation">{headline}</span>,
}));
import TriggeredAlertEvidence from '@/components/alerts/TriggeredAlertEvidence';
import type { TriggeredAlertDelivery } from '@/lib/actions/alerts.actions';
import { createTranslator } from '@/lib/i18n/translate';

const item: TriggeredAlertDelivery = {
    id: 1, title: 'Notice', message: 'Original notice body', severity: 'low', status: 'open',
    ticker: 'TEST', alert_type: 'news_material_update', channels: [], deliveries: {},
    triggeredAt: null, createdAt: '2026-12-10T12:00:00Z', sourceUrl: null,
    companyName: 'Test Co', eventDate: null, eventDateSource: null, eventForm: null,
    eventHeadline: 'Synthetic headline',
};

it('separates the recorded external source, thesis and original notice', () => {
    const url = 'https://www.sec.gov/Archives/fixture';
    render(<TriggeredAlertEvidence item={{ ...item, sourceUrl: url, publicSourceHeadline: 'Synthetic headline' }} t={createTranslator('en')} locale="en" />);
    const source = screen.getByRole('link', { name: 'Open event source' });
    expect(source).toHaveAttribute('href', url);
    expect(source).toHaveAttribute('target', '_blank');
    expect(source).toHaveAttribute('rel', 'noopener noreferrer');
    expect(screen.getByText('View alert details').tagName).toBe('SUMMARY');
    expect(screen.getByTestId('external-translation')).toHaveTextContent('Synthetic headline');
    expect(screen.getByText('Synthetic headline').closest('a')).toBeNull();
    expect(screen.getAllByRole('link').map((link) => link.getAttribute('href'))).toEqual([url, '/research/TEST?view=thesis']);
});

it.each([null, '/apparent-source', 'javascript:void(0)'])('does not substitute a source when the URL is unusable (%s)', (sourceUrl) => {
    render(<TriggeredAlertEvidence item={{ ...item, ticker: null, sourceUrl, publicSourceHeadline: 'Synthetic headline' }} t={createTranslator('es')} locale="es" />);
    expect(screen.getByText('La alerta no incluye un enlace a la fuente.')).toBeVisible();
    expect(screen.queryByRole('link')).not.toBeInTheDocument();
    expect(screen.queryByTestId('external-translation')).not.toBeInTheDocument();
});


it('does not send a legacy or generated title to translation even with a link', () => {
    render(<TriggeredAlertEvidence item={{ ...item, sourceUrl: 'https://example.com/story' }} t={createTranslator('en')} locale="en" />);
    expect(screen.getByText('Synthetic headline')).toBeVisible();
    expect(screen.queryByTestId('external-translation')).not.toBeInTheDocument();
});
