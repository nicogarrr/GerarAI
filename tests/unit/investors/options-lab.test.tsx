import React from 'react';
import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

vi.mock('next/navigation', () => ({ usePathname: () => '/inversores/conceptos/opciones' }));
vi.mock('next/link', () => ({
  default: ({ children, ...props }: React.AnchorHTMLAttributes<HTMLAnchorElement>) => <a {...props}>{children}</a>,
}));

import { OptionsLab } from '@/app/(root)/inversores/conceptos/OptionsLab';
import { LocaleProvider } from '@/lib/i18n/client';

const renderLab = (locale: 'es' | 'en' = 'es') =>
  render(
    <LocaleProvider locale={locale}>
      <OptionsLab />
    </LocaleProvider>,
  );

describe('Laboratorio de opciones (aprender haciendo)', () => {
  it('aviso de riesgo y ejemplo hipotético siempre visibles, pérdida máxima en pantalla', () => {
    renderLab();
    expect(screen.getByText(/no una recomendación ni una promesa de rentabilidad/)).toBeTruthy();
    expect(screen.getByText(/ejemplo hipotético para aprender/)).toBeTruthy();
    expect(screen.getByText('Pérdida máxima')).toBeTruthy();
    // Call comprada por defecto: strike 100, prima 5 → pierde 5/acción, 500/contrato.
    expect(screen.getAllByText(/500.*por contrato/).length).toBeGreaterThan(0);
    expect(screen.getByText('Punto de equilibrio al vencimiento')).toBeTruthy();
  });

  it('mover el precio al vencimiento actualiza el resultado', () => {
    renderLab();
    const spot = screen.getByLabelText(/Precio de la acción al vencimiento/);
    fireEvent.change(spot, { target: { value: '80' } });
    // Call strike 100 prima 5 venciendo a 80: −5 por acción.
    expect(screen.getByText(/Resultado si vence a/)).toBeTruthy();
    expect(screen.getAllByText(/−5|−5,00|-5/).length).toBeGreaterThan(0);
    fireEvent.change(spot, { target: { value: '120' } });
    expect(screen.getAllByText(/\+15/).length).toBeGreaterThan(0);
  });

  it('vender una call desnuda muestra pérdida ilimitada y la alerta', () => {
    renderLab();
    fireEvent.click(screen.getByRole('button', { name: 'Call vendida' }));
    expect(screen.getByRole('alert')).toBeTruthy();
    expect(screen.getByText('Ilimitada')).toBeTruthy();
  });

  it('griegas en llano e IV crush con cifras del modelo', () => {
    renderLab();
    expect(screen.getByText(/Theta · el alquiler del tiempo/)).toBeTruthy();
    expect(screen.getByText(/IV crush: acertar la dirección y aun así perder/)).toBeTruthy();
    // IV 60 % → 30 %: 6,85 → 3,43 por acción (ejemplo calculado).
    expect(screen.getByText(/6,85/)).toBeTruthy();
    expect(screen.getByText(/3,43/)).toBeTruthy();
  });

  it('simulador paper: comprar, vencer sin valor y reiniciar', () => {
    renderLab();
    fireEvent.click(screen.getByRole('button', { name: 'Comprar 1 contrato (paper)' }));
    expect(screen.getByText(/Posición: Call comprada/)).toBeTruthy();
    // Efectivo ficticio: 10.000 − 500 de prima.
    expect(screen.getByText(/9\.500/)).toBeTruthy();
    fireEvent.change(screen.getByLabelText(/Precio de la acción al vencimiento/), { target: { value: '80' } });
    fireEvent.change(screen.getByLabelText(/Días hasta el vencimiento/), { target: { value: '0' } });
    expect(screen.getByText(/la prima entera se ha perdido/)).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Reiniciar simulador' }));
    expect(screen.getByRole('button', { name: 'Comprar 1 contrato (paper)' })).toBeTruthy();
  });

  it('en inglés sale en inglés (paridad es/en)', () => {
    renderLab('en');
    expect(screen.getByText(/not a recommendation or a promise of returns/)).toBeTruthy();
    expect(screen.getByText('Maximum loss')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Short call' }));
    expect(screen.getByText('Unlimited')).toBeTruthy();
    expect(screen.getByText(/Theta · rent for time/)).toBeTruthy();
  });
});

it('mantiene el lado vendido y el signo del resultado al mover los controles', () => {
  renderLab();
  fireEvent.click(screen.getByRole('button', { name: 'Call vendida' }));
  fireEvent.click(screen.getByRole('button', { name: 'Vender 1 contrato (paper)' }));
  expect(screen.getByText(/Posición: Call vendida.*prima cobrada/)).toBeTruthy();
  expect(screen.getByText(/10\.500/)).toBeTruthy();
  fireEvent.click(screen.getByRole('button', { name: 'Put comprada' }));
  expect(screen.getByText(/Posición: Call vendida/)).toBeTruthy();
  fireEvent.change(screen.getByLabelText(/Días hasta el vencimiento/), { target: { value: '0' } });
  const pnl = screen.getByText('Resultado paper').parentElement;
  expect(pnl).toHaveTextContent(/[-−]500/);
  fireEvent.change(screen.getByLabelText(/Precio de la acción al vencimiento/), { target: { value: '80' } });
  expect(pnl).toHaveTextContent(/\+500/);
  expect(screen.getByText(/conservas la prima cobrada/)).toBeTruthy();
});
