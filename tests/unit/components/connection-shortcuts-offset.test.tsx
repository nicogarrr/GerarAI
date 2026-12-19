import { render, screen } from '@testing-library/react';
import { expect, it, vi } from 'vitest';
import ConnectionShortcuts from '@/components/settings/ConnectionShortcuts';

it('reserva el alto real de los atajos, incluso si cambia después de montar', () => {
  let height = 118.2;
  const observed = new Map<Element, () => void>();
  const rect = vi.spyOn(HTMLElement.prototype, 'getBoundingClientRect').mockImplementation(() => new DOMRect(0, 56, 296, height));
  class MockResizeObserver {
    constructor(private readonly callback: () => void) {}
    observe(element: Element) { observed.set(element, this.callback); }
    disconnect() { for (const [element, callback] of observed) if (callback === this.callback) observed.delete(element); }
  }
  vi.stubGlobal('ResizeObserver', MockResizeObserver);
  try {
    const { unmount } = render(<main><ConnectionShortcuts /></main>);
    const scope = screen.getByRole('main');
    const nav = screen.getByRole('navigation', { name: 'Conexiones' });
    const margin = () => scope.style.getPropertyValue('--connections-shortcuts-h');
    expect(margin()).toBe('119px');
    height = 64;
    observed.get(nav)?.();
    expect(margin()).toBe('64px');
    unmount();
    expect(margin()).toBe('');
    expect(observed.has(nav)).toBe(false);
  } finally {
    rect.mockRestore();
    vi.unstubAllGlobals();
  }
});
