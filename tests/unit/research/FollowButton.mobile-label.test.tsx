import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import FollowButton from '@/components/screener/FollowButton';

// El componente importa @/lib/actions/watchlist.actions (NO un hipotético
// watchlist-toggle.actions) y @/lib/toast (NO @/components/ui/toast): mockes
// equivocados dejaban pasar los tests sin comprobar el cableado real.
const m = vi.hoisted(() => ({
    add: vi.fn(),
    remove: vi.fn(),
    success: vi.fn(),
    showError: vi.fn(),
}));
vi.mock('@/lib/actions/watchlist.actions', () => ({
    addToWatchlist: m.add,
    removeFromWatchlist: m.remove,
}));
vi.mock('sonner', () => ({ toast: { success: m.success, error: vi.fn(), info: vi.fn() } }));
vi.mock('@/lib/toast', () => ({ showErrorToast: m.showError }));

beforeEach(() => {
    vi.clearAllMocks();
    m.add.mockResolvedValue({ success: true });
    m.remove.mockResolvedValue({ success: true });
});

describe('FollowButton compacto (cabecera de ficha)', () => {
    it('en móvil el estado «siguiendo» lleva etiqueta visible, no solo una ✓', () => {
        render(<FollowButton compact symbol="ASTS" isFollowed stateUnknown={false} />);
        expect(screen.getByText('Siguiendo')).toBeTruthy();
    });

    it('sin seguir muestra «Seguir» visible también en móvil', () => {
        render(<FollowButton compact symbol="ASTS" isFollowed={false} stateUnknown={false} />);
        expect(screen.getAllByText('Seguir').length).toBeGreaterThan(0);
    });

    it('sin aria-label: el nombre accesible es el texto visible (label-content-name-mismatch a 375 px)', () => {
        // Barrido axe 30-oct-2026, /research/MSFT a 375 px: el compacto
        // mostraba «Siguiendo» pero el aria-label decía «Dejar de seguir»
        // (violación seria WCAG 2.5.3). El nombre sale del contenido: en cada
        // breakpoint solo un span es visible y el otro lleva display:none.
        const { rerender } = render(<FollowButton compact symbol="ASTS" isFollowed stateUnknown={false} />);
        expect(screen.getByRole('button')).not.toHaveAttribute('aria-label');
        rerender(<FollowButton compact symbol="ASTS" isFollowed={false} stateUnknown={false} />);
        expect(screen.getByRole('button')).not.toHaveAttribute('aria-label');
        rerender(<FollowButton compact symbol="ASTS" isFollowed={false} stateUnknown />);
        expect(screen.getByRole('button')).not.toHaveAttribute('aria-label');
    });
});

