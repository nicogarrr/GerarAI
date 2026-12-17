import { act, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const { refresh } = vi.hoisted(() => ({ refresh: vi.fn() }));
vi.mock('next/navigation', () => ({ useRouter: () => ({ refresh }) }));

import { LocaleProvider } from '@/lib/i18n/client';
import WatchlistRefreshButton from '@/components/watchlist/WatchlistRefreshButton';

const setVisibility = (state: DocumentVisibilityState) => {
    Object.defineProperty(document, 'visibilityState', { configurable: true, get: () => state });
};

describe('WatchlistRefreshButton', () => {
    beforeEach(() => {
        vi.clearAllMocks();
        setVisibility('visible');
        vi.useFakeTimers();
    });
    afterEach(() => {
        vi.useRealTimers();
    });

    it('el botón vuelve a resolver la página sin recargarla', () => {
        render(<WatchlistRefreshButton />);
        fireEvent.click(screen.getByRole('button', { name: /actualizar/i }));
        expect(refresh).toHaveBeenCalledOnce();
    });

    it('se actualiza solo cada minuto con la pestaña visible', () => {
        render(<WatchlistRefreshButton />);
        act(() => vi.advanceTimersByTime(59_000));
        expect(refresh).not.toHaveBeenCalled();
        act(() => vi.advanceTimersByTime(1_000));
        expect(refresh).toHaveBeenCalledOnce();
        act(() => vi.advanceTimersByTime(60_000));
        expect(refresh).toHaveBeenCalledTimes(2);
    });

    it('no gasta lecturas con la pestaña oculta', () => {
        setVisibility('hidden');
        render(<WatchlistRefreshButton />);
        act(() => vi.advanceTimersByTime(180_000));
        expect(refresh).not.toHaveBeenCalled();
    });

    it('al volver a la pestaña tras más de un minuto refresca al momento', () => {
        setVisibility('hidden');
        render(<WatchlistRefreshButton />);
        act(() => vi.advanceTimersByTime(180_000));
        expect(refresh).not.toHaveBeenCalled();
        setVisibility('visible');
        act(() => { document.dispatchEvent(new Event('visibilitychange')); });
        expect(refresh).toHaveBeenCalledOnce();
    });

    it('con la lectura en vuelo: botón deshabilitado, ocupado, texto de progreso y tamaño táctil', async () => {
        let settle!: () => void;
        refresh.mockReturnValue(new Promise<void>((done) => { settle = done; }));
        render(<WatchlistRefreshButton />);
        try {
            fireEvent.click(screen.getByRole('button', { name: /actualizar/i }));
            const button = screen.getByRole('button', { name: /actualizando/i });
            expect(button).toBeDisabled();
            expect(button.getAttribute('aria-busy')).toBe('true');
            // Token exacto: Button ya trae «max-sm:min-h-11» de base, y un
            // toContain('min-h-11') casaría con ella (falso positivo probado:
            // quitar la clase del componente no tumbaba este test).
            expect(button.className.split(/\s+/)).toContain('min-h-11');
        } finally {
            // La lectura se resuelve incluso si una aserción falla: una
            // transición colgada contamina el estado de React de los tests
            // siguientes (fallos en cascada ajenos al mutante).
            await act(async () => { settle(); });
        }
    });

    it('no apila lecturas: con una actualización en vuelo el intervalo espera a que termine', async () => {
        let settle!: () => void;
        refresh.mockReturnValue(new Promise<void>((done) => { settle = done; }));
        render(<WatchlistRefreshButton />);
        fireEvent.click(screen.getByRole('button', { name: /actualizar/i }));
        // Tres minutos con la primera lectura sin resolver: ni una más.
        act(() => vi.advanceTimersByTime(180_000));
        expect(refresh).toHaveBeenCalledOnce();
        // Terminada, el siguiente minuto vuelve a pedir.
        await act(async () => { settle(); });
        act(() => vi.advanceTimersByTime(60_000));
        expect(refresh).toHaveBeenCalledTimes(2);
    });

    it('muestra la hora de fin del intento sin atribuir éxito ni frescura (24 h)', async () => {
        vi.setSystemTime(new Date('2026-12-01T21:53:00'));
        let settle!: () => void;
        refresh.mockReturnValue(new Promise<void>((done) => { settle = done; }));
        render(<WatchlistRefreshButton />);
        // Antes de la primera lectura no se inventa una hora.
        expect(screen.queryByRole('status')).toBeNull();
        fireEvent.click(screen.getByRole('button', { name: /actualizar/i }));
        // En vuelo todavía no hay hora nueva.
        expect(screen.queryByRole('status')).toBeNull();
        vi.setSystemTime(new Date('2026-12-01T21:54:00'));
        // router.refresh no expone el resultado: al terminar solo sabemos
        // que hubo un intento, igual con datos nuevos, copia o un fallo.
        await act(async () => { settle(); });
        const status = screen.getByRole('status');
        expect(status).toHaveTextContent('Último intento: 21:54');
        expect(status).not.toHaveTextContent('Última actualización');
        expect(status.textContent).not.toMatch(/AM|PM/i);
    });

    it('en inglés la hora y el texto salen traducidos (12 h con AM/PM)', async () => {
        vi.setSystemTime(new Date('2026-12-01T21:53:00'));
        let settle!: () => void;
        refresh.mockReturnValue(new Promise<void>((done) => { settle = done; }));
        render(<LocaleProvider locale="en"><WatchlistRefreshButton /></LocaleProvider>);
        fireEvent.click(screen.getByRole('button', { name: /refresh/i }));
        await act(async () => { settle(); });
        // en-US pinta 12 h: sin el marcador el test no distingue en-US de es-ES.
        expect(screen.getByRole('status')).toHaveTextContent('Last attempt: 09:53 PM');
        expect(screen.getByRole('status')).not.toHaveTextContent('Last updated');
    });
});
