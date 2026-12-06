// @vitest-environment jsdom
import { fireEvent, render, screen } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const report = vi.hoisted(() => vi.fn());
vi.mock('@/lib/report-client-error', () => ({ reportClientError: report }));

vi.mock('@/app/globals.css', () => ({}));

import GlobalError from '@/app/global-error';

beforeEach(() => report.mockReset());

describe('global-error informa el fallo', () => {
  it('lo manda como global una vez', () => {
    const error = new Error('fatal');
    render(<GlobalError error={error} reset={() => {}} />, { container: document.documentElement });
    expect(report).toHaveBeenCalledTimes(1);
    expect(report).toHaveBeenCalledWith(error, 'global');
  });

  it('con digest enseña la referencia; el botón llama a reset', () => {
    const reset = vi.fn();
    render(<GlobalError error={Object.assign(new Error('x'), { digest: 'abc999' })} reset={reset} />, { container: document.documentElement });
    expect(screen.getByText(/abc999/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button'));
    expect(reset).toHaveBeenCalledTimes(1);
  });

  it('con la cookie de idioma en inglés usa el texto en inglés', () => {
    document.cookie = 'gerarai_locale=en';
    try {
      render(<GlobalError error={new Error('x')} reset={() => {}} />, { container: document.documentElement });
      expect(document.documentElement.lang).toBe('en');
    } finally {
      document.cookie = 'gerarai_locale=; expires=Thu, 01 Jan 1970 00:00:00 GMT';
    }
  });
});
