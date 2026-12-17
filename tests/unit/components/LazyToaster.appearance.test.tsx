import { render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import LazyToaster from '@/components/ui/lazy-toaster';

vi.mock('next/dynamic', async () => {
    const { lazy, Suspense } = await import('react');
    return {
        default: (load: () => Promise<React.ComponentType<{ theme?: string }>>) => {
            const Deferred = lazy(async () => ({ default: await load() }));
            return (props: { theme?: string }) => <Suspense fallback={null}><Deferred {...props} /></Suspense>;
        },
    };
});

vi.mock('sonner', () => ({
    Toaster: ({ theme }: { theme: string }) => <div role="status">{theme}</div>,
}));

describe('apariencia de avisos del shell', () => {
    it('usa oscuro cuando el shell no indica apariencia', async () => {
        render(<LazyToaster />);
        expect(await screen.findByRole('status')).toHaveTextContent(/^dark$/);
    });

    it('propaga la apariencia explícita incluso al cambiar sin remontar el shell', async () => {
        const { rerender } = render(<LazyToaster appearance="light" />);
        expect(await screen.findByRole('status')).toHaveTextContent(/^light$/);
        rerender(<LazyToaster appearance="dark" />);
        expect(screen.getByRole('status')).toHaveTextContent(/^dark$/);
    });
});
