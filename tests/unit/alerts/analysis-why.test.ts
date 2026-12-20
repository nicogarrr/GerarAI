import { describe, expect, it } from 'vitest';

import type { TriggeredAlertDelivery } from '@/lib/actions/alerts.actions';
import { alertWhyItMatters } from '@/lib/alerts/analysis-why';
import { createTranslator } from '@/lib/i18n/translate';

const t = createTranslator('es');

const alert = (over: Partial<TriggeredAlertDelivery> = {}): TriggeredAlertDelivery => ({
    id: 1,
    title: 'Alerta',
    message: 'Mensaje',
    severity: 'critical',
    status: 'open',
    alert_type: 'price_above',
    channels: ['in_app'],
    deliveries: {},
    ticker: 'ASTS',
    triggeredAt: new Date().toISOString(),
    sourceUrl: null,
    companyName: 'AST SpaceMobile',
    eventDate: null,
    eventDateSource: null,
    eventForm: null,
    createdAt: new Date().toISOString(),
    ...over,
});

describe('alertWhyItMatters', () => {
    it('crítica en cartera: severidad, peso y familia, sin inventar dirección', () => {
        const lines = alertWhyItMatters(alert({ portfolioWeightPct: 61.3 }), t, 'es');
        expect(lines[0]).toContain('Crítica');
        expect(lines[0]).toContain('61,3 %');
        expect(lines.join(' ')).toContain('cruce de precio');
        expect(lines.join(' ')).not.toContain('dirección declarada');
    });

    it('sin peso, conserva dirección adversa y fuente', () => {
        const lines = alertWhyItMatters(alert({
            alert_type: 'tracked_news',
            severity: 'high',
            impactDirection: 'negative',
            sourceUrl: 'https://example.com/noticia',
            sourceName: 'Reuters',
            eventHeadline: 'AST SpaceMobile recorta su previsión anual de ingresos',
            eventDate: new Date().toISOString(),
        }), t, 'es');
        const text = lines.join(' ');
        expect(text).toContain('No hay un peso verificable en cartera.');
        expect(text).toContain('adversa');
        expect(text).toContain('Reuters');
    });

    it.each(['es', 'en'] as const)('no deduce la posición cuando falta el peso (%s)', (locale) => {
        const translate = createTranslator(locale);
        const label = locale === 'es'
            ? 'No hay un peso verificable en cartera.'
            : 'No verified portfolio weight is available.';
        for (const weight of [undefined, 0]) {
            const [line] = alertWhyItMatters(alert({ portfolioWeightPct: weight }), translate, locale);
            expect(line).toContain('AST SpaceMobile');
            expect(line).toContain(label);
            expect(line).not.toMatch(/no est[aá] en tus posiciones|not in your positions/);
        }
    });

    it('noticia sin fuente: pendiente de contrastar, nunca panel vacío', () => {
        const lines = alertWhyItMatters(alert({
            alert_type: 'tracked_news', severity: 'medium',
        }), t, 'es');
        expect(lines.length).toBeGreaterThanOrEqual(3);
        expect(lines.join(' ')).toContain('pendiente de contrastar');
    });

    it('aviso general sin empresa también explica por qué importa', () => {
        const lines = alertWhyItMatters(alert({
            alert_type: 'daily_digest', severity: 'medium',
            ticker: null, companyName: null,
        }), t, 'es');
        expect(lines[0]).toContain('aviso general');
        expect(lines.join(' ')).toContain('qué revisar hoy');
    });
});
