import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

vi.mock('@/components/UserDropdownMenu', () => ({
    default: ({ initiallyOpen }: { initiallyOpen?: boolean }) => (
        <div data-testid="menu-armado" data-open={String(initiallyOpen)} />
    ),
}));

import UserDropdown from '@/components/UserDropdown';

const user = { name: 'Nico' } as unknown as User;

describe('UserDropdown (lote 45): arme del menu diferido', () => {
    it('click en el trigger arma el menu cargado y retira el boton plano', async () => {
        render(<UserDropdown user={user} />);
        fireEvent.click(screen.getByRole('button'));
        expect(await screen.findByTestId('menu-armado')).toBeTruthy();
        expect(screen.getByTestId('menu-armado').getAttribute('data-open')).toBe('true');
        expect(screen.queryByRole('button')).toBeNull();
    });

    it.each(['Enter', ' ', 'ArrowDown', 'ArrowUp'])('tecla %s arma el menu (patron ARIA de menu button)', async (key) => {
        render(<UserDropdown user={user} />);
        fireEvent.keyDown(screen.getByRole('button'), { key });
        expect(await screen.findByTestId('menu-armado')).toBeTruthy();
    });

    it('una tecla no listada NO arma el menu y el trigger sigue cerrado', () => {
        render(<UserDropdown user={user} />);
        const btn = screen.getByRole('button');
        fireEvent.keyDown(btn, { key: 'x' });
        expect(screen.queryByTestId('menu-armado')).toBeNull();
        expect(screen.getByRole('button').getAttribute('aria-expanded')).toBe('false');
        expect(screen.getByRole('button').getAttribute('data-state')).toBe('closed');
    });

    // La precarga del chunk en hover/focus NO es pineable en vitest (el import()
    // no es observable sin instrumentar): se declara. Lo que si se pinea es lo
    // observable: hover/focus NO arman el menu ni abren el trigger.
    it('hover/focus NO arman el menu ni abren el trigger', () => {
        render(<UserDropdown user={user} />);
        const btn = screen.getByRole('button');
        fireEvent.pointerEnter(btn);
        fireEvent.focus(btn);
        expect(screen.queryByTestId('menu-armado')).toBeNull();
        expect(screen.getByRole('button').getAttribute('aria-expanded')).toBe('false');
    });
});
