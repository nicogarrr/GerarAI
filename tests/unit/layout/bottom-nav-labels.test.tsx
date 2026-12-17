import { render, screen, within } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import BottomNav from '@/components/layout/BottomNav';
import { ExperienceModeProvider } from '@/components/ui/experience-mode';
import { LocaleProvider } from '@/lib/i18n/client';

vi.mock('next/navigation', () => ({ usePathname: () => '/research' }));

describe('BottomNav: el nombre accesible coincide con la etiqueta visible', () => {
  it.each([
    ['es', 'principiante', 'Investigar', 'Sigo'],
    ['es', 'avanzado', 'Investigar', 'Watchlist'],
    ['en', 'principiante', 'Research', 'Following'],
    ['en', 'avanzado', 'Research', 'Watchlist'],
  ] as const)('%s / %s: se pueden activar los cinco destinos por su texto visible', (locale, mode, research, watchlist) => {
    render(<LocaleProvider locale={locale}><ExperienceModeProvider mode={mode}><BottomNav /></ExperienceModeProvider></LocaleProvider>);
    const links = within(screen.getByRole('navigation')).getAllByRole('link');
    expect(links).toHaveLength(5);
    for (const link of links) expect(link).toHaveAccessibleName(link.textContent ?? '');
    expect(screen.getByRole('link', { name: research })).toHaveAttribute('href', '/research');
    expect(screen.getByRole('link', { name: research })).toHaveAttribute('aria-current', 'page');
    expect(screen.getByRole('link', { name: watchlist })).toHaveAttribute('href', '/watchlist');
  });
});
