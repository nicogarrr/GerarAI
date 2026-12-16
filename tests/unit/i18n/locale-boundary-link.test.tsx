import { render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

const state = vi.hoisted(() => ({ path: '/' }));
vi.mock('next/navigation', () => ({ usePathname: () => state.path }));
vi.mock('next/link', () => ({
    default: (props: Record<string, unknown>) => {
        const { href, children, ...rest } = props;
        return <a data-next-link="1" href={String(href)} {...rest}>{children as React.ReactNode}</a>;
    },
}));

import { LocaleBoundaryLink } from '@/components/layout/LocaleBoundaryLink';

describe('LocaleBoundaryLink', () => {
    it.each([
        ['/', '/demo', true], ['/precios', '/demo', true], ['/demo', '/', true], ['/en', '/sign-up', true],
        ['/', '/precios', false], ['/demo', '/en', false], ['/en', '/demo', false], ['/demo', '/demo', false],
    ])('%s → %s recarga=%s', (path, href, crossing) => {
        state.path = path;
        render(<LocaleBoundaryLink href={href} className="x">ir</LocaleBoundaryLink>);
        const link = screen.getByRole('link', { name: 'ir' });
        expect(link).toHaveAttribute('href', href);
        // Al cruzar la frontera de idioma fijo es un <a> normal (recarga del
        // documento); en el mismo lado conserva la navegación cliente.
        expect(link.hasAttribute('data-next-link')).toBe(!crossing);
    });
});
