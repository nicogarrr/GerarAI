import { describe, it } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import ts from 'typescript';
// @ts-expect-error TS5097: Node strip-types needs the explicit extension.
import { reconcileHeaderMetrics } from '../lib/market/header-metrics.ts';

/**
 * Cabecera de precio: si la cotización tarda (>4 s) o no llega, cae al último
 * cierre de las velas del gráfico, rotulado con su fecha; y el logo nunca
 * deja un hueco (iniciales mientras carga y recuperación de errores previos
 * a la hidratación).
 */
const header = readFileSync('components/research/CompanyHeaderQuote.tsx', 'utf8');
const logo = readFileSync('components/calendar/CompanyLogo.tsx', 'utf8');

describe('cabecera de precio con fallback al cierre del gráfico', () => {
    it('espera 4 s y usa solo datos de las velas (sin inventar métricas)', () => {
        assert.match(header, /setTimeout\(\(\) => setSlow\(true\), 4000\)/);
        assert.match(header, /const last = cleanHeaderHistory\(snapshot\.history\)\.at\(-1\) \?\? null/);
        assert.match(header, /const fallbackPrice = last\?\.close \?\? null/);
        // Textos en research.headerQuote.* (es y en); la cabecera los pide por clave.
        const es = JSON.parse(readFileSync('lib/i18n/messages/es/research.json', 'utf8')).headerQuote;
        assert.equal(es.chartClose, 'Último cierre del gráfico');
        assert.equal(es.liveUnavailable, 'Cotización en vivo no disponible ahora');
        assert.match(header, /research\.headerQuote\.chartClose/);
        assert.match(header, /research\.headerQuote\.liveUnavailable/);
        assert.match(header, /quote: quote && !useFallback \? \{/);
        assert.match(header, /history: snapshot\.history,\s*chartCurrency: fallbackCurrency,/);
        assert.match(header, /\['Apertura', metrics\.open\]/);
    });
    it('subunidades (GBX): fallback solo con la divisa del listado ya en subunidad, y rotula la vela parcial', () => {
        assert.match(header, /chartFallbackCurrency\(/);
        assert.match(header, /GBX/);
        assert.match(header, /isValidCurrencyCode\(fallbackCurrency\)/);
        assert.equal(JSON.parse(readFileSync('lib/i18n/messages/es/research.json', 'utf8')).headerQuote.chartLastCandle, 'Última vela del gráfico (puede ser parcial)');
        assert.match(header, /research\.headerQuote\.chartLastCandle/);
        assert.match(header, /lastIsClose/);
    });
    it('la rama de cotización real sigue exigiendo metadata y fecha de cierre anterior', () => {
        const source = ts.createSourceFile('CompanyHeaderQuote.tsx', header, ts.ScriptTarget.Latest, true, ts.ScriptKind.TSX);
        const findCall = (node: ts.Node): ts.CallExpression | undefined => {
            if (ts.isCallExpression(node) && ts.isIdentifier(node.expression) && node.expression.text === 'reconcileHeaderMetrics') return node;
            return ts.forEachChild(node, findCall);
        };
        const call = findCall(source);
        const input = call?.arguments[0];
        assert.ok(input && ts.isObjectLiteralExpression(input));
        const quote = input.properties.find((node): node is ts.PropertyAssignment => ts.isPropertyAssignment(node) && node.name.getText(source) === 'quote');
        assert.ok(quote && ts.isConditionalExpression(quote.initializer) && ts.isObjectLiteralExpression(quote.initializer.whenTrue));
        const fields = Object.fromEntries(quote.initializer.whenTrue.properties.flatMap((node) => {
            if (!ts.isPropertyAssignment(node) || !ts.isPropertyAccessExpression(node.initializer) || node.initializer.expression.getText(source) !== 'quote') return [];
            return [[node.name.getText(source), node.initializer.name.text]];
        }));
        const expected = {
            open: 'open', high: 'high', low: 'low', previousClose: 'previous_close',
            metricsSession: 'metrics_session', metricsTimestamp: 'metrics_timestamp',
            previousCloseDate: 'previous_close_date', previousCloseTimestamp: 'previous_close_timestamp',
        };
        for (const [field, backendField] of Object.entries(expected)) {
            assert.equal(fields[field], backendField, `el componente conserva ${backendField} al reconciliar`);
        }
        const examples = [
            { metrics_session: '2026-12-16', previous_close_date: '2026-12-15' },
            { metrics_timestamp: 1765916400, previous_close_timestamp: 1765833600 },
            {},
        ] as const;
        for (const [index, dates] of examples.entries()) {
            const raw: Record<string, string | number | null> = { open: 110, high: 113, low: 109, previous_close: 101, ...dates };
            const mapped = Object.fromEntries(Object.entries(expected).map(([field]) => [field, raw[fields[field]] ?? null]));
            const result = reconcileHeaderMetrics({ quote: { ...mapped, currency: 'USD' }, chartCurrency: null, history: [] });
            assert.equal(result.source, index === 2 ? 'none' : 'quote');
            assert.equal(result.open, index === 2 ? null : 110);
            assert.equal(result.previousClose, index === 2 ? null : 101);
        }
    });
    it('la cotización real sustituye al fallback cuando llega', () => {
        assert.match(header, /const useFallback = !showPrice && /);
    });
});

describe('logo de la cabecera', () => {
    it('muestra iniciales mientras carga y recupera errores previos a hidratar', () => {
        assert.match(logo, /el\.complete/);
        assert.match(logo, /naturalWidth === 0/); // misma comprobación, rama de fallo
        assert.match(logo, /loading \?/); // iniciales mientras carga (estado derivado)
        assert.ok(!logo.includes('loading="lazy"'), 'lazy dejaba la imagen sin pedir en un hueco vacío');
    });
});