describe('FollowButton · cableado de la acción', () => {
    it('al seguir envía símbolo y empresa, cambia aria-pressed y avisa con el símbolo', async () => {
        render(<FollowButton symbol="asts" company="AST SpaceMobile" />);
        const button = screen.getByRole('button');
        expect(button).toHaveAttribute('aria-pressed', 'false');

        fireEvent.click(button);

        await waitFor(() => expect(m.add).toHaveBeenCalledWith('asts', 'AST SpaceMobile'));
        expect(m.remove).not.toHaveBeenCalled();
        await waitFor(() => expect(button).toHaveAttribute('aria-pressed', 'true'));
        expect(m.success).toHaveBeenCalledWith('asts añadido a la watchlist');
    });

    it('al dejar de seguir llama a removeFromWatchlist, vuelve a «no seguido» y avisa', async () => {
        render(<FollowButton symbol="ASTS" isFollowed />);
        const button = screen.getByRole('button');

        fireEvent.click(button);

        await waitFor(() => expect(m.remove).toHaveBeenCalledWith('ASTS'));
        expect(m.add).not.toHaveBeenCalled();
        await waitFor(() => expect(button).toHaveAttribute('aria-pressed', 'false'));
        expect(m.success).toHaveBeenCalledWith('ASTS eliminado de la watchlist');
    });

    it('un duplicado sincroniza el estado visible y muestra el motivo del backend', async () => {
        m.add.mockResolvedValueOnce({ success: false, code: 'duplicate', message: 'Ya sigues este ticker.' });
        render(<FollowButton symbol="ASTS" />);
        const button = screen.getByRole('button');

        fireEvent.click(button);

        await waitFor(() => expect(m.showError).toHaveBeenCalledWith(
            'Ya sigues este ticker.',
            expect.objectContaining({ duplicateMessage: 'Ya sigues este ticker.', onRetry: expect.any(Function) }),
        ));
        expect(button).toHaveAttribute('aria-pressed', 'true');
        expect(m.success).not.toHaveBeenCalled();
    });

    it('un fallo de red ofrece reintentar y el reintento completa el seguimiento', async () => {
        const error = new Error('Offline');
        m.add.mockRejectedValueOnce(error).mockResolvedValueOnce({ success: true });
        render(<FollowButton symbol="ASTS" />);
        const button = screen.getByRole('button');

        fireEvent.click(button);

        await waitFor(() => expect(m.showError).toHaveBeenCalledWith(error, { onRetry: expect.any(Function) }));
        expect(button).toHaveAttribute('aria-pressed', 'false');
        expect(button).toBeEnabled();
        expect(m.success).not.toHaveBeenCalled();

        await act(async () => { await m.showError.mock.calls[0][1].onRetry(); });

        expect(m.add).toHaveBeenCalledTimes(2);
        await waitFor(() => expect(button).toHaveAttribute('aria-pressed', 'true'));
        expect(m.success).toHaveBeenCalledOnce();
    });

    it('se resincroniza si el servidor confirma un nuevo seguimiento', async () => {
        const view = render(<FollowButton symbol="ASTS" isFollowed={false} />);
        view.rerender(<FollowButton symbol="ASTS" isFollowed />);
        const button = screen.getByRole('button', { name: /dejar de seguir/i });
        expect(button).toHaveAttribute('aria-pressed', 'true');
        fireEvent.click(button);
        await waitFor(() => expect(m.remove).toHaveBeenCalledExactlyOnceWith('ASTS'));
        expect(m.add).not.toHaveBeenCalled();
    });

    it('no permite que un aviso anterior reenvíe una acción con seguimiento desconocido', async () => {
        m.add.mockRejectedValueOnce(new Error('Offline'));
        const view = render(<FollowButton symbol="ASTS" />);
        fireEvent.click(screen.getByRole('button'));
        await waitFor(() => expect(m.showError).toHaveBeenCalledOnce());
        const { onRetry } = m.showError.mock.calls[0][1] as { onRetry: () => Promise<void> };
        view.rerender(<FollowButton symbol="ASTS" stateUnknown />);
        expect(screen.getByRole('button')).toBeDisabled();
        await act(async () => onRetry());
        expect(m.add).toHaveBeenCalledOnce();
        expect(screen.getByRole('button')).not.toHaveAttribute('aria-pressed');
    });

    it('una lectura nueva reemplaza el cambio local incluso si repite el valor inicial', async () => {
        const first = { membershipSnapshot: 'read-1' };
        const next = { membershipSnapshot: 'read-2' };
        const view = render(<FollowButton symbol="ASTS" isFollowed={false} {...first} />);
        const control = screen.getByRole('button');
        control.focus();
        await act(async () => fireEvent.click(control));
        expect(control).toHaveAttribute('aria-pressed', 'true');
        view.rerender(<FollowButton symbol="ASTS" company="AST SpaceMobile" isFollowed={false} {...first} />);
        expect(control).toHaveAttribute('aria-pressed', 'true');
        view.rerender(<FollowButton symbol="ASTS" company="AST SpaceMobile" isFollowed={false} {...next} />);
        expect(screen.getByRole('button')).toBe(control);
        expect(control).toHaveAttribute('aria-pressed', 'false');
        expect(control).toHaveFocus();
        expect(m.add).toHaveBeenCalledTimes(1);
        expect(m.remove).not.toHaveBeenCalled();
    });

    it('una lectura nueva del mismo símbolo invalida el resultado pendiente sin reenviar la acción', async () => {
        const previous = Promise.withResolvers<{ success: true }>();
        m.add.mockReturnValueOnce(previous.promise);
        const view = render(<FollowButton symbol="ASTS" isFollowed={false} membershipSnapshot="read-1" />);
        fireEvent.click(screen.getByRole('button'));
        view.rerender(<FollowButton symbol="ASTS" isFollowed={false} membershipSnapshot="read-2" />);
        expect(screen.getByRole('button')).toBeDisabled();
        await act(async () => previous.resolve({ success: true }));
        const control = screen.getByRole('button');
        expect(control).toBeEnabled();
        expect(control).toHaveAttribute('aria-pressed', 'false');
        expect(m.success).not.toHaveBeenCalled();
        expect(m.add).toHaveBeenCalledTimes(1);
    });

    it('no marca como confirmado un seguimiento anterior si la lectura actual falla', () => {
        const view = render(<FollowButton symbol="ASTS" isFollowed />);
        expect(screen.getByRole('button')).toHaveAttribute('aria-pressed', 'true');
        view.rerender(<FollowButton symbol="ASTS" isFollowed stateUnknown />);
        const control = screen.getByRole('button');
        expect(control).toBeDisabled();
        expect(control).not.toHaveAttribute('aria-pressed');
        expect(control.querySelector('svg')).toBeNull();
    });

    it('una respuesta tardía del símbolo anterior no cambia el botón nuevo', async () => {
        const previous = Promise.withResolvers<{ success: true }>();
        m.add.mockReturnValueOnce(previous.promise);
        const view = render(<FollowButton symbol="ASTS" />);
        fireEvent.click(screen.getByRole('button'));
        view.rerender(<FollowButton symbol="MSFT" />);
        await act(async () => previous.resolve({ success: true }));
        expect(screen.getByRole('button', { name: 'Seguir' })).toHaveAttribute('aria-pressed', 'false');
        expect(m.success).not.toHaveBeenCalled();
    });
});
