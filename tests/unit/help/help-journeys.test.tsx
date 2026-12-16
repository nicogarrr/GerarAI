import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import HelpTabs from '@/components/help/HelpTabs';
import { LocaleProvider } from '@/lib/i18n/client';
import { HELP_JOURNEYS, helpMatches, journeyKeys } from '@/lib/help/journeys';
import { createTranslator } from '@/lib/i18n/translate';

describe('recorridos de ayuda', () => {
  it('los 9 recorridos tienen textos es/en y destino interno', () => {
    expect(HELP_JOURNEYS).toHaveLength(9);
    for (const locale of ['es', 'en'] as const) {
      const t = createTranslator(locale);
      for (const journey of HELP_JOURNEYS) {
        expect(journey.href.startsWith('/')).toBe(true);
        for (const key of Object.values(journeyKeys(journey.id))) {
          expect(t(key), `${locale}:${key}`).not.toContain('help.journeys');
          expect(t(key).length).toBeGreaterThan(3);
        }
      }
    }
  });
  it('busca sin acentos y por sinónimos', () => {
    expect(helpMatches('fiscalidad', 'Fiscalidad española')).toBe(true);
    expect(helpMatches('720', 'modelo 720 hacienda')).toBe(true);
    expect(helpMatches('importar extracto', 'importar cartera')).toBe(false);
    expect(helpMatches('', 'lo que sea')).toBe(true);
  });
  it('el buscador filtra recorridos y glosario; sin resultados enseña el siguiente paso', () => {
    render(<LocaleProvider locale="es"><HelpTabs /></LocaleProvider>);
    const input = screen.getByLabelText('Buscar en la ayuda');
    fireEvent.change(input, { target: { value: 'modelo 720' } });
    expect(screen.getByRole('heading', { name: 'Fiscalidad española' })).toBeInTheDocument();
    expect(screen.queryByRole('heading', { name: 'Importar tu cartera' })).not.toBeInTheDocument();
    fireEvent.change(input, { target: { value: 'wacc' } });
    expect(screen.getByText(/coste medio ponderado/i)).toBeInTheDocument();
    fireEvent.change(input, { target: { value: 'zzzqqq' } });
    expect(screen.getByText(/Sin resultados/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Limpiar búsqueda' }));
    expect(screen.getByRole('heading', { name: 'Importar tu cartera' })).toBeInTheDocument();
  });
  it('junto al tour, la vuelta atrás de «Primeros pasos» enlaza a Inicio', () => {
    render(<LocaleProvider locale="es"><HelpTabs signedIn /></LocaleProvider>);
    expect(screen.getByRole('link', { name: 'Repetir el tour de primera vez' })).toHaveAttribute('href', '/inicio?tour=1');
    expect(screen.getByRole('link', { name: 'Volver a ver «Primeros pasos» en Inicio' }))
      .toHaveAttribute('href', '/inicio?primeros-pasos=1');
  });
  it('cada recorrido enlaza a su pantalla real', () => {
    render(<LocaleProvider locale="es"><HelpTabs /></LocaleProvider>);
    expect(screen.getByRole('link', { name: 'Ir a Cartera' })).toHaveAttribute('href', '/portfolio');
    expect(screen.getByRole('link', { name: 'Abrir What-If' })).toHaveAttribute('href', '/portfolio/what-if');
    expect(screen.getByRole('link', { name: 'Abrir el Cerebro' })).toHaveAttribute('href', '/research/assistant');
  });

  it.each(['es', 'en'] as const)('prioriza la navegación y el buscador antes de los nueve recorridos (%s)', (locale) => {
    render(<LocaleProvider locale={locale}><HelpTabs signedIn /></LocaleProvider>);
    const first = screen.getAllByRole('article')[0];
    const tabs = screen.getByRole('tablist');
    const input = screen.getByRole('searchbox');
    expect(tabs.compareDocumentPosition(first) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(input.compareDocumentPosition(first) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(input.compareDocumentPosition(screen.getByText(locale === 'es' ? /Sesión activa/ : /You are signed in/)) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  });

  it.each(['es', 'en'] as const)('una coincidencia no repite preguntas y limpiar devuelve el foco (%s)', (locale) => {
    const es = locale === 'es';
    render(<LocaleProvider locale={locale}><HelpTabs /></LocaleProvider>);
    const input = screen.getByRole('searchbox');
    const question = es ? '¿Cómo importo mi cartera?' : 'How do I import my portfolio?';
    fireEvent.change(input, { target: { value: question } });
    const headings = screen.getAllByRole('heading', { name: question });
    expect(headings).toHaveLength(1);
    expect(headings[0].closest('details')).toHaveAttribute('open');
    expect(screen.queryByText(es ? '¿Cuánto cuesta? ¿Qué planes hay?' : 'How much does it cost? What plans are there?')).not.toBeInTheDocument();
    const clear = screen.getByRole('button', { name: es ? 'Limpiar búsqueda' : 'Clear search' });
    fireEvent.change(input, { target: { value: 'zzz-000' } });
    expect(screen.queryByText(question)).not.toBeInTheDocument();
    expect(screen.getByRole('status')).toHaveTextContent(es ? 'Sin resultados' : 'No results');
    clear.focus();
    fireEvent.click(clear);
    expect(input).toHaveFocus();
    expect(input).toHaveValue('');
    expect(screen.getByText(question)).toBeInTheDocument();
  });

  it.each(['es', 'en'] as const)('también encuentra documentación y contacto (%s)', (locale) => {
    const es = locale === 'es';
    render(<LocaleProvider locale={locale}><HelpTabs /></LocaleProvider>);
    const input = screen.getByRole('searchbox');
    const contact = es ? 'Contacto' : 'Contact';
    const docs = es ? 'Documentación' : 'Documentation';
    const shortcut = () => screen.getByRole('link', { name: contact });
    expect(shortcut()).toHaveAttribute('href', '#contacto');
    expect(shortcut().closest('li')).toBeNull();
    input.focus();
    fireEvent.change(input, { target: { value: contact } });
    expect(shortcut()).toHaveAttribute('href', '#contacto');
    expect(shortcut().closest('li')).not.toBeNull();
    expect(input).toHaveFocus();
    fireEvent.change(input, { target: { value: docs } });
    expect(shortcut().closest('li')).toBeNull();
    expect(input).toHaveFocus();
    expect(screen.getByRole('link', { name: docs })).toHaveAttribute('href', '#docs-inicio');
  });

  it('un enlace de recorrido no queda oculto por el filtro o la pestaña anterior', async () => {
    render(<LocaleProvider locale="es"><HelpTabs /></LocaleProvider>);
    const changeHash = (hash: string) => {
      history.replaceState(null, '', hash);
      fireEvent(window, new HashChangeEvent('hashchange'));
    };
    try {
      fireEvent.change(screen.getByRole('searchbox'), { target: { value: 'zzz-000' } });
      changeHash('#contacto');
      await waitFor(() => expect(document.getElementById('contacto')).toHaveFocus());
      changeHash('#docs-glosario');
      await waitFor(() => expect(document.getElementById('docs-glosario')).toHaveFocus());
      changeHash('#recorrido-fiscalidad');
      await waitFor(() => expect(document.getElementById('recorrido-fiscalidad')).toHaveFocus());
      expect(screen.getByRole('searchbox')).toHaveValue('');
      expect(screen.getByRole('tab', { name: 'FAQs' })).toHaveAttribute('aria-selected', 'true');
    } finally {
      history.replaceState(null, '', window.location.pathname);
    }
  });
});
