import { describe, expect, it } from 'vitest';
import { parseSignupIntent, signUpHrefFor, signupIntentFromParams } from '@/lib/auth/signup-intent';

describe('intención previa al registro', () => {
    it('conserva destino interno y pregunta', () => {
        const intent = signupIntentFromParams({ next: '/research/ASTS', prompt: '  ¿Qué opinas? ' }, 1000);
        expect(intent).toEqual({ next: '/research/ASTS', prompt: '¿Qué opinas?', at: 1000 });
        expect(signUpHrefFor(intent)).toContain('/sign-up?');
        expect(signUpHrefFor(intent)).toContain('next=%2Fresearch%2FASTS');
    });

    it('rechaza destinos externos y no crea intención vacía', () => {
        expect(signupIntentFromParams({ next: 'https://otro.example' }, 1000)).toBeNull();
        expect(signupIntentFromParams({ next: '//otro.example' }, 1000)).toBeNull();
        expect(signupIntentFromParams({}, 1000)).toBeNull();
    });

    it('la intención guardada caduca a los 7 días y se re-sanea al leerla', () => {
        const raw = JSON.stringify({ next: '/watchlist', prompt: 'hola', at: 1000 });
        expect(parseSignupIntent(raw, 1000 + 60_000)?.next).toBe('/watchlist');
        expect(parseSignupIntent(raw, 1000 + 8 * 24 * 60 * 60 * 1000)).toBeNull();
        const tampered = JSON.stringify({ next: 'https://otro.example', prompt: 'hola', at: 1000 });
        expect(parseSignupIntent(tampered, 2000)?.next).toBe('/inicio');
    });
});
