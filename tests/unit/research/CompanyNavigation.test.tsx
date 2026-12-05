import React from 'react';
import { render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { CompanyNavigation } from '@/components/research/CompanyNavigation';
vi.mock('next/link', () => ({ default: ({ children, scroll, ...props }: React.ComponentProps<'a'> & { scroll?: boolean }) => <a data-scroll={scroll === undefined ? 'default' : String(scroll)} {...props}>{children}</a>, useLinkStatus: () => ({ pending: false }) }));
describe('CompanyNavigation', () => {
  it('una sola fila con las seis pestañas, cada una a un toque', () => {
    render(<CompanyNavigation ticker="ASTS" activeView="overview" />);
    const nav = screen.getByTestId('company-navigation');
    const links = nav.querySelectorAll('a');
    expect(links).toHaveLength(6);
    expect([...links].map((link) => link.textContent)).toEqual(['Resumen', 'Tesis', 'Finanzas', 'Valoración', 'Seguimiento', 'Fuentes']);
    // Destinos canónicos: el Resumen es la ficha desnuda; el resto ?view=.
    expect(screen.getByRole('link', { name: 'Resumen' })).toHaveAttribute('href', '/research/ASTS');
    expect(screen.getByRole('link', { name: 'Tesis' })).toHaveAttribute('href', '/research/ASTS?view=tesis');
    expect(screen.getByRole('link', { name: 'Finanzas' })).toHaveAttribute('href', '/research/ASTS?view=finanzas');
    expect(screen.getByRole('link', { name: 'Valoración' })).toHaveAttribute('href', '/research/ASTS?view=valoracion');
    expect(screen.getByRole('link', { name: 'Seguimiento' })).toHaveAttribute('href', '/research/ASTS?view=seguimiento');
    expect(screen.getByRole('link', { name: 'Fuentes' })).toHaveAttribute('href', '/research/ASTS?view=fuentes');
  });

  it('marca la pestaña activa, incluida cuando la vista es un módulo suyo', () => {
    const first = render(<CompanyNavigation ticker="ASTS" activeView="overview" />);
    expect(screen.getByRole('link', { name: 'Resumen' })).toHaveAttribute('aria-current', 'page');
    first.unmount();
    render(<CompanyNavigation ticker="ASTS" activeView="changes" />);
    expect(screen.getByRole('link', { name: 'Seguimiento' })).toHaveAttribute('aria-current', 'page');
  });

  it('todas las pestañas conservan el scroll (misma ruta, otro ?view=)', () => {
    render(<CompanyNavigation ticker="ASTS" activeView="overview" />);
    for (const name of ['Resumen', 'Tesis', 'Finanzas', 'Valoración', 'Seguimiento', 'Fuentes']) {
      expect(screen.getByRole('link', { name })).toHaveAttribute('data-scroll', 'false');
    }
  });

  it('muestra la pista de scroll del carril y monta el scroll de la pestaña activa', () => {
    const { container } = render(<CompanyNavigation ticker="ASTS" activeView="changes" />);
    const nav = screen.getByTestId('company-navigation');
    // Barra visible y deslizable: la utilidad scroll-affordance-x (globals.css)
    // conserva pista visible en WebKit/Firefox y overflow-x-auto se mantiene.
    expect(nav.className).toContain('scroll-affordance-x');
    expect(nav.className).toContain('overflow-x-auto');
    // Margen de scroll para que la activa no quede pegada al borde del carril.
    const active = screen.getByRole('link', { name: 'Seguimiento' });
    expect(active.className).toContain('scroll-mx-2');
    expect(container.querySelector('[aria-hidden="true"]')).not.toBeNull();
  });

  it('codifica el ticker en todos los destinos', () => {
    render(<CompanyNavigation ticker="BRK B" activeView="overview" />);
    expect(screen.getByRole('link', { name: 'Finanzas' })).toHaveAttribute('href', '/research/BRK%20B?view=finanzas');
    expect(screen.getByRole('link', { name: 'Resumen' })).toHaveAttribute('href', '/research/BRK%20B');
  });
});

describe('CompanyNavigation en móvil estrecho', () => {
    it('las pestañas usan px-3 en móvil y px-3.5 desde sm, para que la quinta asome cortada a 390 px', () => {
        render(<CompanyNavigation ticker="AAPL" activeView="overview" />);
        const links = screen.getByTestId('company-navigation').querySelectorAll('a');
        expect(links).toHaveLength(6);
        for (const link of links) {
            expect(link.className).toMatch(/(^| )px-3( |$)/);
            expect(link.className).toContain('sm:px-3.5');
            expect(link.className).not.toMatch(/(^| )px-3\.5( |$)/);
        }
    });
});
