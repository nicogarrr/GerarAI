import { act, render, screen } from '@testing-library/react';
import { expect, it, vi } from 'vitest';

import RecomendacionesLoading from '@/app/(root)/recomendaciones/loading';
import { RECOMMENDATIONS_PAGE_TIMEOUT_MS } from '@/lib/research/recommendations';

vi.mock('next/navigation', () => ({ useRouter: () => ({ refresh: vi.fn() }) }));
vi.mock('@/lib/i18n/server', () => ({ getT: async () => (key: string) => key }));

it('keeps a single focusable skip-link target while loading and after timeout', async () => {
  vi.useFakeTimers();
  try {
    const { container } = render(await RecomendacionesLoading());
    const loading = screen.getByRole('main');
    expect(loading).toHaveAttribute('id', 'content');
    expect(loading).toHaveAttribute('tabindex', '-1');
    expect(loading).toHaveAttribute('aria-busy', 'true');
    expect(screen.getByRole('status')).toHaveTextContent('common.states.loading');
    expect(screen.queryByRole('heading')).not.toBeInTheDocument();
    loading.focus();
    expect(loading).toHaveFocus();

    act(() => vi.advanceTimersByTime(RECOMMENDATIONS_PAGE_TIMEOUT_MS));
    const timeout = screen.getByRole('main');
    expect(timeout).toHaveAttribute('id', 'content');
    expect(timeout).toHaveAttribute('tabindex', '-1');
    expect(timeout).not.toHaveAttribute('aria-busy');
    expect(timeout).toContainElement(screen.getByRole('alert'));
    expect(screen.getByRole('button', { name: 'common.actions.retry' })).toBeVisible();
    expect(container.querySelectorAll('#content')).toHaveLength(1);
  } finally {
    vi.useRealTimers();
  }
});
