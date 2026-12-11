import React from 'react';
import { renderToString } from "react-dom/server";
import { LocaleProvider } from "@/lib/i18n/client";
import { fireEvent, render, screen } from '@testing-library/react';
import { expect, it, vi } from 'vitest';
import { Panel } from '@/components/ui/panel';

it('separates action and title in the accessible name before and after toggling', () => {
    vi.stubGlobal('matchMedia', () => ({ matches: false, addEventListener() {}, removeEventListener() {} }));
    render(<Panel title="Modelo a largo plazo" collapsible>Contenido</Panel>);
    const toggle = screen.getByRole('button', { name: 'Expandir Modelo a largo plazo' });
    expect(toggle).toHaveAttribute('aria-expanded', 'false');
    fireEvent.click(toggle);
    expect(screen.getByRole('button', { name: 'Contraer Modelo a largo plazo' })).toHaveAttribute('aria-expanded', 'true');
    vi.unstubAllGlobals();
});

it.each([
    ['es', 'El panel se podrá desplegar cuando termine de cargar la página.'],
    ['en', 'You can expand this panel once the page finishes loading.'],
] as const)('explains the disabled server-rendered toggle in %s and removes the hint after hydration', (locale, hint) => {
    const panel = <LocaleProvider locale={locale}><Panel title="Fixture" collapsible>Contenido</Panel></LocaleProvider>;
    const server = document.createElement('div');
    server.innerHTML = renderToString(panel);
    const disabled = server.querySelector('button');
    expect(disabled).toBeDisabled();
    expect(server.querySelector(`[id="${disabled?.getAttribute('aria-describedby')}"]`)).toHaveTextContent(hint);
    vi.stubGlobal('matchMedia', () => ({ matches: false, addEventListener() {}, removeEventListener() {} }));
    try {
        render(panel);
        expect(screen.getByRole('button')).toBeEnabled();
        expect(screen.queryByText(hint)).not.toBeInTheDocument();
    } finally { vi.unstubAllGlobals(); }
});
