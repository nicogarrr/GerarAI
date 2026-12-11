import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { LocaleProvider } from '@/lib/i18n/client';

const { refresh } = vi.hoisted(() => ({ refresh: vi.fn() }));
vi.mock('next/navigation', () => ({
    useRouter: () => ({ refresh }),
    usePathname: () => '/settings/perfil',
}));

import SectionRetry from '@/components/settings/SectionRetry';

describe('Ajustes > reintento por sección (auditoría 6, hallazgo 12)', () => {
    it('muestra el aviso y un botón Reintentar que refresca solo la página', () => {
        render(<LocaleProvider locale="es"><SectionRetry /></LocaleProvider>);
        expect(screen.getByText(/No disponible ahora/)).toBeInTheDocument();
        const retry = screen.getByRole('button', { name: 'Reintentar' });
        fireEvent.click(retry);
        expect(refresh).toHaveBeenCalledTimes(1);
    });
});
