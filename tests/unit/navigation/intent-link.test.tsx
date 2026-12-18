import { act, cleanup, fireEvent, render, screen } from '@testing-library/react';
import type { ComponentProps } from 'react';
import { afterEach, describe, expect, it, vi } from 'vitest';

vi.mock('next/navigation', () => ({
    usePathname: () => '/inicio',
}));

vi.mock('next/link', () => ({
    default: ({ prefetch, ...props }: ComponentProps<'a'> & { prefetch?: boolean }) => (
        <a {...props} data-prefetch={String(prefetch)} />
    ),
}));

import IntentLink from '@/components/layout/IntentLink';

describe('IntentLink', () => {
    afterEach(() => {
        cleanup();
        window.history.pushState({}, '', '/');
        vi.useRealTimers();
    });

    it('un toque seguido de eventos de ratón sintetizados no habilita la precarga', () => {
        const onMouseEnter = vi.fn();
        const onFocus = vi.fn();
        render(<IntentLink href="/watchlist" onMouseEnter={onMouseEnter} onFocus={onFocus}>Seguimiento</IntentLink>);
        const link = screen.getByRole('link');
        const matches = vi.spyOn(link, 'matches').mockReturnValue(false);
        fireEvent.pointerOver(link, { pointerType: 'touch' });
        fireEvent.mouseOver(link);
        fireEvent.focus(link);
        expect(link).toHaveAttribute('data-prefetch', 'false');
        expect(onMouseEnter).toHaveBeenCalledOnce();
        expect(onFocus).toHaveBeenCalledOnce();
        matches.mockRestore();
    });

    it('el puntero del ratón habilita la precarga y conserva el callback', () => {
        const onPointerEnter = vi.fn();
        render(<IntentLink href="/watchlist" onPointerEnter={onPointerEnter}>Seguimiento</IntentLink>);
        const link = screen.getByRole('link');
        const event = new PointerEvent('pointerover', { bubbles: true, pointerType: 'mouse' });
        fireEvent(link, event);
        fireEvent.mouseOver(link);
        expect(link).toHaveAttribute('data-prefetch', 'true');
        expect(onPointerEnter).toHaveBeenCalledOnce();
    });

    it('el foco visible de teclado habilita la precarga', () => {
        render(<IntentLink href="/watchlist">Seguimiento</IntentLink>);
        const link = screen.getByRole('link');
        const matches = vi.spyOn(link, 'matches').mockImplementation(selector => selector === ':focus-visible');
        fireEvent.focus(link);
        expect(link).toHaveAttribute('data-prefetch', 'true');
        matches.mockRestore();
    });

    it('el clic pinta al instante la barra de navegacion y marca aria-busy', () => {
        render(<IntentLink href="/watchlist">Seguimiento</IntentLink>);
        const link = screen.getByRole('link');
        expect(link).not.toHaveAttribute('data-nav-pending');
        fireEvent.click(link);
        expect(link).toHaveAttribute('data-nav-pending', 'true');
        expect(link).toHaveAttribute('aria-busy', 'true');
        expect(link.querySelector('[data-nav-progress]')).not.toBeNull();
    });

    it('clic al mismo destino no anuncia navegacion', () => {
        render(<IntentLink href="/inicio">Inicio</IntentLink>);
        const link = screen.getByRole('link');
        fireEvent.click(link);
        expect(link).not.toHaveAttribute('data-nav-pending');
    });

    it('misma ruta con otra query sí anuncia navegación y apaga el destino tocado', () => {
        window.history.pushState({}, '', '/inicio?tab=movimientos');
        render(<IntentLink href="/inicio">Inicio</IntentLink>);
        const link = screen.getByRole('link');
        fireEvent.click(link);
        expect(link).toHaveAttribute('data-nav-pending', 'true');
        expect(link.className).toContain('opacity-60');
    });

    it('destino con ancla en la misma ruta y query no anuncia navegación', () => {
        window.history.pushState({}, '', '/inicio');
        render(<IntentLink href="/inicio#resumen">Resumen</IntentLink>);
        const link = screen.getByRole('link');
        fireEvent.click(link);
        expect(link).not.toHaveAttribute('data-nav-pending');
    });

    it('la llegada a misma ruta con otra query y ancla retira el aviso sin esperar al techo', () => {
        vi.useFakeTimers();
        window.history.pushState({}, '', '/inicio');
        render(<IntentLink href="/inicio?tab=otra#resumen">Otra pestaña</IntentLink>);
        const link = screen.getByRole('link');
        fireEvent.click(link);
        expect(link).toHaveAttribute('data-nav-pending', 'true');
        window.history.pushState({}, '', '/inicio?tab=otra#resumen');
        act(() => { vi.advanceTimersByTime(250); });
        expect(link).not.toHaveAttribute('data-nav-pending');
    });

    it('ctrl+clic abre otra pestana: sin barra en esta', () => {
        render(<IntentLink href="/watchlist">Seguimiento</IntentLink>);
        const link = screen.getByRole('link');
        fireEvent.click(link, { ctrlKey: true });
        expect(link).not.toHaveAttribute('data-nav-pending');
        expect(link.querySelector('[data-nav-progress]')).toBeNull();
    });
});
