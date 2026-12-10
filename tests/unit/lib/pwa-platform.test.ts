// Detección de plataforma PWA: la lógica real (UA, matchMedia, flag de Safari)
// siempre se mockea en los componentes; aquí se prueba el módulo directamente.
import { afterEach, describe, expect, it, vi } from 'vitest';

import { isIos, isStandalone } from '@/lib/pwa/platform';

function stubPlatform(ua: string, { touch = 0, standaloneMedia = false, safariStandalone }: {
    touch?: number; standaloneMedia?: boolean; safariStandalone?: boolean;
} = {}) {
    vi.stubGlobal('matchMedia', (query: string) => ({
        matches: query === '(display-mode: standalone)' ? standaloneMedia : false,
        media: query,
        addEventListener: vi.fn(),
        removeEventListener: vi.fn(),
    }));
    Object.defineProperty(window.navigator, 'userAgent', { value: ua, configurable: true });
    Object.defineProperty(window.navigator, 'maxTouchPoints', { value: touch, configurable: true });
    const nav = window.navigator as Navigator & { standalone?: boolean };
    if (safariStandalone === undefined) delete nav.standalone;
    else nav.standalone = safariStandalone;
}

afterEach(() => vi.unstubAllGlobals());

describe('isStandalone', () => {
    it('true con display-mode standalone (Android/desktop instalado)', () => {
        stubPlatform('Mozilla/5.0 (Linux; Android 14)', { standaloneMedia: true });
        expect(isStandalone()).toBe(true);
    });

    it('true con el flag navigator.standalone de Safari iOS aunque matchMedia diga que no', () => {
        stubPlatform('Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X)', { safariStandalone: true });
        expect(isStandalone()).toBe(true);
    });

    it('false en navegador normal (ni media ni flag)', () => {
        stubPlatform('Mozilla/5.0 (X11; Linux x86_64) Chrome/120', { safariStandalone: false });
        expect(isStandalone()).toBe(false);
    });
});

describe('isIos', () => {
    it.each(['iPhone', 'iPad', 'iPod'])('true con %s en el UA', (device) => {
        stubPlatform(`Mozilla/5.0 (${device}; CPU OS 17_0 like Mac OS X)`);
        expect(isIos()).toBe(true);
    });

    it('true en iPadOS 13+ que se presenta como Macintosh con pantalla táctil', () => {
        stubPlatform('Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7)', { touch: 5 });
        expect(isIos()).toBe(true);
    });

    it('false en un Mac de verdad (Macintosh sin táctil)', () => {
        stubPlatform('Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7)', { touch: 0 });
        expect(isIos()).toBe(false);
    });

    it('false en Android y desktop', () => {
        stubPlatform('Mozilla/5.0 (Linux; Android 14; Pixel 8)');
        expect(isIos()).toBe(false);
        stubPlatform('Mozilla/5.0 (Windows NT 10.0; Win64; x64)');
        expect(isIos()).toBe(false);
    });
});
