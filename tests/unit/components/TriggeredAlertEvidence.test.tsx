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
    const source = screen.getByRole('link', { name: 'Open event source · SEC EDGAR' });
    expect(source).toHaveAttribute('href', url);
    expect(source).toHaveAttribute('target', '_blank');
    expect(source).toHaveAttribute('rel', 'noopener noreferrer');
    expect(screen.getByText('View alert details').tagName).toBe('SUMMARY');
    expect(screen.getByTestId('external-translation')).toHaveTextContent('Synthetic headline');
    expect(screen.getByText('Synthetic headline').closest('a')).toBeNull();
    expect(screen.getAllByRole('link').map((link) => link.getAttribute('href'))).toEqual([url, '/research/TEST?view=fuentes#thesis-alert-1']);
});

it.each([null, '/apparent-source', 'javascript:void(0)'])('does not substitute a source when the URL is unusable (%s)', (sourceUrl) => {
    render(<TriggeredAlertEvidence item={{ ...item, ticker: null, sourceUrl, publicSourceHeadline: 'Synthetic headline' }} t={createTranslator('es')} locale="es" />);
    // Sin fuente no se repite la frase de ausencia en cada tarjeta.
    expect(screen.queryByText('La alerta no incluye un enlace a la fuente.')).not.toBeInTheDocument();
    expect(screen.queryByRole('link')).not.toBeInTheDocument();
    expect(screen.queryByTestId('external-translation')).not.toBeInTheDocument();
});


it('does not send a legacy or generated title to translation even with a link', () => {
    render(<TriggeredAlertEvidence item={{ ...item, sourceUrl: 'https://example.com/story' }} t={createTranslator('en')} locale="en" />);
    expect(screen.getByText('Synthetic headline')).toBeVisible();
    expect(screen.queryByTestId('external-translation')).not.toBeInTheDocument();
});

it('pinta la anomalía solo cuando el movimiento es destacado o extremo', () => {
    render(<TriggeredAlertEvidence item={{ ...item, anomaly: { severity: 'extremo', todayPct: -8, percentileAbs: 100, sessions: 60 } }} t={createTranslator('es')} locale="es" />);
    expect(screen.getByTestId('alert-anomaly')).toHaveTextContent('Movimiento extremo');
    expect(screen.getByTestId('alert-anomaly')).toHaveTextContent('60 sesiones');
});

it('sin anomalía (movimiento normal) no añade ruido', () => {
    render(<TriggeredAlertEvidence item={{ ...item, anomaly: null }} t={createTranslator('es')} locale="es" />);
    expect(screen.queryByTestId('alert-anomaly')).toBeNull();
});

it.each([['es', 'Original: Crítica'], ['en', 'Original: Critical']] as const)(
    'conserva la prioridad original en el detalle al recibir la efectiva del servidor (%s)', (locale, label) => {
        render(<TriggeredAlertEvidence item={{ ...item, severity: 'medium', originalSeverity: 'critical', eventHeadline: null }}
            t={createTranslator(locale)} locale={locale} />);
        expect(screen.getByText(label).closest('details')).not.toBeNull();
        expect(screen.getByText(label)).not.toBeVisible();
    },
);

it('declara las copias del mismo hecho agrupadas por el triaje', () => {
    render(<TriggeredAlertEvidence item={{ ...item, groupedCount: 2 }} t={createTranslator('es')} locale="es" />);
    expect(screen.getByTestId('alert-grouped-copies')).toHaveTextContent('3 copias del mismo hecho, agrupadas');
});

it('sin titular ni texto propio no pinta un desplegable vacío', () => {
    render(<TriggeredAlertEvidence item={{ ...item, title: '', message: '', severity: 'medium', eventHeadline: null, publicSourceHeadline: null }} t={createTranslator('es')} locale="es" />);
    expect(screen.getByText(/no trae titular verificable/)).toBeVisible();
    expect(screen.queryByText('Ver detalles de la alerta')).not.toBeInTheDocument();
});

it('titular y fuente en una firma: el enlace se lee como la fuente, no como instrucción', () => {
    render(<TriggeredAlertEvidence item={{ ...item, sourceUrl: 'https://www.reuters.com/markets/story', sourceName: 'Reuters' }} t={createTranslator('es')} locale="es" />);
    const source = screen.getByRole('link', { name: 'Abrir fuente del evento · Reuters' });
    expect(source.textContent).toContain('Reuters');
    expect(source.textContent).not.toContain('Abrir fuente');
});

it('sin desplegable cuando el detalle solo repite el titular ya mostrado', () => {
    render(<TriggeredAlertEvidence item={{
        ...item,
        title: 'Noticia sobre TEST: Synthetic headline',
        message: 'Synthetic headline',
        sourceUrl: 'https://example.com/story',
    }} t={createTranslator('es')} locale="es" />);
    expect(screen.getByText('Synthetic headline')).toBeVisible();
    expect(screen.queryByText('Ver detalles de la alerta')).not.toBeInTheDocument();
});
