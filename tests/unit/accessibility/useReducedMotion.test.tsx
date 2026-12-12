import { renderHook } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { useReducedMotion } from '@/hooks/useReducedMotion';

afterEach(() => {
    vi.unstubAllGlobals();
});

function stubMatchMedia(matches: boolean) {
    vi.stubGlobal('matchMedia', vi.fn((query: string) => ({
        matches,
        media: query,
        addEventListener: vi.fn(),
        removeEventListener: vi.fn(),
    })));
}

describe('useReducedMotion', () => {
    it('true cuando el sistema pide movimiento reducido', () => {
        stubMatchMedia(true);
        const { result } = renderHook(() => useReducedMotion());
        expect(result.current).toBe(true);
    });

    it('false sin la preferencia', () => {
        stubMatchMedia(false);
        const { result } = renderHook(() => useReducedMotion());
        expect(result.current).toBe(false);
    });

    it('false (sin explotar) si matchMedia no existe, p. ej. jsdom', () => {
        vi.stubGlobal('matchMedia', undefined);
        const { result } = renderHook(() => useReducedMotion());
        expect(result.current).toBe(false);
    });
});
