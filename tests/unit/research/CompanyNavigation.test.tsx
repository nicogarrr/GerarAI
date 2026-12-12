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

  it('las tres pestañas salen en una fila sin salto en móvil (360-430 px)', () => {
    render(<CompanyNavigation ticker="ASTS" activeView="changes" />);
    const nav = screen.getByTestId('company-navigation');
    expect(nav).toHaveClass('flex-nowrap');
    expect(nav).not.toHaveClass('flex-wrap');
    // Scroll de seguridad con indicador si un idioma no cupiera; nunca salto.
    expect(nav).toHaveClass('overflow-x-auto');
    for (const link of screen.getAllByRole('link')) {
      expect(link).toHaveClass('min-h-[44px]');
      expect(link).toHaveClass('whitespace-nowrap');
      expect(link).toHaveClass('shrink-0');
    }
    expect(screen.getAllByRole('link')).toHaveLength(3);
  });

  it('en escritorio la barra se pega bajo la cabecera y el ticker solo sale al pegarse', () => {
    render(<CompanyNavigation ticker="ASTS" activeView="overview" />);
    const nav = screen.getByTestId('company-navigation');
    expect(nav).toHaveClass('md:sticky');
    expect(nav.className).toContain('md:top-[var(--shell-top)]');
    // Sin scroll (jsdom no pega nada) el chip existe pero oculto: el h1 ya
    // nombra la empresa arriba y duplicarlo en reposo sería ruido.
    const chip = screen.getByTestId('company-navigation-ticker');
    expect(chip).toHaveTextContent('ASTS');
    expect(chip).toHaveClass('hidden');
    expect(chip.className).not.toContain('md:inline-flex');
  });

  it('codifica el ticker en todos los destinos', () => {
    render(<CompanyNavigation ticker="BRK B" activeView="overview" />);
    expect(screen.getByRole('link', { name: 'Valoración y finanzas' })).toHaveAttribute('href', '/research/BRK%20B?view=valoracion');
    expect(screen.getByRole('link', { name: 'Resumen' })).toHaveAttribute('href', '/research/BRK%20B');
  });
});

describe('CompanyNavigation en móvil estrecho', () => {
    it('las pestañas usan px-2 en móvil (una fila a 360 px) y px-3.5 desde sm', () => {
        render(<CompanyNavigation ticker="AAPL" activeView="overview" />);
        const links = screen.getByTestId('company-navigation').querySelectorAll('a');
        expect(links).toHaveLength(3);
        for (const link of links) {
            expect(link.className).toMatch(/(^| )px-2( |$)/);
            expect(link.className).toContain('sm:px-3.5');
            expect(link.className).not.toMatch(/(^| )px-3\.5( |$)/);
        }
    });
});
