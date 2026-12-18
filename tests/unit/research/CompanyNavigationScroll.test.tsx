import React from 'react';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeAll, describe, expect, it, vi } from 'vitest';
import { CompanyNavigationScroll } from '@/components/research/CompanyNavigationScroll';

// jsdom no tiene layout: geometría fijada a mano (carril de 200px,
// «Seguimiento» en x=260..360 del contenido). scrollIntoView espía para
// probar que la página NO salta: solo se mueve el scrollLeft del carril.
beforeAll(() => {
  Element.prototype.scrollIntoView = vi.fn();
});

function rect(left: number, width: number) {
  return () => ({ left, right: left + width, width, top: 0, bottom: 40, height: 40, x: left, y: 0, toJSON: () => ({}) }) as DOMRect;
}

function Nav({ active }: { active: 'resumen' | 'seguimiento' }) {
  return (
    <nav data-testid="company-navigation" className="scrollbar-hide overflow-x-auto">
      <CompanyNavigationScroll />
      <a aria-current={active === 'resumen' ? 'page' : undefined} href="#summary">Resumen</a>
      <a aria-current={active === 'seguimiento' ? 'page' : undefined} href="#follow-up">Seguimiento</a>
    </nav>
  );
}

function geometry() {
  const nav = screen.getByTestId('company-navigation');
  Object.defineProperty(nav, 'clientWidth', { value: 200, configurable: true });
  nav.getBoundingClientRect = rect(0, 200);
  screen.getByRole('link', { name: 'Resumen' }).getBoundingClientRect = rect(0, 80);
  screen.getByRole('link', { name: 'Seguimiento' }).getBoundingClientRect = rect(260, 100);
  const scrollTo = vi.fn((opts: ScrollToOptions) => { nav.scrollLeft = opts.left ?? 0; });
  nav.scrollTo = scrollTo as typeof nav.scrollTo;
  return { nav, scrollTo };
}

describe('CompanyNavigationScroll', () => {
  it('activa ya visible: no mueve carril ni página; al cambiar revela solo en el carril', async () => {
    const intoView = vi.mocked(Element.prototype.scrollIntoView);
    intoView.mockClear();
    const { rerender } = render(<Nav active="resumen" />);
    const { nav, scrollTo } = geometry();
    // La geometría se fija tras montar; el cambio de pestaña es lo que actúa.
    rerender(<Nav active="seguimiento" />);
    await waitFor(() => expect(scrollTo).toHaveBeenCalled());
    expect(scrollTo).toHaveBeenLastCalledWith({ left: 168, behavior: 'instant' });
    expect(nav.scrollLeft).toBe(168);
    expect(intoView).not.toHaveBeenCalled();
  });

  it('resize (rotación móvil/escritorio) re-revela la activa; mutación sin cambio no', async () => {
    const { rerender } = render(<Nav active="resumen" />);
    const { nav, scrollTo } = geometry();
    rerender(<Nav active="seguimiento" />);
    await waitFor(() => expect(nav.scrollLeft).toBe(168));
    scrollTo.mockClear();
    nav.scrollLeft = 0; // rotación: la activa queda fuera del carril
    fireEvent(window, new Event('resize'));
    expect(nav.scrollLeft).toBe(168);
    scrollTo.mockClear();
    nav.scrollLeft = 0; // el usuario explora el carril a mano
    screen.getByRole('link', { name: 'Seguimiento' }).setAttribute('aria-current', 'page');
    await new Promise((r) => setTimeout(r, 20));
    expect(scrollTo).not.toHaveBeenCalled();
    expect(nav.scrollLeft).toBe(0);
  });
});
