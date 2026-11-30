import { render } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const status = vi.hoisted(() => ({ pending: false }));
vi.mock('next/link', async (orig) => ({
    ...(await orig<typeof import('next/link')>()),
    useLinkStatus: () => ({ pending: status.pending }),
}));

import { LinkPendingIndicator } from '@/components/layout/LinkPendingIndicator';

beforeEach(() => { status.pending = false; });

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
});
