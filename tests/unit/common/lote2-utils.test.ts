/**
 * Lote 2 de cobertura frontend: utilidades puras de busqueda, riesgo,
 * validacion de path params, mercado y tarjetas de alerta que ningun test
 * importaba (cobertura 0 % medida en la suite vitest). Fija el
 * comportamiento documentado en cada cabecera: plegado de diacriticos,
 * traduccion de textos de riesgo solo en ingles, rechazo de enteros no
 * positivos (path traversal), divisa fallback del grafico en listados en
 * subunidad, cobertura de ficha sin extrapolar y destino principal de la
 * tarjeta de alerta.
 */
import { describe, expect, it } from 'vitest';

import { foldSearchQuery } from '@/lib/search-query';
import { riskAlertText } from '@/lib/risk/alert-text';
import { assertPositiveInt, assertYear } from '@/lib/validation/pathParams';
import { classifyFichaCoverage, EXCHANGE_LABEL_BY_SUFFIX } from '@/lib/market/search-coverage';
import { chartFallbackCurrency, isSubunitListing, normalizeSubunitCurrency } from '@/lib/market/chart-fallback-currency';
import { alertPrimaryTicker, alertThesisHref, alertCardDestination } from '@/lib/alerts/card-destination';
import { alertCardCopy, alertCardIsPublishable, alertSourceHeadline } from '@/lib/alerts/card-copy';
import { etiquetaCanal, etiquetaEstadoEntrega } from '@/lib/alerts/delivery-labels';
import { ValidationError } from '@/lib/types/errors';
import type { TranslateFn } from '@/lib/i18n/translate';

const t: TranslateFn = ((key: string, vars?: Record<string, unknown>) =>
    vars ? `${key}(${JSON.stringify(vars)})` : key) as unknown as TranslateFn;

describe('foldSearchQuery', () => {
    it('pliega diacriticos y espacios sin inventar datos', () => {
        expect(foldSearchQuery('Telefónica')).toBe('Telefonica');
        expect(foldSearchQuery('  Íberdrola   S.A. ')).toBe('Iberdrola S.A.');
        expect(foldSearchQuery('AAPL')).toBe('AAPL');
        expect(foldSearchQuery('')).toBe('');
    });
});

describe('riskAlertText', () => {
    it('en castellano pinta el texto tal cual', () => {
        expect(riskAlertText('ASTS supera el 20 % de peso en la cartera', 'es', t)).toBe('ASTS supera el 20 % de peso en la cartera');
    });

    it('en ingles reconoce cada frase conocida y la traduce', () => {
        expect(riskAlertText('ASTS supera el 20 % de peso en la cartera', 'en', t))
            .toBe('risk.alertText.over20({"ticker":"ASTS"})');
        expect(riskAlertText('SPCX es pre-FCF y supera el 10 % de peso en la cartera', 'en', t))
            .toBe('risk.alertText.preFcfOver10({"ticker":"SPCX"})');
        expect(riskAlertText('El saldo neto de caja, convertido a EUR, es negativo', 'en', t))
            .toBe('risk.alertText.netCashNegative({"currency":"EUR"})');
        expect(riskAlertText('El saldo neto de caja, convertido a EUR, es negativo (saldo negativo en USD)', 'en', t))
            .toBe('risk.alertText.netCashNegativeIn({"currency":"EUR","detail":"USD"})');
        expect(riskAlertText('El saldo de caja en GBP es negativo', 'en', t))
            .toBe('risk.alertText.cashNegative({"currency":"GBP"})');
    });

    it('un texto que no conoce se pinta tal cual, nunca se inventa', () => {
        expect(riskAlertText('Otra cosa distinta', 'en', t)).toBe('Otra cosa distinta');
    });
});

describe('pathParams', () => {
    it('acepta enteros positivos dados como numero o cadena', () => {
        expect(assertPositiveInt(7, 'id')).toBe(7);
        expect(assertPositiveInt('42', 'id')).toBe(42);
    });

    it('rechaza cero, negativos, decimales y basura (ValidationError con campo)', () => {
        for (const bad of [0, -1, 2.5, 'abc', null, undefined, Number.NaN]) {
            expect(() => assertPositiveInt(bad, 'id')).toThrow(ValidationError);
        }
        try {
            assertPositiveInt(-3, 'fiscalYear');
            expect.unreachable();
        } catch (err) {
            expect(err).toBeInstanceOf(ValidationError);
            expect((err as ValidationError).message).toContain('fiscalYear');
        }
    });

    it('assertYear exige el rango civil por defecto y el personalizado', () => {
        expect(assertYear(2026, 'fiscalYear')).toBe(2026);
        expect(() => assertYear(1800, 'fiscalYear')).toThrow(/entre 1900 y 2200/);
        expect(() => assertYear(2300, 'fiscalYear')).toThrow(ValidationError);
        expect(assertYear(2030, 'fiscalYear', 2020, 2040)).toBe(2030);
        expect(() => assertYear(2050, 'fiscalYear', 2020, 2040)).toThrow(/entre 2020 y 2040/);
    });
});

