import { fireEvent, render, screen } from '@testing-library/react';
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
  setScrollY(0);
});

describe('GlobalBrain: el flotante se aparta al bajar', () => {
  it('visible al cargar, sin desplazar', () => {
    render(<GlobalBrain userId="u1" />);
    const fab = screen.getByTestId('brain-fab');
    expect(fab.className).not.toContain('translate-y-24');
    expect(fab.className).toContain('opacity-100');
  });

  it('se pliega al bajar más de 120 px y el botón deja de ser tabulable', () => {
    render(<GlobalBrain userId="u1" />);
    scrollTo(400);
    const fab = screen.getByTestId('brain-fab');
    expect(fab.className).toContain('translate-y-24');
    expect(fab.className).toContain('opacity-0');
    expect(screen.getByRole('button', { name: 'Abrir el cerebro' })).toHaveAttribute('tabindex', '-1');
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

  it('el vaivén cerca de arriba no lo esconde', () => {
    render(<GlobalBrain userId="u1" />);
    scrollTo(50);
    expect(screen.getByTestId('brain-fab').className).toContain('opacity-100');
    scrollTo(110);
    expect(screen.getByTestId('brain-fab').className).toContain('opacity-100');
  });
});
