/**
 * Lote 4 de cobertura frontend: CSP con nonce, traduccion EN de mensajes
 * fijos del motor, copy del panel de analistas y coherencia de los
 * catalogos EN. Modulos que ningun test importaba (cobertura 0 % medida):
 * security/csp, research/backend-error-en, research/analyst-targets-copy,
 * research/metric-labels-en, research/status-labels-en y
 * research/framework-terms-en.
 */
import { describe, expect, it } from 'vitest';

import { buildContentSecurityPolicy } from '@/lib/security/csp';
import { knownBackendMessageEn } from '@/lib/research/backend-error-en';
import { analystTargetsNote, referencePriceSourceText } from '@/lib/research/analyst-targets-copy';
import { METRIC_LABELS_EN } from '@/lib/research/metric-labels-en';
import { METRIC_LABELS } from '@/lib/research/metric-labels';
import { STATUS_LABELS_EN, RATING_LABELS_EN } from '@/lib/research/status-labels-en';
import { FRAMEWORK_TERMS_EN } from '@/lib/research/framework-terms-en';
import { FRAMEWORK_TERMS } from '@/lib/research/framework-terms';
import type { TranslateFn } from '@/lib/i18n/translate';

const t: TranslateFn = ((key: string, vars?: Record<string, unknown>) =>
    vars ? `${key}(${JSON.stringify(vars)})` : key) as unknown as TranslateFn;

describe('security/csp', () => {
    it('produccion: script-src con nonce y strict-dynamic, sin unsafe-inline', () => {
        const csp = buildContentSecurityPolicy('abc123', false);
        expect(csp).toContain("script-src 'self' 'nonce-abc123' 'strict-dynamic'");
        expect(csp).not.toContain("'unsafe-eval'");
        // unsafe-inline solo puede quedar en style-src, nunca en script-src.
        const script = csp.split('; ').find((d) => d.startsWith('script-src'));
        expect(script).not.toContain('unsafe-inline');
        expect(csp).toContain("default-src 'self'");
        expect(csp).toContain("object-src 'none'");
        expect(csp).toContain("frame-ancestors 'self'");
        expect(csp).toContain("base-uri 'self'");
        expect(csp).toContain("form-action 'self'");
    });

    it('desarrollo conserva la politica anterior (HMR necesita eval e inline)', () => {
        const csp = buildContentSecurityPolicy('abc123', true);
        expect(csp).toContain("script-src 'self' 'unsafe-inline' 'unsafe-eval'");
        expect(csp).not.toContain('nonce-abc123');
    });

    it('el nonce se interpola tal cual: es entrada de confianza (lo genera el middleware, aleatorio por peticion)', () => {
        // La funcion no sanea ni valida el nonce: quien la llama (middleware.ts)
        // debe pasar una cadena token-safe (su aleatorio por peticion). Este test
        // fija ese contrato para que nadie la reutilice con entrada externa.
        const csp = buildContentSecurityPolicy('abc123XYZ', false);
        expect(csp).toContain("'nonce-abc123XYZ'");
    });
});

describe('research/backend-error-en', () => {
    it('traduce frases fijas conocidas conservando los valores', () => {
        expect(knownBackendMessageEn('rango máximo: 30 días')).toBe('Maximum range: 30 days.');
        expect(knownBackendMessageEn('Ya existe una cartera con este nombre para el usuario.'))
            .toBe('A portfolio with this name already exists.');
        expect(knownBackendMessageEn('Divisa no reconocida: GBPP (se esperaba un código como EUR, USD o GBp)'))
            .toBe('Unrecognised currency: GBPP (expected a code such as EUR, USD or GBp)');
        expect(knownBackendMessageEn('El archivo supera el máximo de 10 MB para importación.'))
            .toBe('The file exceeds the 10 MB import limit.');
    });

    it('quita el prefijo de Pydantic antes de reconocer', () => {
        expect(knownBackendMessageEn('Value error, Fecha fuera de rango.')).toBe('Date out of range.');
    });

    it('un texto que no esta en el catalogo devuelve null (no se traduce a ciegas)', () => {
        expect(knownBackendMessageEn('Cualquier otra cosa')).toBeNull();
        expect(knownBackendMessageEn('')).toBeNull();
    });
});

