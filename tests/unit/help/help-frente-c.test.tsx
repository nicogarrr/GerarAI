import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';

import HelpTabs from '@/components/help/HelpTabs';
import { LocaleProvider } from '@/lib/i18n/client';

describe('Frente C: ayuda, contacto y FAQs', () => {
  it('FAQs de cobertura, mercados y planes, y recorridos sin cuenta declarados', () => {
    render(<LocaleProvider locale="es"><HelpTabs /></LocaleProvider>);
    expect(screen.getByText('¿Qué cobertura de compañías hay?')).toBeInTheDocument();
    expect(screen.getByText('¿Qué mercados y horarios cubre?')).toBeInTheDocument();
    expect(screen.getByText('¿Cuánto cuesta? ¿Qué planes hay?')).toBeInTheDocument();
    expect(screen.getByText(/se leen sin cuenta/)).toBeInTheDocument();
  });

  it('documentación con índice, anclas, captura y coherencia backtest/VaR', () => {
    const { container } = render(<LocaleProvider locale="es"><HelpTabs /></LocaleProvider>);
    fireEvent.mouseDown(screen.getByRole('tab', { name: 'Documentación' }), { button: 0, ctrlKey: false });
    expect(screen.getByRole('link', { name: 'Primeros pasos' })).toHaveAttribute('href', '#docs-primeros-pasos');
    expect(container.querySelector('#docs-modulos')).not.toBeNull();
    expect(container.querySelector('#docs-glosario')).not.toBeNull();
    expect(screen.getByAltText(/Captura de la ficha/)).toBeInTheDocument();
    expect(screen.getByText(/Aún no hay backtest por estrategia publicado/)).toBeInTheDocument();
    expect(screen.queryByText(/backtest por estrategia comparado/)).not.toBeInTheDocument();
  });

  it('contacto sin sesión, con tiempo de respuesta honesto y sin degradado de marca', () => {
    const { container } = render(<LocaleProvider locale="es"><HelpTabs /></LocaleProvider>);
    fireEvent.mouseDown(screen.getByRole('tab', { name: 'Contacto' }), { button: 0, ctrlKey: false });
    expect(screen.getByText(/Puedes escribir sin iniciar sesión/)).toBeInTheDocument();
    expect(screen.getByText(/No hay un plazo de respuesta garantizado/)).toBeInTheDocument();
    expect(container.querySelector('#contacto')).not.toBeNull();
    expect(container.innerHTML).not.toContain('from-blue-900');
    expect(screen.queryByLabelText(/honeypotLabel|No rellenar/)).not.toBeInTheDocument();
  });
});
