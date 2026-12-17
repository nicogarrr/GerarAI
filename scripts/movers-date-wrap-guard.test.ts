import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';

const movers = readFileSync('components/market/MoversTable.tsx', 'utf8');
const dateMarkup = movers.match(/\{row\.date \? \(\s*<div className="([^"]+)">([\s\S]*?)<\/div>/);
const classes = (value: string) => value.trim().split(/\s+/);
const mobileNoWrap = /^(?!(?:md|lg|xl|2xl):(?:!?whitespace-nowrap!?|!?whitespace-pre!?|!?text-nowrap!?|!?truncate!?)$).*(?:whitespace-nowrap|whitespace-pre(?:!|$)|text-nowrap|truncate)!?$/;

test('movers: la fecha/hora del precio puede partirse en dos lineas y no ensancha la tabla', () => {
    // Solo el precio va nowrap. Nulo, no finito o no positivo → N/D;
    // precio válido sin moneda reconocida → número plano, nunca USD por defecto.
    const price = movers.match(/<span className="whitespace-nowrap">\{([^}]+)\}<\/span>/);
    assert.equal(price?.[1], 'row.price == null || !Number.isFinite(row.price) || row.price <= 0 ? NA : isValidCurrencyCode(row.currency) ? formatPrice(row.price, row.currency) : formatNumber(row.price)');
    assert.ok(dateMarkup, 'bloque de fecha asociado al precio');
    for (const token of ['max-w-[7.5rem]', 'text-xs', 'text-gray-500']) assert.ok(classes(dateMarkup[1]).includes(token));
});

test('the mobile cards allow date and recorded time to wrap and keep the table scroll fallback', () => {
    assert.match(movers, /scroll-affordance-x overflow-x-auto \[contain:layout_paint\]/);
    assert.ok(dateMarkup, 'bloque de fecha asociado al precio');
    assert.ok(classes(dateMarkup[1]).includes('max-md:wrap-anywhere'));
    const dateClasses = [dateMarkup[1], ...Array.from(dateMarkup[2].matchAll(/className="([^"]+)"/g), match => match[1])];
    for (const className of dateClasses) {
        assert.ok(!classes(className).some(token => mobileNoWrap.test(token)), `la fecha puede envolver en móvil: ${className}`);
    }
    assert.match(movers, /className="block md:whitespace-nowrap">\{t\('movers\.table\.registered'/);
});
