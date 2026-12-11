import { act, render, screen } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { createPrivateViewScope, clearPrivateViewsOnSignOut, LOGOUT_SIGNAL } from '@/lib/auth/private-view-cache';
import { runSignOut } from '@/lib/auth/sign-out-flow';
import { PrivateViewCacheScope } from '@/components/PrivateViewCacheScope';

beforeEach(() => window.localStorage.clear());

describe('private views and logout', () => {
    it('purges only the retired namespaces before redirect and never lets an old callback recreate data', async () => {
        const scope = createPrivateViewScope('fixture-A');
        for (const key of ['gerarai:alerts-overview:fixture-A', 'gerarai:plan:fixture-A', 'gerarai:knowledge-library:fixture-B']) {
            localStorage.setItem(key, 'old synthetic payload');
        }
        localStorage.setItem('gerarai:unrelated', 'leave me');
        scope.write('alerts', 'fixture-A', 'fresh synthetic payload');
        const late = () => scope.write('alerts', 'fixture-A', 'late synthetic payload');
        const push = vi.fn(() => {
            late();
            expect(scope.read('alerts', 'fixture-A')).toBeNull();
            expect(Object.keys(localStorage).sort()).toEqual([LOGOUT_SIGNAL, 'gerarai:unrelated'].sort());
        });
        await expect(runSignOut({ signOut: async () => ({ success: true }), clearPrivateViews: clearPrivateViewsOnSignOut, push, refresh: vi.fn(), notifyError: vi.fn() })).resolves.toBe(true);
        expect(push).toHaveBeenCalledWith('/sign-in');
        late();
        expect(scope.read('alerts', 'fixture-A')).toBeNull();
        const next = createPrivateViewScope('fixture-B');
        expect(next.read('alerts', 'fixture-A')).toBeNull();
        expect(next.read('alerts', 'fixture-B')).toBeNull();
        next.write('alerts', 'fixture-B', 'B only');
        expect(next.read('alerts', 'fixture-B')).toBe('B only');
        expect(next.read('alerts', 'fixture-A')).toBeNull();
        expect(JSON.stringify(localStorage)).not.toContain('B only');
    });

    it('does not revoke a session the server failed to close', async () => {
        const clear = vi.fn();
        const push = vi.fn();
        await expect(runSignOut({ signOut: async () => ({ success: false }), clearPrivateViews: clear, push, refresh: vi.fn(), notifyError: vi.fn() })).resolves.toBe(false);
        expect(clear).not.toHaveBeenCalled();
        expect(push).not.toHaveBeenCalled();
    });

    it('hides mounted private content on another tab logout', async () => {
        render(<PrivateViewCacheScope userId="fixture-A"><p>Synthetic private content</p></PrivateViewCacheScope>);
        expect(screen.getByText('Synthetic private content')).toBeVisible();
        await act(async () => {
            localStorage.setItem(LOGOUT_SIGNAL, 'different opaque signal');
            window.dispatchEvent(new StorageEvent('storage', { key: LOGOUT_SIGNAL, newValue: 'different opaque signal' }));
        });
        expect(screen.queryByText('Synthetic private content')).not.toBeInTheDocument();
    });

    it('uses a new empty scope on account switch or reload; old data expires even within a scope', () => {
        const a = createPrivateViewScope('fixture-A');
        a.write('plan', 'fixture-A', 'A only');
        expect(createPrivateViewScope('fixture-A').read('plan', 'fixture-A')).toBeNull();
        expect(createPrivateViewScope('fixture-B').read('plan', 'fixture-A')).toBeNull();
        const later = Date.now() + 31 * 60_000;
        vi.spyOn(Date, 'now').mockReturnValue(later);
        expect(a.read('plan', 'fixture-A')).toBeNull();
    });
});