describe('classifyFichaCoverage', () => {
    it('covered solo con cobertura local verificada; el resto es unknown', () => {
        expect(classifyFichaCoverage('SAN.MC', true)).toBe('covered');
        expect(classifyFichaCoverage('SAN.MC', false)).toBe('unknown');
        expect(classifyFichaCoverage('AAPL', false)).toBe('unknown');
    });

    it('el mapa de sufijos etiqueta bolsas conocidas', () => {
        expect(EXCHANGE_LABEL_BY_SUFFIX.MC).toBe('BME');
        expect(EXCHANGE_LABEL_BY_SUFFIX.L).toBe('LSE');
        expect(EXCHANGE_LABEL_BY_SUFFIX.T).toBe('TSE');
    });
});

describe('chartFallbackCurrency', () => {
    it('normaliza los codigos de subunidad de Yahoo', () => {
        expect(normalizeSubunitCurrency('GBp')).toBe('GBX');
        expect(normalizeSubunitCurrency('ZAc')).toBe('ZAC');
        expect(normalizeSubunitCurrency('EUR')).toBe('EUR');
        expect(normalizeSubunitCurrency(null)).toBeNull();
        expect(normalizeSubunitCurrency(undefined)).toBeNull();
    });

    it('detecta listados en subunidad por sufijo, bolsa o divisa', () => {
        expect(isSubunitListing({ ticker: 'CGEO.L' })).toBe(true);
        expect(isSubunitListing({ ticker: 'CGEO.L', currency: 'GBX' })).toBe(true);
        expect(isSubunitListing({ ticker: 'XYZ', exchange: 'LONDON' })).toBe(true);
        expect(isSubunitListing({ ticker: 'XYZ.JO' })).toBe(true);
        expect(isSubunitListing({ ticker: 'XYZ.TA' })).toBe(true);
        expect(isSubunitListing({ ticker: 'AAPL', currency: 'USD' })).toBe(false);
    });

    it('listado normal: la divisa del listado rotula las velas; discrepancia anula', () => {
        expect(chartFallbackCurrency({ ticker: 'AAPL', currency: 'USD' })).toBe('USD');
        expect(chartFallbackCurrency({ ticker: 'AAPL', currency: 'USD', candleCurrency: 'USD' })).toBe('USD');
        expect(chartFallbackCurrency({ ticker: 'AAPL', currency: 'USD', candleCurrency: 'EUR' })).toBeNull();
    });

    it('listado en subunidad: exige divisa de velas igual a la del maestro', () => {
        expect(chartFallbackCurrency({ ticker: 'CGEO.L', currency: 'GBX', candleCurrency: 'GBp' })).toBe('GBX');
        expect(chartFallbackCurrency({ ticker: 'CGEO.L', currency: 'GBX' })).toBeNull();
        expect(chartFallbackCurrency({ ticker: 'CGEO.L', currency: 'GBP', candleCurrency: 'GBP' })).toBeNull();
        expect(chartFallbackCurrency({ ticker: 'CGEO.L', currency: 'GBX', candleCurrency: 'GBP' })).toBeNull();
    });

    it('sin divisa o con codigo no ISO: null, sin fallback', () => {
        expect(chartFallbackCurrency({ ticker: 'AAPL' })).toBeNull();
        expect(chartFallbackCurrency({ ticker: 'AAPL', currency: 'US' })).toBeNull();
        expect(chartFallbackCurrency({ ticker: 'AAPL', currency: 'USDD' })).toBeNull();
    });
});

