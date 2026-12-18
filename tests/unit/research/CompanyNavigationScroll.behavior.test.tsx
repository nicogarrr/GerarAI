import { render, waitFor } from '@testing-library/react';
import { expect, it, vi } from 'vitest';
import { CompanyNavigationScroll } from '@/components/research/CompanyNavigationScroll';

it('sin pestaña activa no desplaza otra; al activarla observa y al desmontar desconecta', async () => {
  const intoView = vi.fn();
  Element.prototype.scrollIntoView = intoView;
  const disconnect = vi.spyOn(MutationObserver.prototype, 'disconnect');
  const x = render(<nav><CompanyNavigationScroll /><a href="#one">One</a></nav>);
  const nav = x.container.querySelector('nav') as HTMLElement;
  const link = x.getByRole('link');
  Object.defineProperty(nav, 'clientWidth', { value: 100, configurable: true });
  nav.getBoundingClientRect = () => ({ left: 0, width: 100 }) as DOMRect;
  link.getBoundingClientRect = () => ({ left: 150, width: 80 }) as DOMRect;
  const scrollTo = vi.fn((opts: ScrollToOptions) => { nav.scrollLeft = opts.left ?? 0; });
  nav.scrollTo = scrollTo as typeof nav.scrollTo;
  expect(scrollTo).not.toHaveBeenCalled();
  link.setAttribute('aria-current', 'page');
  await waitFor(() => expect(scrollTo).toHaveBeenCalledTimes(1));
  expect(nav.scrollLeft).toBe(138); // 150+80+8-100: solo el carril, no la página
  expect(intoView).not.toHaveBeenCalled();
  x.unmount();
  expect(disconnect).toHaveBeenCalled();
});
it('un nodo SVG marcado activo no se trata como elemento HTML desplazable', () => {
  const intoView = vi.fn();
  Element.prototype.scrollIntoView = intoView;
  render(<nav><CompanyNavigationScroll /><svg aria-current="page" /></nav>);
  expect(intoView).not.toHaveBeenCalled();
});
it('montaje en fragmento sin padre elemento no registra observación ni lanza', () => {
  const observe = vi.spyOn(MutationObserver.prototype, 'observe');
  const root = document.createDocumentFragment();
  const x = render(<CompanyNavigationScroll />, { container: root });
  expect(observe).not.toHaveBeenCalled();
  x.unmount();
});
