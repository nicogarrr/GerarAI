import { fireEvent, render, screen } from '@testing-library/react';
import { renderToString } from 'react-dom/server';
import { describe, expect, it, vi } from 'vitest';
import AppearancePreview from '@/components/settings/AppearancePreview';
import { LocaleProvider } from '@/lib/i18n/client';
import { APPEARANCE_COOKIE, resolveAppearance } from '@/lib/ui/appearance';

describe('Ajustes > vista previa de apariencia', () => {
  it('solo acepta valores conocidos y por defecto pinta oscuro', () => {
    for (const value of [undefined, null, 'system', '', 'LIGHT', 'dark']) {
      expect(resolveAppearance(value)).toBe('dark');
    }
    expect(resolveAppearance('light')).toBe('light');
  });

  it.each([
    ['es', 'Apariencia', 'Oscuro', 'Claro'],
    ['en', 'Appearance', 'Dark', 'Light'],
  ] as const)('%s: elige, conserva el foco y deja la preferencia lista para el HTML del servidor', (locale, title, dark, light) => {
    document.cookie = `${APPEARANCE_COOKIE}=; path=/; max-age=0`;
    const view = render(<LocaleProvider locale={locale}><AppearancePreview initial={resolveAppearance(undefined)} /></LocaleProvider>);
    const region = screen.getByRole('region', { name: title });
    const choice = screen.getByRole('radio', { name: light });
    expect(screen.getByRole('radio', { name: dark })).toBeChecked();
    expect(region).toHaveAttribute('data-appearance-preview', 'dark');
    choice.focus();
    fireEvent.click(choice);
    expect(choice).toBeChecked();
    expect(choice).toHaveFocus();
    expect(region).toHaveAttribute('data-appearance-preview', 'light');
    const saved = document.cookie.match(/(?:^|; )gerarai_theme=([^;]+)/)?.[1];
    expect(saved).toBe('light');
    view.unmount();
    const html = renderToString(<LocaleProvider locale={locale}><AppearancePreview initial={resolveAppearance(saved)} /></LocaleProvider>);
    expect(html).toContain('data-appearance-preview="light"');
    expect(html).toMatch(/checked=""[^>]*\/>/);
  });

  it('si no hay acceso a cookies, mantiene la vista previa y avisa que no la guardó', () => {
    const setter = vi.spyOn(document, 'cookie', 'set').mockImplementation(() => { throw new Error('blocked'); });
    try {
      render(<LocaleProvider locale="en"><AppearancePreview initial="dark" /></LocaleProvider>);
      fireEvent.click(screen.getByRole('radio', { name: 'Light' }));
      expect(screen.getByRole('radio', { name: 'Light' })).toBeChecked();
      expect(screen.getByRole('status')).toHaveTextContent('Your theme could not be saved in this browser.');
    } finally { setter.mockRestore(); }
  });
});
