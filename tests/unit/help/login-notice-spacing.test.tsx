import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import HelpTabs from '@/components/help/HelpTabs';
import { LocaleProvider } from '@/lib/i18n/client';

// Auditoría 7, hallazgo 17: «Los enlaces a research … watchlisty
// exportación». El párrafo de /help se arma con fragmentos i18n y spans;
// el espacio entre «watchlist» y «y» era un espacio literal JSX, frágil
// ante un reformateo. Ahora es un {' '} explícito; este test fija la frase.
describe('HelpTabs: aviso de inicio de sesión', () => {
  it.each(['es', 'en'] as const)('«watchlist y exportación» con espacios (%s)', (locale) => {
    render(
      <LocaleProvider locale={locale}>
        <HelpTabs />
      </LocaleProvider>,
    );
    const paragraph = screen.getByText(locale === 'es' ? /Los enlaces a/ : /The links to/);
    expect(paragraph.textContent).toContain(
      locale === 'es' ? 'watchlist y exportación' : 'watchlist and export',
    );
    expect(paragraph.textContent).not.toContain('watchlisty');
    expect(paragraph.textContent).not.toContain('watchlistand');
  });
});
