import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { MonthlyReportCard } from '@/components/export/MonthlyReportCard';
import { getMonthlyReport } from '@/lib/actions/shared-lists.actions';
import { LocaleProvider } from '@/lib/i18n/client';

vi.mock('@/lib/actions/shared-lists.actions', () => ({ getMonthlyReport: vi.fn() }));

afterEach(() => {
  vi.resetAllMocks();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

describe('descarga del informe mensual', () => {
  it.each([
    ['es', 'Mes', 'Descargar informe', 'El informe mensual no está disponible ahora.'],
    ['en', 'Month', 'Download report', 'The monthly report is unavailable right now.'],
  ] as const)('recupera la descarga tras un rechazo de la acción (%s)', async (locale, monthLabel, downloadLabel, unavailable) => {
    const action = vi.mocked(getMonthlyReport);
    action.mockRejectedValueOnce(new Error('internal transport detail'))
      .mockResolvedValueOnce({ ok: true, data: { month: '2026-11', markdown: '# Fixture' } });
    const url = 'blob:monthly-report';
    const createObjectURL = vi.fn(() => url);
    const revokeObjectURL = vi.fn();
    vi.stubGlobal('URL', class extends URL {
      static createObjectURL = createObjectURL;
      static revokeObjectURL = revokeObjectURL;
    });
    const downloaded = vi.fn();
    vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(function (this: HTMLAnchorElement) {
      downloaded(this.download, this.href);
    });
    render(<LocaleProvider locale={locale}><MonthlyReportCard /></LocaleProvider>);
    fireEvent.change(screen.getByLabelText(monthLabel), { target: { value: '2026-11' } });
    const button = screen.getByRole('button', { name: downloadLabel });
    fireEvent.click(button);
    expect(button).toBeDisabled();
    await waitFor(() => expect(screen.getByRole('status')).toHaveTextContent(unavailable));
    expect(screen.queryByText(/internal transport detail/)).not.toBeInTheDocument();
    expect(button).toBeEnabled();
    expect(downloaded).not.toHaveBeenCalled();
    expect(createObjectURL).not.toHaveBeenCalled();
    fireEvent.click(button);
    await waitFor(() => expect(downloaded).toHaveBeenCalledExactlyOnceWith('gerarai-informe-2026-11.md', url));
    expect(revokeObjectURL).toHaveBeenCalledExactlyOnceWith(url);
    expect(action.mock.calls).toEqual([['2026-11'], ['2026-11']]);
    expect(button).toBeEnabled();
    expect(screen.getByRole('status')).toBeEmptyDOMElement();
  });

  it.each([
    ['es', 'Mes', 'Descargar informe', 'El informe mensual no está disponible ahora.', 'rejected'],
    ['en', 'Month', 'Download report', 'The monthly report is unavailable right now.', 'returned'],
  ] as const)('no muestra el aviso de otro mes cuando falla la descarga anterior (%s)', async (locale, monthLabel, downloadLabel, unavailable, kind) => {
    let fail!: () => void;
    const action = vi.mocked(getMonthlyReport);
    action.mockImplementationOnce(() => new Promise((resolve, reject) => {
      fail = kind === 'rejected' ? () => reject(new Error('transport down')) : () => resolve({ ok: false });
    }));
    render(<LocaleProvider locale={locale}><MonthlyReportCard /></LocaleProvider>);
    const month = screen.getByLabelText(monthLabel);
    fireEvent.change(month, { target: { value: '2026-11' } });
    const button = screen.getByRole('button', { name: downloadLabel });
    fireEvent.click(button);
    expect(button).toBeDisabled();
    fireEvent.change(month, { target: { value: '2026-12' } });
    await act(async () => fail());
    expect(month).toHaveValue('2026-12');
    expect(button).toBeEnabled();
    expect(screen.getByRole('status')).toBeEmptyDOMElement();
    fireEvent.change(month, { target: { value: '2026-11' } });
    expect(screen.getByRole('status')).toHaveTextContent(unavailable);
    expect(action).toHaveBeenCalledExactlyOnceWith('2026-11');
  });

  it('cada mes conserva su fallo hasta que su propia descarga tiene éxito', async () => {
    const action = vi.mocked(getMonthlyReport);
    action.mockResolvedValueOnce({ ok: false })
      .mockResolvedValueOnce({ ok: true, data: { month: '2026-12', markdown: '# Diciembre' } })
      .mockRejectedValueOnce(new Error('fallo de enero'));
    let resolveNovember!: () => void;
    action.mockImplementationOnce(() => new Promise((resolve) => {
      resolveNovember = () => resolve({ ok: true, data: { month: '2026-11', markdown: '# Noviembre' } });
    }));
    vi.stubGlobal('URL', class extends URL {
      static createObjectURL = vi.fn(() => 'blob:monthly');
      static revokeObjectURL = vi.fn();
    });
    const downloaded = vi.fn();
    vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(function (this: HTMLAnchorElement) {
      downloaded(this.download);
    });
    render(<LocaleProvider locale="es"><MonthlyReportCard /></LocaleProvider>);
    const month = screen.getByLabelText('Mes');
    const button = screen.getByRole('button', { name: 'Descargar informe' });
    const status = screen.getByRole('status');
    const change = (value: string) => fireEvent.change(month, { target: { value } });
    const download = async () => act(async () => { fireEvent.click(button); });
    const unavailable = 'El informe mensual no está disponible ahora.';

    change('2026-11');
    await download();
    expect(status).toHaveTextContent(unavailable);
    expect(button).toBeEnabled();

    change('2026-12');
    await download();
    expect(status).toBeEmptyDOMElement();
    expect(downloaded).toHaveBeenCalledExactlyOnceWith('gerarai-informe-2026-12.md');
    change('2026-11');
    expect(status).toHaveTextContent(unavailable);

    change('2027-01');
    await download();
    expect(status).toHaveTextContent(unavailable);
    change('2026-11');
    expect(status).toHaveTextContent(unavailable);
    fireEvent.click(button);
    expect(button).toBeDisabled();
    expect(status).toHaveTextContent(unavailable);
    await act(async () => resolveNovember());
    expect(status).toBeEmptyDOMElement();
    expect(button).toBeEnabled();
    expect(downloaded.mock.calls).toEqual([['gerarai-informe-2026-12.md'], ['gerarai-informe-2026-11.md']]);

    change('2027-01');
    expect(status).toHaveTextContent(unavailable);
    expect(button).toBeEnabled();
    expect(action.mock.calls).toEqual([['2026-11'], ['2026-12'], ['2027-01'], ['2026-11']]);
  });
});
