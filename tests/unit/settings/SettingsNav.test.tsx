import { fireEvent, render, screen, within } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import SettingsNav from '@/components/settings/SettingsNav';
import { LocaleProvider } from '@/lib/i18n/client';

const current = vi.hoisted(() => ({ path: '/settings/perfil' }));
vi.mock('next/navigation', () => ({ usePathname: () => current.path }));

const paths = ['/settings/perfil', '/settings/conexiones', '/settings/dca-alertas', '/settings/ia', '/settings/fiscalidad'];

describe.each(['es', 'en'] as const)('SettingsNav · %s', (locale) => {
  it.each(paths)('conserva una lista única y señala la ruta actual %s', (path) => {
    current.path = path;
    render(<LocaleProvider locale={locale}><SettingsNav /></LocaleProvider>);
    const nav = screen.getByRole('navigation', { name: locale === 'es' ? 'Secciones de ajustes' : 'Settings sections' });
    const button = within(nav).getByRole('button');
    expect(button).toHaveAttribute('type', 'button');
    expect(button).toHaveAttribute('aria-expanded', 'false');
    fireEvent.click(button);
    expect(button).toHaveAttribute('aria-expanded', 'true');
    const links = within(nav).getAllByRole('link');
    expect(links.map((link) => link.getAttribute('href'))).toEqual(['/settings', ...paths, '/security', '/help']);
    const hub = within(nav).getByRole('link', { name: locale === 'es' ? 'Ajustes' : 'Settings' });
    expect(hub).toHaveAttribute('href', '/settings');
    expect(hub).not.toHaveAttribute('aria-current');
    const list = document.getElementById(button.getAttribute('aria-controls')!);
    expect(list).toContainElement(links[0]);
    expect(within(nav).getByRole('link', { current: 'page' })).toHaveAttribute('href', path);
    links[2].focus();
    fireEvent.keyDown(links[2], { key: 'Escape' });
    expect(button).toHaveAttribute('aria-expanded', 'false');
    expect(button).toHaveFocus();
  });
});
