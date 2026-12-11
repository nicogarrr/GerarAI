import { render } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const status = vi.hoisted(() => ({ pending: false }));
const i18n = vi.hoisted(() => ({ locale: 'es' as 'es' | 'en' }));
vi.mock('next/link', async (orig) => ({
    ...(await orig<typeof import('next/link')>()),
    useLinkStatus: () => ({ pending: status.pending }),
}));
vi.mock('@/lib/i18n/client', async () => {
    const es = (await import('@/lib/i18n/messages/es/common.json')).default;
    const en = (await import('@/lib/i18n/messages/en/common.json')).default;
    return {
        useT: () => (key: string) => {
            const dict = i18n.locale === 'en' ? en : es;
            return key === 'common.states.loading' ? dict.states.loading : key;
        },
    };
});

import { LinkPendingIndicator } from '@/components/layout/LinkPendingIndicator';

beforeEach(() => { status.pending = false; i18n.locale = 'es'; });

describe('LinkPendingIndicator', () => {
    it('sin navegación pendiente no pinta nada (no desplaza el layout ni cambia etiquetas)', () => {
        const { container } = render(<LinkPendingIndicator />);
        expect(container).toBeEmptyDOMElement();
    });

    it('con la transición pendiente pinta un punto decorativo oculto a lectores', () => {
        status.pending = true;
        const { container } = render(<LinkPendingIndicator />);
        const dot = container.querySelector('span');
        expect(dot).not.toBeNull();
        expect(dot).toHaveAttribute('aria-hidden', 'true');
        expect(dot).toBeEmptyDOMElement();
        expect(dot!.className).toContain('animate-pulse');
    });

    it('sigue el estado: aparece y desaparece al re-renderizar', () => {
        const view = render(<LinkPendingIndicator />);
        expect(view.container.querySelector('span')).toBeNull();
        status.pending = true;
        view.rerender(<LinkPendingIndicator />);
        expect(view.container.querySelector('span')).not.toBeNull();
        status.pending = false;
        view.rerender(<LinkPendingIndicator />);
        expect(view.container.querySelector('span')).toBeNull();
    });

    it('anuncia la espera en español solo a lectores de pantalla', () => {
        status.pending = true;
        const { container } = render(<LinkPendingIndicator />);
        const sr = container.querySelector('.sr-only');
        expect(sr).not.toBeNull();
        expect(sr!.textContent).toBe('Cargando...');
    });

    it('en inglés anuncia «Loading...» (la cadena no va hardcodeada en español)', () => {
        i18n.locale = 'en';
        status.pending = true;
        const { container } = render(<LinkPendingIndicator />);
        const sr = container.querySelector('.sr-only');
        expect(sr).not.toBeNull();
        expect(sr!.textContent).toBe('Loading...');
        expect(sr!.textContent).not.toContain('Cargando');
    });
});
