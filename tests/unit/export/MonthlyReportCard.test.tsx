import { fireEvent, render, screen, waitFor } from '@testing-library/react';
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
});
