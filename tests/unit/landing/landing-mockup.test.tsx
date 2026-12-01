import { cleanup, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

import LandingMockup from '@/components/landing/LandingMockup';

const fakeMatchMedia = (matching: string | null) => (query: string) => ({
    matches: query === matching,
    media: query,
    addEventListener: () => undefined,
    removeEventListener: () => undefined,
});

afterEach(() => {
    cleanup();
    vi.unstubAllGlobals();
});

describe('LandingMockup: marco inicial según el viewport', () => {
    it('sin matchMedia (jsdom o navegador antiguo) no falla y queda en ordenador', () => {
        render(<LandingMockup />);
        expect(screen.getByRole('button', { name: 'Ver en ordenador' })).toHaveAttribute('aria-pressed', 'true');
    });

    it('viewport móvil elige la maqueta de móvil tras montar', () => {
        vi.stubGlobal('matchMedia', fakeMatchMedia('(max-width: 639px)'));
        render(<LandingMockup />);
        expect(screen.getByRole('button', { name: 'Ver en móvil' })).toHaveAttribute('aria-pressed', 'true');
    });

    it('viewport tablet elige la maqueta de tablet tras montar', () => {
        vi.stubGlobal('matchMedia', fakeMatchMedia('(min-width: 640px) and (max-width: 1023px)'));
        render(<LandingMockup />);
        expect(screen.getByRole('button', { name: 'Ver en tablet' })).toHaveAttribute('aria-pressed', 'true');
    });

    it('viewport de escritorio conserva la maqueta de ordenador', () => {
        vi.stubGlobal('matchMedia', fakeMatchMedia(null));
        render(<LandingMockup />);
        expect(screen.getByRole('button', { name: 'Ver en ordenador' })).toHaveAttribute('aria-pressed', 'true');
    });
});