describe('alerts/card-destination', () => {
    it('el ticker principal es la primera clase de acciones', () => {
        expect(alertPrimaryTicker('LEN, LEN.B')).toBe('LEN');
        expect(alertPrimaryTicker('LEN LEN.B')).toBe('LEN');
        expect(alertPrimaryTicker('ASTS')).toBe('ASTS');
        // Solo separadores: no hay primera clase, se devuelve el valor tal cual.
        expect(alertPrimaryTicker(',')).toBe(',');
    });

    it('la ruta del aviso aterriza en la tarjeta decidible, sin coma en el ticker', () => {
        expect(alertThesisHref('LEN, LEN.B')).toBe('/research/LEN?view=fuentes#cambios');
        expect(alertThesisHref('BRK-B', 42)).toBe('/research/BRK-B?view=fuentes#thesis-alert-42');
    });

    it('destino: tarjeta decidible del aviso si hay ticker, si no la fuente externa, si no nada', () => {
        expect(alertCardDestination({ ticker: 'ASTS' })).toEqual({ href: '/research/ASTS?view=fuentes#cambios', external: false });
        expect(alertCardDestination({ id: 7, ticker: 'ASTS', sourceUrl: 'https://x.example' }))
            .toEqual({ href: '/research/ASTS?view=fuentes#thesis-alert-7', external: false });
        expect(alertCardDestination({ sourceUrl: 'https://sec.gov/x' }))
            .toEqual({ href: 'https://sec.gov/x', external: true });
        expect(alertCardDestination({})).toBeNull();
        expect(alertCardDestination({ ticker: null, sourceUrl: null })).toBeNull();
    });
});

