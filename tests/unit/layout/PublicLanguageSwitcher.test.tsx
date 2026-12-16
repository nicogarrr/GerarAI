import { fireEvent, render } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import PublicLanguageSwitcher from '@/components/layout/PublicLanguageSwitcher';
import { hardNavigate } from '@/lib/ui/hard-navigate';

/**
 * Selector ES/EN visible de las páginas públicas (QA 2026-12-16): escribe
 * la cookie `gerarai_locale` como Ajustes → Idioma; en las rutas de idioma
 * fijo inglés cruza a la contraparte española con recarga completa.
 */

const nav = vi.hoisted(() => ({ refresh: vi.fn(), replace: vi.fn(), pathname: '/precios' }));
vi.mock('next/navigation', () => ({
    useRouter: () => ({ refresh: nav.refresh, replace: nav.replace }),
    usePathname: () => nav.pathname,
}));
vi.mock('@/lib/ui/hard-navigate', () => ({ hardNavigate: vi.fn() }));

const assign = vi.mocked(hardNavigate);

beforeEach(() => {
    nav.refresh.mockReset();
    nav.replace.mockReset();
    assign.mockReset();
    nav.pathname = '/precios';
    window.history.replaceState(null, '', '/precios');
    document.cookie = 'gerarai_locale=;path=/;max-age=0';
});

function cookieLocale(): string | null {
    return document.cookie.match(/gerarai_locale=(es|en)/)?.[1] ?? null;
}

describe('PublicLanguageSwitcher', () => {
    it('en una página ES ofrece «English», escribe la cookie EN y refresca en la misma página', () => {
        const { getByRole } = render(
            <PublicLanguageSwitcher locale="es" label="English" ariaLabel="Cambiar el idioma a inglés" />,
        );
        fireEvent.click(getByRole('button', { name: 'English Cambiar el idioma a inglés' }));
        expect(cookieLocale()).toBe('en');
        expect(nav.replace).toHaveBeenCalledWith('/precios');
        expect(assign).not.toHaveBeenCalled();
    });

    it('en /demo (idioma fijo inglés) «Español» escribe la cookie ES y cruza a /ejemplo con recarga', () => {
        nav.pathname = '/demo';
        const { getByRole } = render(
            <PublicLanguageSwitcher locale="en" label="Español" ariaLabel="Ver la versión en español" />,
        );
        fireEvent.click(getByRole('button', { name: 'Español Ver la versión en español' }));
        expect(cookieLocale()).toBe('es');
        expect(assign).toHaveBeenCalledWith('/ejemplo');
        expect(nav.refresh).not.toHaveBeenCalled();
    });

    it('en /en cruza a la portada española', () => {
        nav.pathname = '/en';
        const { getByRole } = render(
            <PublicLanguageSwitcher locale="en" label="Español" ariaLabel="Ver la versión en español" />,
        );
        fireEvent.click(getByRole('button', { name: 'Español Ver la versión en español' }));
        expect(assign).toHaveBeenCalledWith('/');
    });

    it('en una página EN por cookie (no fija) «Español» solo refresca', () => {
        nav.pathname = '/precios';
        const { getByRole } = render(
            <PublicLanguageSwitcher locale="en" label="Español" ariaLabel="Ver la versión en español" />,
        );
        fireEvent.click(getByRole('button', { name: 'Español Ver la versión en español' }));
        expect(cookieLocale()).toBe('es');
        expect(nav.replace).toHaveBeenCalledWith('/precios');
        expect(assign).not.toHaveBeenCalled();
    });

    it('al cambiar limpia el ?lang= de la URL (si no, el parámetro ganaría a la cookie nueva)', () => {
        window.history.replaceState(null, '', '/precios?lang=en');
        const { getByRole } = render(
            <PublicLanguageSwitcher locale="en" label="Español" ariaLabel="Ver la versión en español" />,
        );
        fireEvent.click(getByRole('button', { name: 'Español Ver la versión en español' }));
        expect(cookieLocale()).toBe('es');
        expect(nav.replace).toHaveBeenCalledWith('/precios');
    });

    it('al cambiar conserva los filtros y el fragmento; solo se borra ?lang=', () => {
        window.history.replaceState(null, '', '/metodologia?lang=en&vista=faq#seccion-3');
        const { getByRole } = render(
            <PublicLanguageSwitcher locale="en" label="Español" ariaLabel="Ver la versión en español" />,
        );
        fireEvent.click(getByRole('button', { name: 'Español Ver la versión en español' }));
        expect(nav.replace).toHaveBeenCalledWith('/metodologia?vista=faq#seccion-3');
    });

    it('conserva el objetivo táctil mínimo de 44px en la variante por defecto', () => {
        const { getByRole } = render(
            <PublicLanguageSwitcher locale="es" label="English" ariaLabel="Cambiar el idioma a inglés" />,
        );
        const button = getByRole('button', { name: 'English Cambiar el idioma a inglés' });
        expect(button.className).toContain('min-h-11');
        expect(button.className).toContain('min-w-11');
    });

    it('el nombre accesible CONTIENE la etiqueta visible (WCAG 2.5.3) y el endónimo lleva su lang', () => {
        // Un aria-label que reemplaza el texto visible deja fuera el
        // comando de voz que lo lee (HOLD del revisor, 16-dic-2026).
        const { getByRole } = render(
            <PublicLanguageSwitcher locale="es" label="English" ariaLabel="Cambiar el idioma a inglés" />,
        );
        const button = getByRole('button', { name: /English/ });
        expect(button.getAttribute('aria-label')).toBeNull();
        const endonym = button.querySelector('span[lang="en"]');
        expect(endonym?.textContent).toBe('English');
        expect(button.textContent).toContain('Cambiar el idioma a inglés');
    });
});