describe('research/analyst-targets-copy', () => {
    const symbol = 'ASTS';

    it('sin datos: null; sin codigo (backend antiguo): el texto tal cual', () => {
        expect(analystTargetsNote(null, t)).toBeNull();
        expect(analystTargetsNote(undefined, t)).toBeNull();
        expect(analystTargetsNote({ symbol, note: 'nota en castellano' }, t)).toBe('nota en castellano');
        expect(analystTargetsNote({ symbol }, t)).toBeNull();
    });

    it('traduce por codigo estable, con instrumento en not_equity', () => {
        expect(analystTargetsNote({ symbol, note_code: 'fetch_failed' }, t)).toBe('ui.analystTargets.notes.fetchFailed');
        expect(analystTargetsNote({ symbol, note_code: 'consensus_only' }, t)).toBe('ui.analystTargets.notes.consensusOnly');
        expect(analystTargetsNote({ symbol, note_code: 'no_targets' }, t)).toBe('ui.analystTargets.notes.noTargets');
        expect(analystTargetsNote({ symbol, note_code: 'with_press' }, t)).toBe('ui.analystTargets.notes.withPress');
        const notEquity = analystTargetsNote({ symbol, note_code: 'not_equity', instrument_type: 'ETF' }, t);
        expect(notEquity).toContain('ui.analystTargets.notes.notEquity');
        expect(notEquity).toContain('ui.analystTargets.instrument.ETF');
    });

    it('instrumento: conocidos por nombre, desconocido con el tipo, vacio unknown', () => {
        const note = (type: string | null | undefined) =>
            analystTargetsNote({ symbol, note_code: 'not_equity', instrument_type: type }, t) as string;
        for (const type of ['ETF', 'MUTUALFUND', 'INDEX', 'CURRENCY', 'CRYPTOCURRENCY', 'FUTURE', 'OPTION']) {
            expect(note(type)).toContain(`instrument.${type}`);
        }
        expect(note(' WARRANT ')).toContain('instrument.other');
        expect(note(' WARRANT ')).toContain('WARRANT');
        expect(note(null)).toContain('instrument.unknown');
        expect(note('')).toContain('instrument.unknown');
    });

    it('fuente del precio de referencia: por codigo o texto tal cual', () => {
        expect(referencePriceSourceText({ symbol, reference_price_source_code: 'market_at_fetch' }, t))
            .toBe('ui.analystTargets.referencePriceSource.marketAtFetch');
        expect(referencePriceSourceText({ symbol, reference_price_source: 'fuente de mercado' }, t))
            .toBe('fuente de mercado');
        expect(referencePriceSourceText({ symbol }, t)).toBeNull();
    });
});

describe('catalogos EN de research', () => {
    it('metric-labels-en: mismas claves que el catalogo ES, valores no vacios', () => {
        for (const [key, value] of Object.entries(METRIC_LABELS_EN)) {
            expect(Object.hasOwn(METRIC_LABELS, key), `clave EN sin ES: ${key}`).toBe(true);
            expect(value.trim().length).toBeGreaterThan(0);
        }
    });

    it('status/rating-labels-en: valores no vacios y claves basicas presentes', () => {
        for (const catalog of [STATUS_LABELS_EN, RATING_LABELS_EN]) {
            for (const value of Object.values(catalog)) {
                expect(value.trim().length).toBeGreaterThan(0);
            }
        }
        expect(STATUS_LABELS_EN.published).toBe('published');
        expect(STATUS_LABELS_EN.final).toContain('pending approval');
        expect(RATING_LABELS_EN.buy).toBe('buy');
        expect(RATING_LABELS_EN.sell).toBe('sell');
    });

    it('framework-terms-en: excepciones reales del catalogo ES, sin claves inventadas', () => {
        for (const [key, value] of Object.entries(FRAMEWORK_TERMS_EN)) {
            expect(value.trim().length).toBeGreaterThan(0);
            expect(Object.hasOwn(FRAMEWORK_TERMS, key) || FRAMEWORK_TERMS_EN[key] === value).toBe(true);
        }
        expect(FRAMEWORK_TERMS_EN.cet1_ratio).toBe('CET1 ratio');
        expect(FRAMEWORK_TERMS_EN.arpu).toBe('ARPU');
    });
});
