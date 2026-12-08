import { describe, expect, it } from 'vitest';
import { isInternalHref, resolveProposedActions } from '@/lib/brain/proposed-actions';

describe('resolveProposedActions', () => {
    it('une etiquetas con su destino por etiqueta exacta', () => {
        const resolved = resolveProposedActions(
            ['Crear la primera tesis para AAPL', 'Pregunta por un ticker'],
            [
                { label: 'Crear la primera tesis para AAPL', href: '/research/AAPL/tesis' },
                { label: 'Pregunta por un ticker', panel_action: 'focus-ticker' },
            ],
        );
        expect(resolved).toEqual([
            { label: 'Crear la primera tesis para AAPL', href: '/research/AAPL/tesis', panelAction: null },
            { label: 'Pregunta por un ticker', href: null, panelAction: 'focus-ticker' },
        ]);
    });

    it('deja como texto las etiquetas sin destino válido', () => {
        const resolved = resolveProposedActions(
            ['Ingerir hechos financieros SEC/FMP antes de sacar conclusiones cuantitativas', 'Otra'],
            [
                { label: 'Ingerir hechos financieros SEC/FMP antes de sacar conclusiones cuantitativas' },
                { label: 'Otra', href: 'https://exterior.example.com/robo' },
                { label: 'Otra', href: '//exterior.example.com/robo' },
            ],
        );
        expect(resolved).toEqual([
            { label: 'Ingerir hechos financieros SEC/FMP antes de sacar conclusiones cuantitativas', href: null, panelAction: null },
            { label: 'Otra', href: null, panelAction: null },
        ]);
    });

    it('descarta destinos cuya etiqueta no está en la lista y acciones no válidas', () => {
        expect(resolveProposedActions([], [{ label: 'Huérfana', href: '/research' }])).toEqual([]);
        expect(resolveProposedActions(['', 'Vale'], [{ label: 'Vale', href: '/research/sources' }])).toEqual([
            { label: 'Vale', href: '/research/sources', panelAction: null },
        ]);
        expect(resolveProposedActions(['Vale'], null)).toEqual([
            { label: 'Vale', href: null, panelAction: null },
        ]);
        expect(resolveProposedActions(['Vale'], [{ label: 'Vale', href: '/research', panel_action: 'inventada' } as never])).toEqual([
            { label: 'Vale', href: '/research', panelAction: null },
        ]);
    });

    it('isInternalHref solo acepta rutas internas relativas', () => {
        expect(isInternalHref('/research/AAPL?view=tesis')).toBe(true);
        expect(isInternalHref('/research/news?ticker=AAPL')).toBe(true);
        expect(isInternalHref('https://example.com')).toBe(false);
        expect(isInternalHref('//example.com')).toBe(false);
        expect(isInternalHref('/research/AAPL tesis')).toBe(false);
        expect(isInternalHref('/\\evil.com')).toBe(false);
        expect(isInternalHref('/\\\\evil.com')).toBe(false);
        expect(isInternalHref(null)).toBe(false);
        expect(isInternalHref(undefined)).toBe(false);
    });
});
