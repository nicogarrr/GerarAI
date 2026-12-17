/**
 * Guardia de coherencia Resumen↔Valoración / TIR / método (auditoría
 * BRK.B/ASTS): la vista Valoración reconcilia el valor justo canónico
 * cuando la corrida del motor está bloqueada o no es publicable, la TIR
 * declara entrada/terminal y el método pre-revenue no se rotula «sin
 * ingresos» ni DCF por defecto. Corre con node, sin vitest:
 * node scripts/valuation-coherence-guard.test.ts
 */
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';

const read = (path: string) => readFileSync(new URL(`../${path}`, import.meta.url), 'utf8');
const page = read('app/(root)/research/[ticker]/page.tsx');
const view = page.slice(page.indexOf('async function ValuationView'), page.indexOf('async function MarketOpportunityView'));
const banner = read('components/research/ValuationCanonicalBanner.tsx');
assert.ok(banner.includes('data-testid="valuation-canonical-fair-value"'), 'banner canónico renderiza un bloque identificable');
assert.match(view, /if \(!valuation\) \{\s*(?:\/\/[^\n]*\n\s*)*const canonical = await getCanonicalFairValue\(ticker\);[\s\S]*?<ValuationCanonicalBanner canonical=\{canonical\}/, 'sin corrida usa la lectura canónica');
assert.match(view, /const canonicalBanner = async \(\) => \{\s*const canonical = await getCanonicalFairValue\(ticker\);[\s\S]*?return <ValuationCanonicalBanner canonical=\{canonical\}/, 'el helper usa la lectura canónica y renderiza el banner real');
assert.match(view, /if \(blocked\) \{\s*const banner = await canonicalBanner\(\);\s*return banner \? <div[^>]*>\{banner\}\{blocked\}/, 'motor bloqueado muestra reconciliación antes del motivo');
assert.match(view, /if \(notPublishable\) \{\s*const banner = await canonicalBanner\(\);[\s\S]*?\{banner\}/, 'motor no publicable conserva la reconciliación');
assert.match(view, /const showCanonicalBanner = canonicalBannerNeeded\(\{[\s\S]*?\{showCanonicalBanner && canonical \? \(\s*<ValuationCanonicalBanner/, 'motor publicable solo muestra reconciliación cuando corresponde');

const es = JSON.parse(read('lib/i18n/messages/es/research.json'));
const en = JSON.parse(read('lib/i18n/messages/en/research.json'));
assert.ok(!es.whatToBelieve.engines.preRevenue.includes('empresa sin ingresos'));
assert.ok(!en.whatToBelieve.engines.preRevenue.startsWith('pre-revenue scenarios'));
assert.ok(!es.blockedValuation.negativeFcf.includes('modelo DCF'));
assert.ok(!en.blockedValuation.negativeFcf.includes('DCF model'));
assert.ok(es.shareholderIrr.irr10.includes('{entry}') && es.shareholderIrr.irr10.includes('{terminal}'));
assert.ok(en.shareholderIrr.irr10.includes('{entry}') && en.shareholderIrr.irr10.includes('{terminal}'));

const panel = read('components/research/ShareholderIrrPanel.tsx');
assert.ok(panel.includes('hasIrrBasis'), 'TIR huérfana sin entrada/terminal se declara N/D');

console.log('valuation-coherence-guard: ok');
