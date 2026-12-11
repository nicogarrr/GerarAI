import { render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import PublicShell from '@/components/layout/PublicShell';

const route = vi.hoisted(() => ({ pathname: '/help' }));
vi.mock('next/navigation', () => ({ usePathname: () => route.pathname }));
vi.mock('@/components/layout/BottomNav', () => ({ default: () => <nav aria-label="Mobile app navigation" data-bottom-nav /> }));

const shell = (signedIn: boolean) => <PublicShell className="public-shell" signedIn={signedIn}><main>Public content</main></PublicShell>;
const nav = () => screen.queryByRole('navigation', { name: 'Mobile app navigation' });
const hasMobilePadding = () => screen.getByRole('main').parentElement?.classList.contains('pb-[calc(4.5rem+env(safe-area-inset-bottom))]');

describe('public mobile app navigation', () => {
    it('tracks signed-in client navigation to and from Help and changes footer spacing with it', () => {
        route.pathname = '/help';
        const view = render(shell(true));
        expect(nav()).toBeInTheDocument();
        expect(hasMobilePadding()).toBe(true);
        for (const path of ['/', '/metodologia', '/help-center']) {
            route.pathname = path;
            view.rerender(shell(true));
            expect(nav()).not.toBeInTheDocument();
            expect(hasMobilePadding()).toBe(false);
        }
        route.pathname = '/help/topics';
        view.rerender(shell(true));
        expect(nav()).toBeInTheDocument();
        expect(hasMobilePadding()).toBe(true);
    });

    it('does not show the app navigation or reserve space on anonymous Help', () => {
        route.pathname = '/help';
        render(shell(false));
        expect(nav()).not.toBeInTheDocument();
        expect(hasMobilePadding()).toBe(false);
    });
});
