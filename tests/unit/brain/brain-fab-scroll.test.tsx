import { act, fireEvent, render, screen, within } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

// A11 (vivo): el flotante «Pregunta al Cerebro» es fijo abajo a la derecha
// y tapaba contenido al desplazarlo bajo él («Niveles de retroceso (1M)»
// en /research/NVDA, el botón «Extraer» en /knowledge). Al bajar se pliega
// solo y vuelve al subir o al llegar arriba.
vi.mock('next/navigation', () => ({ usePathname: () => '/research/NVDA', useSearchParams: () => new URLSearchParams() }));

import { GlobalBrain } from '@/components/brain/GlobalBrain';

function setScrollY(y: number) {
  Object.defineProperty(window, 'scrollY', { value: y, configurable: true });
}

function scrollTo(y: number) {
  setScrollY(y);
  fireEvent.scroll(window);
}

beforeEach(() => {
  window.sessionStorage.clear();
  delete document.body.dataset.guidedTour;
  setScrollY(0);
});

describe('GlobalBrain: el flotante se aparta al bajar', () => {
  it('visible al cargar, sin desplazar', () => {
    render(<GlobalBrain userId="u1" />);
    const fab = screen.getByTestId('brain-fab');
    expect(fab.className).not.toContain('translate-y-24');
    expect(fab.className).toContain('opacity-100');
  });

  it('queda bajo cabecera y diálogos (z-40) y solo el botón captura clics', () => {
    render(<GlobalBrain userId="u1" />);
    const fab = screen.getByTestId('brain-fab');
    expect(fab.className).toContain('z-40');
    expect(fab.className).not.toContain('z-50');
    expect(fab.className).toContain('pointer-events-none');
    expect(screen.getByRole('button', { name: 'Abrir el cerebro' }).className).toContain('pointer-events-auto');
  });

  it('se pliega al bajar más de 120 px y el botón deja de ser tabulable', () => {
    render(<GlobalBrain userId="u1" />);
    scrollTo(400);
    const fab = screen.getByTestId('brain-fab');
    expect(fab.className).toContain('translate-y-24');
    expect(fab.className).toContain('opacity-0');
    expect(screen.queryByRole('button', { name: 'Abrir el cerebro' })).not.toBeInTheDocument();
    expect(within(fab).getByRole('button', { hidden: true })).toHaveAttribute('tabindex', '-1');
  });

  it('keeps the keyboard-focused launcher visible while scrolling', () => {
    render(<GlobalBrain userId="u1" />);
    const launcher = screen.getByRole('button', { name: 'Abrir el cerebro' });
    launcher.focus();
    scrollTo(450);
    expect(launcher).toHaveFocus();
    expect(screen.getByRole('button', { name: 'Abrir el cerebro' })).toBe(launcher);
    launcher.blur();
    scrollTo(520);
    expect(screen.queryByRole('button', { name: 'Abrir el cerebro' })).not.toBeInTheDocument();
  });

  it('vuelve al subir y al llegar arriba del todo', () => {
    render(<GlobalBrain userId="u1" />);
    scrollTo(400);
    expect(screen.getByTestId('brain-fab').className).toContain('translate-y-24');
    scrollTo(200);
    expect(screen.getByTestId('brain-fab').className).toContain('opacity-100');
    scrollTo(500);
    expect(screen.getByTestId('brain-fab').className).toContain('translate-y-24');
    scrollTo(0);
    expect(screen.getByTestId('brain-fab').className).toContain('opacity-100');
  });

  it('accumulates small downward and upward steps without counting changes of direction', () => {
    render(<GlobalBrain userId="u1" />);
    const fab = screen.getByTestId('brain-fab');
    for (const y of [120, 124, 122, 126]) scrollTo(y);
    expect(fab).not.toHaveAttribute('aria-hidden');
    scrollTo(130);
    expect(fab).toHaveAttribute('aria-hidden', 'true');
    scrollTo(126);
    expect(fab).toHaveAttribute('aria-hidden', 'true');
    scrollTo(122);
    expect(fab).not.toHaveAttribute('aria-hidden');
  });

  it('con el tour guiado en marcha se aparta de su tarjeta y vuelve al terminar', async () => {
    render(<GlobalBrain userId="u1" />);
    const fab = screen.getByTestId('brain-fab');
    await act(async () => { document.body.dataset.guidedTour = 'active'; });
    expect(fab.className).toContain('translate-y-24');
    expect(fab).toHaveAttribute('aria-hidden', 'true');
    expect(within(fab).getByRole('button', { hidden: true })).toHaveAttribute('tabindex', '-1');
    await act(async () => { delete document.body.dataset.guidedTour; });
    expect(fab.className).toContain('opacity-100');
    expect(fab).not.toHaveAttribute('aria-hidden');
  });

  it('el vaivén cerca de arriba no lo esconde', () => {
    render(<GlobalBrain userId="u1" />);
    scrollTo(50);
    expect(screen.getByTestId('brain-fab').className).toContain('opacity-100');
    scrollTo(110);
    expect(screen.getByTestId('brain-fab').className).toContain('opacity-100');
  });
});
