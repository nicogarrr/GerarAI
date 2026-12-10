import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';

const page = readFileSync('app/(root)/research/sources/page.tsx', 'utf8');
// Los tiers viven en el catálogo compartido (lo usa también la búsqueda
// universal); los tipos de documento siguen curados en la página porque los
// selects de subida solo ofrecen tipos elegibles por el usuario.
const display = readFileSync('lib/research/source-display.ts', 'utf8');

// Catálogo del backend: tipos de documento (ingesta SEC/ESEF/CNMV, subidas,
// URLs, seeds, FMP, transcripts) y tiers de source_hierarchy_service.py.
const BACKEND_SOURCE_TYPES = [
    'sec', 'esef', 'cnmv', 'url', 'manual_upload', 'upload', 'manual',
    'seed', 'fmp', 'fmp_profile', 'manual_transcript', 'filing',
    'company_ir', 'transcript',
];
const BACKEND_TIERS = [
    'tier_1_regulatory', 'tier_2_company', 'tier_3_transcript',
    'tier_4_reputable_media', 'tier_5_data_provider', 'tier_6_bootstrap',
    'tier_7_user_input', 'tier_unknown', 'primary', 'secondary',
];

test('F323: tipo y nivel de fuente se pintan con etiqueta en espanol', () => {
    assert.match(page, /\{sourceTypeLabel\(document\.source_type, t\)\}/);
    assert.match(page, /\{sourceTierDisplay\(document\.source_tier, t\)\}/);
    assert.doesNotMatch(page, /\{document\.source_type\}<\/td>/);
    assert.doesNotMatch(page, /\{document\.source_tier\}<\/td>/);
});

test('F323: los mapas cubren el catalogo del backend', () => {
    // Los textos viven en researchShared.sourceLabels.* (es/en); los mapas
    // enum -> clave en source-label-keys.ts. La pagina conserva sus tipos
    // curados (selects de subida) con fallback al display compartido.
    const keys = readFileSync('lib/research/source-label-keys.ts', 'utf8');
    for (const key of BACKEND_SOURCE_TYPES) {
        assert.match(keys, new RegExp(`${key}: 'researchShared\.sourceLabels\.source\.`), `falta source_type ${key}`);
    }
    for (const key of BACKEND_TIERS) {
        assert.match(keys, new RegExp(`${key}: 'researchShared\.sourceLabels\.tier\.`), `falta tier ${key}`);
    }
    assert.match(page, /SOURCE_TYPE_LABELS\[value\] \?\? sourceDisplay\(value, t\)/);
    assert.match(page, /sourceTierDisplay\(document\.source_tier, t\)/);
    assert.match(display, /labelFor\(SOURCE_TIER_KEY_LABELS, value, t\)/);
    assert.match(display, /: value\.replaceAll/);
    const es = JSON.parse(readFileSync('lib/i18n/messages/es/researchShared.json', 'utf8'));
    const en = JSON.parse(readFileSync('lib/i18n/messages/en/researchShared.json', 'utf8'));
    assert.deepEqual(Object.keys(en.sourceLabels.tier), Object.keys(es.sourceLabels.tier));
    assert.equal(es.sourceLabels.tier.tier1Regulatory, 'Regulador (T1)');
    assert.equal(en.sourceLabels.tier.tier1Regulatory, 'Regulator (T1)');
    assert.equal(en.sourceLabels.tier.tierUnknown, 'Unknown source');
});
