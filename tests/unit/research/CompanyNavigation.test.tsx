import React from 'react';
import { render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { CompanyNavigation } from '@/components/research/CompanyNavigation';
vi.mock('next/link', () => ({ default: ({ children, scroll, ...props }: React.ComponentProps<'a'> & { scroll?: boolean }) => <a data-scroll={scroll === undefined ? 'default' : String(scroll)} {...props}>{children}</a>, useLinkStatus: () => ({ pending: false }) }));
describe('CompanyNavigation', () => {
  it('una sola barra con las tres pestañas, cada una a un toque', () => {
    render(<CompanyNavigation ticker="ASTS" activeView="overview" />);
    const nav = screen.getByTestId('company-navigation');
    const links = nav.querySelectorAll('a');
    expect(links).toHaveLength(3);
    expect([...links].map((link) => link.textContent)).toEqual(['Resumen', 'Valoración y finanzas', 'Datos y fuentes']);
    // Destinos canónicos: el Resumen es la ficha desnuda; el resto ?view=.
    expect(screen.getByRole('link', { name: 'Resumen' })).toHaveAttribute('href', '/research/ASTS');
    expect(screen.getByRole('link', { name: 'Valoración y finanzas' })).toHaveAttribute('href', '/research/ASTS?view=valoracion');
    expect(screen.getByRole('link', { name: 'Datos y fuentes' })).toHaveAttribute('href', '/research/ASTS?view=fuentes');
  });

  it('marca la pestaña activa, incluida cuando la vista es un módulo suyo', () => {
    const first = render(<CompanyNavigation ticker="ASTS" activeView="overview" />);
    expect(screen.getByRole('link', { name: 'Resumen' })).toHaveAttribute('aria-current', 'page');
    first.unmount();
    render(<CompanyNavigation ticker="ASTS" activeView="changes" />);
    expect(screen.getByRole('link', { name: 'Datos y fuentes' })).toHaveAttribute('aria-current', 'page');
  });

  it('todas las pestañas conservan el scroll (misma ruta, otro ?view=)', () => {
    render(<CompanyNavigation ticker="ASTS" activeView="overview" />);
    for (const name of ['Resumen', 'Valoración y finanzas', 'Datos y fuentes']) {
      expect(screen.getByRole('link', { name })).toHaveAttribute('data-scroll', 'false');
    }
  });

  it('reparte el ancho sin carril lateral y permite envolver las etiquetas en móvil', () => {
    render(<CompanyNavigation ticker="ASTS" activeView="changes" />);
    const nav = screen.getByTestId('company-navigation');
    expect(nav).toHaveClass('flex-wrap');
    expect(nav).not.toHaveClass('overflow-x-auto');
    for (const link of screen.getAllByRole('link')) {
      expect(link).toHaveClass('min-h-12', 'min-w-0', 'flex-1', 'whitespace-normal', 'sm:whitespace-nowrap');
    }
    expect(screen.getAllByRole('link')).toHaveLength(3);
  });

  it('la barra se pega también en móvil y el ticker aparece en su propia fila', () => {
    render(<CompanyNavigation ticker="ASTS" activeView="overview" />);
    const nav = screen.getByTestId('company-navigation');
    expect(nav).toHaveClass('sticky', 'top-[var(--shell-top)]');
    const chip = screen.getByTestId('company-navigation-ticker');
    expect(chip).toHaveTextContent('ASTS');
    expect(chip).toHaveClass('hidden', 'basis-full', 'sm:basis-auto');
  });

  it('codifica el ticker en todos los destinos', () => {
    render(<CompanyNavigation ticker="BRK B" activeView="overview" />);
    expect(screen.getByRole('link', { name: 'Valoración y finanzas' })).toHaveAttribute('href', '/research/BRK%20B?view=valoracion');
    expect(screen.getByRole('link', { name: 'Resumen' })).toHaveAttribute('href', '/research/BRK%20B');
  });
});

describe('CompanyNavigation en móvil estrecho', () => {
    it('reduce el relleno de las pestañas en móvil y conserva el de escritorio', () => {
        render(<CompanyNavigation ticker="AAPL" activeView="overview" />);
        const links = screen.getByTestId('company-navigation').querySelectorAll('a');
        expect(links).toHaveLength(3);
        for (const link of links) {
            expect(link).toHaveClass('px-1');
            expect(link.className).toContain('sm:px-3.5');
            expect(link.className).not.toMatch(/(^| )px-3\.5( |$)/);
        }
    });
});
