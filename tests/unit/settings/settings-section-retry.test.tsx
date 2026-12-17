import { Suspense, useState } from 'react';
import { act, fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { LocaleProvider } from '@/lib/i18n/client';

const { refresh } = vi.hoisted(() => ({ refresh: vi.fn() }));
vi.mock('next/navigation', () => ({
    useRouter: () => ({ refresh }),
    usePathname: () => '/settings/perfil',
}));

import SectionRetry from '@/components/settings/SectionRetry';
import HubRetry from '@/components/settings/HubRetry';

describe('Ajustes > reintento por sección (auditoría 6, hallazgo 12)', () => {
    it('muestra el aviso y un botón Reintentar que refresca solo la página', () => {
        render(<LocaleProvider locale="es"><SectionRetry /></LocaleProvider>);
        expect(screen.getByText(/No disponible ahora/)).toBeInTheDocument();
        const retry = screen.getByRole('button', { name: 'Reintentar' });
        fireEvent.click(retry);
        expect(refresh).toHaveBeenCalledTimes(1);
    });
});

it.each([['sección', SectionRetry], ['índice', HubRetry]] as const)(
    '%s: anuncia el reintento, mantiene foco y evita repetirlo mientras está pendiente',
    async (_place, Retry) => {
        let resolve!: () => void;
        let ready = false;
        const data = new Promise<void>((done) => { resolve = () => { ready = true; done(); }; });
        function PendingPanel({ active }: { active: boolean }) {
            if (active && !ready) throw data;
            return active ? <p>Lectura terminada</p> : null;
        }
        refresh.mockReset();
        function RouteFixture() {
            const [current, setCurrent] = useState(false);
            refresh.mockImplementation(() => { setCurrent(true); });
            return <LocaleProvider locale="es"><Suspense fallback={null}><Retry /><PendingPanel active={current} /></Suspense></LocaleProvider>;
        }
        render(<RouteFixture />);
        const button = screen.getByRole('button', { name: 'Reintentar' });
        button.focus();
        fireEvent.click(button);
        expect(button).toHaveFocus();
        expect(button).toHaveAttribute('aria-disabled', 'true');
        expect(button).toHaveTextContent('Reintentando…');
        fireEvent.click(button);
        expect(refresh).toHaveBeenCalledTimes(1);
        await act(async () => { resolve(); await data; });
        expect(await screen.findByText('Lectura terminada')).toBeVisible();
        expect(button).not.toHaveAttribute('aria-disabled', 'true');
        expect(button).toHaveTextContent('Reintentar');
        expect(button).toHaveFocus();
    },
);
