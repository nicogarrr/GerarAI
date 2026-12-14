import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';

import HeaderAlertsLink from '@/components/layout/HeaderAlertsLink';
import { publishInboxCount } from '@/lib/alerts/inbox';

const route = vi.hoisted(() => ({ path: '/inicio' }));
vi.mock('next/navigation', () => ({ usePathname: () => route.path }));

const count = { open: 1301, critical: 1, high: 1000, medium: 300, low: 0, info: 0 };
const response = () => Response.json({ data: count });

afterEach(() => {
    route.path = '/inicio';
    vi.unstubAllGlobals();
});

it('solo abrevia la insignia; tras un fallo no mantiene una cifra como actual y al reconectar la recupera', async () => {
    const read = vi.fn().mockResolvedValueOnce(response()).mockRejectedValueOnce(new Error('offline'))
        .mockResolvedValueOnce(response());
    vi.stubGlobal('fetch', read);
    render(<HeaderAlertsLink label="Alertas" />);
    expect(await screen.findByTestId('alerts-badge')).toHaveTextContent(/^999\+$/);
    const bell = screen.getByRole('link', { name: 'Alertas: 1.001 eventos por revisar (crítica o alta) de 1.301 eventos abiertos en la bandeja. No son reglas activas.' });
    fireEvent(window, new Event('focus'));
    await waitFor(() => expect(bell).toHaveAccessibleName('Alertas'));
    expect(screen.queryByTestId('alerts-badge')).toBeNull();
    fireEvent(window, new Event('online'));
    expect(await screen.findByTestId('alerts-badge')).toBeVisible();
    expect(read).toHaveBeenCalledTimes(3);
});

it.each([
    () => new Response(null, { status: 401 }),
    () => Response.json({ data: count, error: 'unavailable' }),
    () => Response.json({ data: { ...count, open: 3 } }),
])('no muestra la lectura anterior ante un error HTTP, de sección o de desglose', async (failure) => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValueOnce(response()).mockResolvedValueOnce(failure()));
    render(<HeaderAlertsLink label="Alertas" />);
    await screen.findByTestId('alerts-badge');
    fireEvent(window, new Event('focus'));
    await waitFor(() => expect(screen.queryByTestId('alerts-badge')).toBeNull());
    expect(screen.getByRole('link')).toHaveAccessibleName('Alertas');
});

it('la lectura lenta de Inicio no pisa la bandeja al navegar', async () => {
    let finish!: (value: Response) => void;
    const slow = new Promise<Response>((resolve) => { finish = resolve; });
    const read = vi.fn().mockReturnValue(slow);
    vi.stubGlobal('fetch', read);
    const { rerender } = render(<HeaderAlertsLink label="Alertas" />);
    await waitFor(() => expect(read).toHaveBeenCalledTimes(1));
    route.path = '/alerts';
    rerender(<HeaderAlertsLink label="Alertas" />);
    act(() => publishInboxCount({ ...count, open: 302, high: 1 }));
    await act(async () => { finish(response()); await slow; });
    expect(screen.getByTestId('alerts-badge')).toHaveTextContent(/^2$/);
    expect(screen.getByRole('link')).toHaveAccessibleName('Alertas: 2 eventos por revisar (crítica o alta) de 302 eventos abiertos en la bandeja. No son reglas activas.');
    expect(read).toHaveBeenCalledTimes(1);
});
