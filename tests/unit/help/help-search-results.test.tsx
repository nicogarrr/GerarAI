import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import HelpTabs from '@/components/help/HelpTabs';
import { LocaleProvider } from '@/lib/i18n/client';

const locales = ['es', 'en'] as const;

describe.each(locales)('resultados de Ayuda (%s)', (locale) => {
  const es = locale === 'es';

  it.each(['wAcC', es ? 'Coste medio ponderado de capital' : 'Weighted average cost of capital'])('prioriza la definición exacta de %s sin perder las menciones', (query) => {
    const { container } = render(<LocaleProvider locale={locale}><HelpTabs /></LocaleProvider>);
    fireEvent.change(screen.getByRole('searchbox'), { target: { value: query } });
    const terms = [...container.querySelectorAll('dt')];
    expect(terms[0]).toHaveTextContent(/^WACC/);
    expect(terms.filter((term) => /^WACC/.test(term.textContent ?? ''))).toHaveLength(1);
    if (query === 'wAcC') {
      expect(terms[1]).toHaveTextContent(/^DCF/);
      const docs = screen.getByRole('link', { name: es ? 'Glosario y metodología' : 'Glossary and methodology' });
      expect(terms[0].compareDocumentPosition(docs) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    }
  });

  it('avisa de coincidencias, ausencia y limpieza en la misma región', () => {
    render(<LocaleProvider locale={locale}><HelpTabs /></LocaleProvider>);
    const input = screen.getByRole('searchbox');
    const searchStatus = screen.getByRole('status');
    fireEvent.change(input, { target: { value: 'WACC' } });
    expect(searchStatus).toHaveTextContent(es ? /^[0-9]+ resultados$/ : /^[0-9]+ results$/);
    fireEvent.change(input, { target: { value: 'wefslfjksn' } });
    expect(searchStatus).toHaveTextContent(es ? 'Sin resultados.' : 'No results.');
    fireEvent.change(input, { target: { value: es ? 'coste medio ponderado de capital' : 'weighted average cost of capital' } });
    expect(searchStatus).toHaveTextContent(es ? '1 resultado' : '1 result');
    fireEvent.click(screen.getByRole('button', { name: es ? 'Limpiar búsqueda' : 'Clear search' }));
    expect(searchStatus).toBeEmptyDOMElement();
    expect(input).toHaveFocus();
  });

  it('salir hacia Documentación quita el aviso de búsqueda vacía sin mover el foco al campo', () => {
    render(<LocaleProvider locale={locale}><HelpTabs /></LocaleProvider>);
    const input = screen.getByRole('searchbox');
    fireEvent.change(input, { target: { value: 'sincoincidencia-zzq' } });
    const searchStatus = screen.getByRole('status');
    expect(searchStatus).not.toBeEmptyDOMElement();
    const docs = screen.getByRole('tab', { name: es ? 'Documentación' : 'Documentation' });
    docs.focus();
    fireEvent.mouseDown(docs, { button: 0 });
    expect(docs).toHaveAttribute('aria-selected', 'true');
    expect(docs).toHaveFocus();
    expect(input).toHaveValue('');
    expect(searchStatus).toBeEmptyDOMElement();
  });

  it('abrir un resultado de otra pestaña lleva al destino y termina la búsqueda', async () => {
    render(<LocaleProvider locale={locale}><HelpTabs /></LocaleProvider>);
    const input = screen.getByRole('searchbox');
    const docs = es ? 'Documentación' : 'Documentation';
    fireEvent.change(input, { target: { value: docs } });
    expect(screen.getByRole('link', { name: docs })).toHaveAttribute('href', '#docs-inicio');
    const searchStatus = screen.getByRole('status');
    expect(searchStatus).not.toBeEmptyDOMElement();
    const originalUrl = window.location.pathname + window.location.search;
    try {
      history.replaceState(null, '', '#docs-inicio');
      fireEvent(window, new HashChangeEvent('hashchange'));
      await waitFor(() => expect(document.getElementById('docs-inicio')).toHaveFocus());
      expect(input).toHaveValue('');
      expect(searchStatus).toBeEmptyDOMElement();
    } finally {
      history.replaceState(null, '', originalUrl);
    }
  });

  it('distingue la cobertura de compañías de la disponibilidad por sesión', () => {
    render(<LocaleProvider locale={locale}><HelpTabs /></LocaleProvider>);
    fireEvent.change(screen.getByRole('searchbox'), { target: { value: es ? '¿Qué mercados y horarios cubre?' : 'Which markets and hours are covered?' } });
    expect(screen.getByText(es ? /no se garantiza cobertura continua/i : /continuous coverage is not guaranteed/i)).toBeInTheDocument();
    expect(screen.getByText(es ? /preapertura, poscierre o sesión nocturna/i : /pre-market, after-hours, or overnight/i)).toBeInTheDocument();
  });
});
