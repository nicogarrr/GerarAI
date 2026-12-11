import React from 'react';
import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { Button } from '@/components/ui/button';
import { DisabledButton } from '@/components/ui/disabled-button';

describe('Button: área táctil de 44 px en móvil', () => {
    for (const size of ['default', 'sm', 'icon', 'lg'] as const) {
        it(`talla ${size}`, () => {
            render(<Button size={size}>Acción</Button>);
            const cls = screen.getByRole('button', { name: 'Acción' }).className;
            // lg ya mide h-11 (44 px); el resto necesita el mínimo en móvil.
            expect(size === 'lg' ? cls.includes('h-11') : cls.includes('max-sm:min-h-11')).toBe(true);
        });
    }
    it('icon también llega a 44 px de ancho en móvil', () => {
        render(<Button size="icon" aria-label="Cerrar">x</Button>);
        expect(screen.getByRole('button', { name: 'Cerrar' }).className).toContain('max-sm:min-w-11');
    });
    it('una clase min-h propia del consumidor sigue ganando', () => {
        render(<Button className="min-h-0">Compacto</Button>);
        expect(screen.getByRole('button', { name: 'Compacto' }).className).toContain('min-h-0');
    });
});


describe('Button: native disabled reason and Slot', () => {
    it('renders a link as the single Slot child', () => {
        render(<Button asChild><a href="/discover">Discover</a></Button>);
        const link = screen.getByRole('link', { name: 'Discover' });
        expect(link.getAttribute('href')).toBe('/discover');
        expect(link.getAttribute('data-slot')).toBe('button');
        expect(link.hasAttribute('disabled')).toBe(false);
    });

    it('disables the native button and preserves existing description IDs', () => {
        render(<><span id="existing-help">Help</span><Button aria-describedby="existing-help" disabledReason="Wait for sync">Sync</Button></>);
        const button = screen.getByRole<HTMLButtonElement>('button', { name: 'Sync' });
        expect(button.disabled).toBe(true);
        expect(button.title).toBe('Wait for sync');
        const ids = button.getAttribute('aria-describedby')?.split(' ');
        expect(ids?.map((id) => document.getElementById(id)?.textContent)).toEqual(['Help', 'Wait for sync']);
    });
});


describe('DisabledButton: reason without a hover or activation', () => {
    it('shows and describes the reason by default, preserving caller help and native form behavior', () => {
        const onClick = vi.fn();
        const onSubmit = vi.fn((event: React.FormEvent) => event.preventDefault());
        render(<form onSubmit={onSubmit}><span id="help">Latest prices</span><DisabledButton type="submit" aria-describedby="help" reason="Wait for sync" onClick={onClick}>Sync</DisabledButton></form>);
        const button = screen.getByRole('button', { name: 'Sync' });
        expect(button).toBeDisabled();
        expect(button).toHaveAccessibleDescription('Latest prices Wait for sync');
        expect(screen.getByText('Wait for sync')).toBeVisible();
        fireEvent.click(button);
        expect(onClick).not.toHaveBeenCalled();
        expect(onSubmit).not.toHaveBeenCalled();
    });

    it('preserves the accessible reason when the visible note is explicitly omitted', () => {
        render(<DisabledButton showReason={false} reason="Wait for sync">Sync</DisabledButton>);
        expect(screen.getByRole('button', { name: 'Sync' })).toHaveAccessibleDescription('Wait for sync');
        expect(screen.getByText('Wait for sync')).not.toBeVisible();
    });
});