describe('alerts/card-copy', () => {
    const base = {
        ticker: 'ASTS',
        companyName: 'AST SpaceMobile',
        title: 'Noticia sobre ASTS: Firma contrato',
        message: 'detalle',
        alert_type: 'tracked_news',
        eventDate: null,
        eventDateSource: null,
        eventForm: null,
        eventHeadline: null,
    };

    it('tracked_news: titular de la fuente desde el titulo de la alerta', () => {
        const out = alertCardCopy(base as never, t, 'es');
        expect(out.heading).toBe('AST SpaceMobile · alerts.card.kindNews');
        expect(out.summary).toBe('Firma contrato');
        expect(out.technical).toBe('Noticia sobre ASTS: Firma contrato\ndetalle');
        expect(out.dateSuffix).toBeNull();
    });

    it('tracked_news antigua sin titular: frase generica, nunca inventada', () => {
        const out = alertCardCopy({ ...base, title: 'Noticia sobre ASTS:' } as never, t, 'es');
        expect(out.summary).toBe('alerts.card.trackedNewsFallback({"company":"AST SpaceMobile"})');
    });

    it('formulario SEC valido va al kind y al summary; uno raro no', () => {
        const out = alertCardCopy({ ...base, alert_type: 'sec_filing', eventForm: '8-K' } as never, t, 'es');
        expect(out.heading).toBe('AST SpaceMobile · 8-K');
        expect(out.summary).toBe('alerts.card.formSummary({"form":"8-K","company":"AST SpaceMobile"})');
        const odd = alertCardCopy({ ...base, alert_type: 'sec_filing', eventForm: 'SC 13G' } as never, t, 'es');
        expect(odd.heading).toBe('AST SpaceMobile · alerts.card.kindAlert');
    });

    it('sin company ni ticker: el titulo propio de la alerta y resumen por tipo', () => {
        const digest = alertCardCopy({ ...base, ticker: null, companyName: null, alert_type: 'daily_digest', title: 'Resumen diario' } as never, t, 'es');
        expect(digest.heading).toBe('Resumen diario');
        expect(digest.summary).toBe('alerts.card.summaryDailyDigest');
        const briefing = alertCardCopy({ ...base, ticker: null, companyName: null, alert_type: 'session_briefing', title: 'Briefing de cierre' } as never, t, 'es');
        expect(briefing.heading).toBe('Briefing de cierre');
        expect(briefing.summary).toBe('alerts.card.summarySessionBriefing');
        const macro = alertCardCopy({ ...base, ticker: null, companyName: null, alert_type: 'macro_event', title: 'IPC' } as never, t, 'es');
        expect(macro.summary).toBe('alerts.card.summaryMacroEvent');
        const unlinked = alertCardCopy({ ...base, ticker: null, companyName: null, alert_type: 'rule', title: 'Regla' } as never, t, 'es');
        expect(unlinked.summary).toBe('alerts.card.summaryUnlinked');
    });

    it('fecha con respaldo de fuente se anade al heading; gdelt se rotula como detectada', () => {
        const withDate = alertCardCopy({ ...base, eventDate: '2026-01-15' } as never, t, 'es');
        expect(withDate.dateSuffix).toMatch(/^ · /);
        expect(withDate.heading).toContain(withDate.dateSuffix as string);
        const gdelt = alertCardCopy({ ...base, eventDate: '2026-01-15', eventDateSource: 'gdelt_first_seen' } as never, t, 'es');
        expect(gdelt.dateSuffix).toContain('alerts.card.dateDetected');
        const invalid = alertCardCopy({ ...base, eventDate: 'no-es-fecha' } as never, t, 'es');
        expect(invalid.dateSuffix).toBeNull();
    });

    it('news material sin titular: frase generica; con titular: el titular', () => {
        const noHeadline = alertCardCopy({ ...base, alert_type: 'news_material_update' } as never, t, 'es');
        expect(noHeadline.summary).toBe('alerts.card.newsNoHeadline({"company":"AST SpaceMobile"})');
        const withHeadline = alertCardCopy({ ...base, alert_type: 'news_material_update', eventHeadline: 'Lanza satelite' } as never, t, 'es');
        expect(withHeadline.summary).toBe('Lanza satelite');
    });

    it('alerta propia: mensaje corto va tal cual; rule matched usa copy dedicado', () => {
        const own = alertCardCopy({ ...base, alert_type: 'price_alert', message: 'Cruce de umbral 12,40' } as never, t, 'es');
        expect(own.summary).toBe('Cruce de umbral 12,40');
        const rule = alertCardCopy({ ...base, alert_type: 'price_alert', message: 'rule matched: observed=12.4' } as never, t, 'es');
        expect(rule.summary).toContain('alerts.card.ruleMatched');
        const fallback = alertCardCopy({ ...base, alert_type: 'price_alert', message: '' } as never, t, 'es');
        expect(fallback.summary).toContain('alerts.card.fallback');
    });

    it('uses one real headline for both producer languages, with or without a source link', () => {
        for (const title of ['Noticia sobre ASTS: Firma contrato', 'News about ASTS: Firma contrato']) {
            const alert = { alert_type: 'tracked_news', eventForm: null, eventHeadline: null, title };
            expect(alertSourceHeadline(alert)).toBe('Firma contrato');
            expect(alertCardIsPublishable({ ...alert, sourceUrl: null })).toBe(true);
            expect(alertCardIsPublishable({ ...alert, sourceUrl: 'https://example.com/news' })).toBe(true);
            expect(alertSourceHeadline({ ...alert, eventHeadline: 'Titular original' })).toBe('Titular original');
        }
    });

    it('keeps missing headlines and form summaries distinct from a source link', () => {
        for (const title of ['Noticia sobre ASTS:', 'News about ASTS:', 'News about ASTS']) {
            const alert = { alert_type: 'tracked_news', eventForm: null, eventHeadline: null, title };
            expect(alertSourceHeadline(alert)).toBeNull();
            expect(alertCardIsPublishable({ ...alert, sourceUrl: null })).toBe(false);
            expect(alertCardIsPublishable({ ...alert, sourceUrl: 'https://example.com/news' })).toBe(true);
        }
        const formAlert = { alert_type: 'tracked_news', eventForm: '8-K', title: 'News about ASTS: H', eventHeadline: 'Real headline' };
        expect(alertSourceHeadline(formAlert)).toBeNull();
        expect(alertCardIsPublishable({ ...formAlert, sourceUrl: 'https://example.com/8k' })).toBe(true);
    });
});

describe('alerts/delivery-labels', () => {
    it('canal y estado conocidos se traducen; desconocidos se muestran crudos', () => {
        const ti = ((key: string) => `es:${key}`) as never;
        expect(etiquetaCanal('email', ti)).toBe('es:alerts.deliveryLabels.channel.email');
        expect(etiquetaCanal('in_app', ti)).toBe('es:alerts.deliveryLabels.channel.inApp');
        expect(etiquetaCanal('fax', ti)).toBe('fax');
        expect(etiquetaEstadoEntrega('delivered', ti)).toBe('es:alerts.deliveryLabels.status.delivered');
        expect(etiquetaEstadoEntrega('sin registro', ti)).toBe('es:alerts.deliveryLabels.status.none');
        expect(etiquetaEstadoEntrega('weird', ti)).toBe('weird');
    });
});
