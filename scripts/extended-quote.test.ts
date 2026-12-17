import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';
// @ts-expect-error explicit extension required by node strip-types.
import { e2eExtendedQuoteFixture } from '../lib/e2e-extended-quote-fixture.ts';
// @ts-expect-error explicit extension required by node strip-types.
import { isE2EMarketFixtureEnabled } from '../lib/e2e-market-fixture.ts';
// @ts-expect-error explicit extension required by node strip-types.
import { extendedQuoteLabel, quoteObservationLabel } from '../lib/market/extended-quote.ts';
const base = { source: 'Yahoo Finance (no oficial), retraso posible', ticker: 'MSFT', status: 'available' as const, session: 'post' as const, price_session: 'post' as const, price: 103, timestamp: 1791497100, trading_date: '2026-10-08', fetched_at: 1791497100 };
test('Madrid timestamps include calendar day and zone across midnight and DST', () => {
    assert.equal(extendedQuoteLabel(base), 'Post-cierre · 9 oct, 00:05 CEST');
    assert.equal(extendedQuoteLabel({ ...base, session: 'pre', price_session: 'pre' }), 'Premercado · 9 oct, 00:05 CEST');
    assert.equal(extendedQuoteLabel({ ...base, session: 'regular', price_session: 'regular' }), 'Mercado abierto · 9 oct, 00:05 CEST');
    assert.equal(extendedQuoteLabel({ ...base, session: 'cerrado' }), 'Último post-cierre · 9 oct, 00:05 CEST');
    assert.match(extendedQuoteLabel({ ...base, status: 'retrasado' }), /Retrasado$/);
    assert.equal(extendedQuoteLabel({ ...base, timestamp: 1798761600 }), 'Post-cierre · 1 ene, 01:00 CET');
});
test('derived metrics inherit the selected quote session, but never an unproved one', () => {
    assert.equal(quoteObservationLabel(base, 'es'), 'Post-cierre · 9 oct, 00:05 CEST');
    assert.equal(quoteObservationLabel(base, 'en'), extendedQuoteLabel(base, 'en'));
    assert.match(quoteObservationLabel({ ...base, status: 'retrasado' }, 'en') ?? '', /Delayed$/);
    for (const q of [null, { ...base, timestamp: null }, { ...base, price_session: null }, { ...base, source: '' }]) {
        assert.equal(quoteObservationLabel(q, 'es'), null);
        assert.equal(quoteObservationLabel(q, 'en'), null);
    }
});
test('no timestamp, price, or provider means N/D', () => {
    for (const q of [null, { ...base, timestamp: null }, { ...base, price: null }, { ...base, status: 'unavailable' as const }]) {
        assert.equal(extendedQuoteLabel(q), 'N/D');
    }
});
test('visible-only 60s refresh; transient errors keep the dated price, explicit unavailable clears it', () => {
    const ui = readFileSync('components/research/CompanyHeaderQuote.tsx', 'utf8');
    assert.match(ui, /document.visibilityState !== 'visible'/);
    // 60 s en sesión activa (antes 5 min): hora de premercado antigua en
    // pantalla con caché backend de 60 s (ficha ASTS/BRK.B, 17-dic-2026).
    assert.match(ui, /setInterval\([\s\S]*60_000\)/);
    // Un error transitorio no borra el precio fechado (su hora va en la
    // etiqueta); solo la respuesta válida manda, incluido unavailable.
    assert.match(ui, /if \(value\) setQuote\(headerQuoteOrNull\(value\)\)/);
    assert.doesNotMatch(ui, /setQuote\(null\); \/\/ No stale-on-error/);
    assert.match(ui, /const metrics = reconcileHeaderMetrics\(\{[\s\S]*?previousCloseDate: quote\.previous_close_date,\s*previousCloseTimestamp: quote\.previous_close_timestamp,/);
    assert.doesNotMatch(ui, /snapshot.quote|Precio de fecha desconocida/);
    assert.match(ui, /quoteSymbolFor/);
});

test('price_session prevents last regular point becoming premarket or post becoming regular close', () => {
    assert.equal(extendedQuoteLabel({ ...base, session: 'pre', price_session: 'regular' }), 'Último precio regular · 9 oct, 00:05 CEST');
    assert.equal(extendedQuoteLabel({ ...base, session: 'cerrado', price_session: 'regular', regular_close_timestamp: base.timestamp }), 'Cierre · 9 oct, 00:05 CEST');
    assert.equal(extendedQuoteLabel({ ...base, price_session: null }), 'N/D');
});

test('extended quote proxy uses the same strict E2E gate and never calls Yahoo for its fixture', () => {
    const proxy = readFileSync('app/api/companies/[ticker]/extended-quote/route.ts', 'utf8');
    assert.match(proxy, /await requireAuthenticatedUser\(\)/);
    assert.match(proxy, /isE2EMarketFixtureEnabled\(process\.env, ticker\)/);
    assert.match(proxy, /return Response.json\(e2eExtendedQuoteFixture\(ticker\)/);
    assert.ok(proxy.indexOf('isE2EMarketFixtureEnabled(process.env, ticker)') < proxy.indexOf('await researchRequest'));
    assert.doesNotMatch(proxy, /E2E_AUTH_BYPASS ===/);
});

test('extended fixture is dated and the test gate stays fail-closed', () => {
    const env = { APP_ENV: 'test', E2E_AUTH_BYPASS: '1', NODE_ENV: 'development' };
    assert.equal(isE2EMarketFixtureEnabled(env, 'MSFT'), true);
    for (const bad of [{ ...env, APP_ENV: 'production' }, { ...env, NODE_ENV: 'production' }, { ...env, E2E_AUTH_BYPASS: '0' }, {}]) {
        assert.equal(isE2EMarketFixtureEnabled(bad, 'MSFT'), false);
    }
    assert.equal(isE2EMarketFixtureEnabled(env, 'AAPL'), false);
    const quote = e2eExtendedQuoteFixture('MSFT');
    assert.equal(quote.price, 336.56);
    assert.equal(quote.source, 'Fixture local');
    assert.equal(extendedQuoteLabel(quote), 'Mercado abierto · 9 sept, 17:00 CEST');
    assert.equal(quote.previous_close_timestamp, null);
});

test('date-only closes never claim the daily opening timestamp as a closing hour', async () => {
    // @ts-expect-error explicit extension required by node strip-types.
    const { quoteSessionDate } = await import('../lib/market/extended-quote.ts');
    assert.equal(quoteSessionDate('2026-10-15'), '15 oct 2026');
    assert.equal(quoteSessionDate(null), 'N/D');
    const ui = readFileSync('components/research/CompanyHeaderQuote.tsx', 'utf8');
    // «Cierre regular» salió de la cabecera con «Más detalle» (Nico, 30-oct-2026).
    assert.match(ui, /metrics\.previousFromQuote && quote\?\.previous_close_timestamp \? <dd[^>]*>\{`\$\{quoteDate\(quote\.previous_close_timestamp, locale\)\} · \$\{quoteTime\(quote\.previous_close_timestamp, locale\)\}`\}<\/dd>/);
    assert.match(ui, /metrics\.previousDate \? <dd[^>]*>\{quoteSessionDate\(metrics\.previousDate, locale\)\}<\/dd> : null/);
});

test('post-close date and clock use the same timezone even if payload session date differs', () => {
    const timestamp = Date.parse('2026-10-16T23:59:00Z') / 1000;
    assert.equal(extendedQuoteLabel({ ...base, timestamp, session: 'cerrado', trading_date: '2026-10-17' }), 'Último post-cierre · 17 oct, 01:59 CEST');
});

test('labels follow the chosen language (English)', async () => {
    // @ts-expect-error explicit extension required by node strip-types.
    const { quoteSessionDate, quoteDate, quoteTime } = await import('../lib/market/extended-quote.ts');
    assert.equal(extendedQuoteLabel(base, 'en'), 'After hours · 9 Oct, 00:05 CEST');
    assert.equal(extendedQuoteLabel({ ...base, session: 'pre', price_session: 'pre' }, 'en'), 'Pre-market · 9 Oct, 00:05 CEST');
    assert.equal(extendedQuoteLabel({ ...base, session: 'regular', price_session: 'regular', status: 'retrasado' }, 'en'), 'Market open · 9 Oct, 00:05 CEST · Delayed');
    assert.equal(extendedQuoteLabel(null, 'en'), 'N/A');
    assert.equal(quoteSessionDate('2026-10-15', 'en'), '15 Oct 2026');
    assert.equal(quoteTime(null, 'en'), 'N/A');
    assert.equal(quoteDate(null, 'en'), 'N/A');
});
