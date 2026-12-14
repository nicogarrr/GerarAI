import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import HelpTabs from '@/components/help/HelpTabs';
import { LocaleProvider } from '@/lib/i18n/client';

// Auditoría 7, hallazgo 17: «Los enlaces a research … watchlisty
// exportación». El párrafo de /help se arma con fragmentos i18n y spans;
// el espacio entre «watchlist» y «y» era un espacio literal JSX, frágil
// ante un reformateo. Ahora es un {' '} explícito; este test fija la frase.
// A11 (vivo): el mismo párrafo pegaba también al principio («Los enlaces
// aresearch,cartera,riesgo…»): TODOS los huecos son {' '} explícitos y el
// test fija la frase entera, en los dos idiomas.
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

  it.each(['es', 'en'] as const)('la frase entera del aviso, sin pegados (%s)', (locale) => {
    render(
      <LocaleProvider locale={locale}>
        <HelpTabs />
      </LocaleProvider>,
    );
    const paragraph = screen.getByText(locale === 'es' ? /Los enlaces a/ : /The links to/);
    const expected =
      locale === 'es'
        ? 'Los enlaces a research, cartera, riesgo, ProPicks, alertas, insiders, watchlist y exportación describen módulos del espacio de trabajo y requieren iniciar sesión.'
        : 'The links to research, portfolio, risk, ProPicks, alerts, insiders, watchlist and export describe workspace modules and require signing in.';
    expect(paragraph.textContent).toContain(expected);
    for (const glued of ['aresearch', 'research,cartera', 'cartera,riesgo', 'riesgo,ProPicks', 'ProPicks,alertas', 'alertas,insiders', 'insiders,watchlist']) {
      expect(paragraph.textContent).not.toContain(glued);
    }
  });
  it('con sesión iniciada no trata la visita como anónima: sin aviso de login', () => {
    render(
      <LocaleProvider locale="es">
        <HelpTabs signedIn />
      </LocaleProvider>,
    );
    expect(screen.queryByText(/requieren iniciar sesión/)).toBeNull();
    expect(screen.queryByText(/Los enlaces a/)).toBeNull();
    expect(screen.getByText(/Sesión activa/)).toBeTruthy();
    expect(screen.getByRole('link', { name: /Ir a mi panel/ })).toBeTruthy();
  });
});
