import { act, fireEvent, render, screen, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { RouterContext } from 'next/dist/shared/lib/router-context.shared-runtime';
import { CompanyNavigation } from '@/components/research/CompanyNavigation';

const href = '/research/ASTS?view=fuentes';
function mount() {
  const router = { back: vi.fn(), forward: vi.fn(), prefetch: vi.fn(), refresh: vi.fn(), push: vi.fn(), replace: vi.fn(), hmrRefresh: vi.fn(), experimental_gesturePush: vi.fn() } as unknown as NonNullable<React.ContextType<typeof RouterContext>>;
  const view = render(<RouterContext.Provider value={router}><CompanyNavigation ticker="ASTS" activeView="overview" /></RouterContext.Provider>);
  const link = screen.getByRole('link', { name: 'Datos y fuentes' });
  // Real Next Link receives the click first. Prevent jsdom from attempting a
  // browser tab after Next declines modified clicks.
  const prevent = (e: Event) => e.preventDefault();
  view.container.parentElement?.addEventListener('click', prevent);
  return { link, view, router };
}
const advance = (ms: number) => act(() => vi.advanceTimersByTime(ms));

beforeEach(() => {
  vi.useFakeTimers();
  window.history.replaceState(null, '', '/research/ASTS');
});
afterEach(() => vi.useRealTimers());

describe('research tab watchdog with Next Link', () => {
  it.each([{ ctrlKey: true }, { metaKey: true }])('ignores modified clicks %o', (keys) => {
    const { link, router } = mount();
    fireEvent.click(link, keys);
    expect(router.push).not.toHaveBeenCalled();
    advance(10_100);
    expect(screen.queryByRole('status')).toBeNull();
  });

  it('re-arms after a second same-tab attempt to the same stalled target', () => {
    const { link, router } = mount();
    fireEvent.click(link);
    expect(router.push).toHaveBeenCalledOnce();
    advance(10_000);
    expect(screen.getByRole('status')).toHaveTextContent(/La navegación aún no ha terminado/);
    expect(screen.getByRole('status')).not.toHaveTextContent(/servidor|consulta/);
    expect(within(screen.getByRole('status')).getByRole('link')).toHaveAttribute('href', href);
    fireEvent.click(link);
    expect(screen.queryByRole('status')).toBeNull();
    advance(9_999);
    expect(screen.queryByRole('status')).toBeNull();
    advance(1);
    expect(within(screen.getByRole('status')).getByRole('link')).toHaveAttribute('href', href);
  });

  it('clicking the active tab cancels a pending attempt instead of reporting it stalled', () => {
    const { link, router } = mount();
    fireEvent.click(link);
    expect(router.push).toHaveBeenCalledOnce();
    fireEvent.click(screen.getByRole('link', { name: 'Resumen' }));
    advance(10_100);
    expect(screen.queryByRole('status')).toBeNull();
  });

  it('does not show failure once the target URL commits', () => {
    const { link } = mount();
    fireEvent.click(link);
    window.history.replaceState(null, '', href);
    advance(10_100);
    expect(screen.queryByRole('status')).toBeNull();
  });
});
