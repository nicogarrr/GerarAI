import { test } from 'node:test';
import assert from 'node:assert/strict';
// @ts-expect-error Node strip-types requires explicit extension.
import { citationKindLabelFor, isInternalSourcePath, toPortfolioChatCitations } from '../lib/chat/citations.ts';
// @ts-expect-error Node strip-types requires explicit extension.
import { createTranslator } from '../lib/i18n/translate.ts';

const es = createTranslator('es');
test('preserves backend URL, page and locator; internal source has no invented URL', () => {
    const result = toPortfolioChatCitations([
        { type: 'document_chunk', id: 8, title: 'Informe anual de prueba', page_number: 12, url: 'https://example.org/report.pdf' },
        { type: 'financial_fact', id: 9, title: 'Ingresos 2025' },
    ]);
    assert.equal(result[0]?.url, 'https://example.org/report.pdf');
    assert.equal(result[0]?.page, 12);
    assert.equal(result[0]?.locator, 'document_chunk:8');
    assert.equal(result[1]?.url, null);
    assert.equal(result[1]?.locator, 'financial_fact:9');
});
test('no sources stays empty; unsafe URLs never become links', () => {
    assert.deepEqual(toPortfolioChatCitations([]), []);
    for (const url of ['javascript:alert(1)', 'data:text/html,bad', 'file:///etc/passwd', 'https://user:pass@example.org', 'nvidia.com/fake']) {
        assert.equal(toPortfolioChatCitations([{type: 'document_chunk', id: 1, title: 'Fixture', url}])[0]?.url, null);
    }
});

test('brain action and UI pass citations through', async () => {
    const { readFileSync } = await import('node:fs');
    const action = readFileSync(new URL('../lib/actions/brain.actions.ts', import.meta.url), 'utf8');
    const ui = readFileSync(new URL('../components/brain/GlobalBrain.tsx', import.meta.url), 'utf8') + readFileSync(new URL('../components/brain/GlobalBrainPanel.tsx', import.meta.url), 'utf8');
    assert.match(action, /citations: toPortfolioChatCitations\(response.sources\)/);
    assert.match(ui, /citations: sanitizePortfolioChatCitations\(result\.citations\)/);
    assert.match(ui, /sourceRefs=\{sourceIndex.byMessage\[i\]\}/);
    assert.match(ui, /<BrainSources citations=\{sourceIndex.entries\} entryIds=\{sourceIndex.ids\}/);
    assert.match(ui, /href=\{`#\$\{source.id\}`\}/);
});

test('chatWithCompany dead code stays removed', async () => {
    const { existsSync } = await import('node:fs');
    assert.equal(existsSync(new URL('../lib/actions/chat.actions.ts', import.meta.url)), false);
});

test('Cerebro enlaza datos propios solo a rutas internas conocidas', () => {
    for (const url of ['/portfolio', '/research/AAPL?view=financials', '/research/MSFT?view=thesis', '/research/AAPL?view=noticias', '/research/AAPL?view=seguimiento', '/knowledge?document=7']) {
        assert.equal(toPortfolioChatCitations([{ type: 'market_price', id: 1, title: 'Dato', url }])[0]?.url, url);
    }
    for (const url of ['//evil.example', '/api/admin', '/research/AAPL?view=news', '/research/AAPL?view=financials&redirect=https://evil.example', '/knowledge?document=abc']) {
        assert.equal(toPortfolioChatCitations([{ type: 'market_price', id: 1, title: 'Dato', url }])[0]?.url, null);
    }
});

test('authorized view citations keep only canonical internal links', () => {
    for (const url of ['/portfolio', '/risk', '/portfolio/intelligence?years=1', '/portfolio/intelligence?years=20', '/research/AAPL', '/research/AAPL?view=tesis', '/research/BRK.B?view=finanzas', '/research/RDS-A?view=fuentes', '/research/AAPL?view=valoracion', '/research/AAPL?view=seguimiento']) {
        assert.equal(toPortfolioChatCitations([{ type: 'authorized_view', id: url, title: 'GerarAI', url }])[0]?.url, url);
    }
    for (const url of [
        '/risk?x=1', '/risk#x', '/risk/', '/risk\n', '//evil.example/risk', 'https://evil.example/risk',
        '/portfolio/intelligence?years=0', '/portfolio/intelligence?years=21', '/portfolio/intelligence?years=01',
        '/portfolio/intelligence?years=1e1', '/portfolio/intelligence?years=1&years=2', '/portfolio/intelligence?years=%31',
        '/research/AAPL?view=tesis&view=finanzas', '/research/AA%2FPL?view=finanzas', '/research/AAPL/foo?view=tesis',
        '/research/aapl?view=tesis', '/research/NEWS?view=fuentes', '/research/MOAT-RANKING?view=finanzas',
        '/research/..?view=tesis', '/research/AAPL?view=fuentes#fragment', '/research/NEWS', '/research/AAPL?view=resumen',
        '/research/AAPL?view=thesis', '/research/AAPL?view=financials', '/research/AAPL?view=noticias', '/knowledge?document=7',
    ]) {
        assert.equal(toPortfolioChatCitations([{ type: 'authorized_view', id: url, title: 'GerarAI', url }])[0]?.url, null, url);
    }
});

test('authorized-view allowlist does not change legacy destinations', () => {
    for (const url of ['/research/AAPL?view=financials', '/research/AAPL?view=thesis', '/research/AAPL?view=noticias', '/knowledge?document=7']) {
        assert.equal(isInternalSourcePath(url), true, url);
        assert.equal(toPortfolioChatCitations([{ type: 'financial_fact', id: url, title: 'Legacy', url }])[0]?.url, url);
    }
});

test('panel Cerebro usa modal nativo sin mutar el scroll del body', async () => {
    const { readFileSync } = await import('node:fs');
    const ui = readFileSync('components/brain/GlobalBrain.tsx', 'utf8') + readFileSync('components/brain/GlobalBrainPanel.tsx', 'utf8');
    assert.ok(ui.includes('<dialog'));
    assert.ok(ui.includes('dialog.showModal()'));
    assert.ok(!ui.includes('document.body.style.overflow ='));
});

test('Cerebro no repite la misma fuente ni la etiqueta de tipo si el título ya la dice', () => {
    const result = toPortfolioChatCitations([
        { type: 'position', id: 7, title: 'Posición GOOGL', url: '/portfolio' },
        { type: 'position', id: 7, title: 'Posición GOOGL', url: '/portfolio' },
    ] as never);
    assert.equal(result.length, 1);
    assert.equal(citationKindLabelFor(result[0], es), null);
    assert.equal(citationKindLabelFor({ locator: 'position:9', document: 'GOOGL' }, es), 'Posición');
});

test('B5: el mismo documento citado por varios fragmentos no se repite en Fuentes', () => {
    const result = toPortfolioChatCitations([
        { type: 'knowledge_chunk', id: 31, knowledge_document_id: 7, title: 'Numantia Patrimonio - Carta 2021', page_number: 4 },
        { type: 'knowledge_chunk', id: 32, knowledge_document_id: 7, title: 'Numantia Patrimonio - Carta 2021', page_number: 4 },
        { type: 'knowledge_chunk', id: 33, knowledge_document_id: 7, title: 'Numantia Patrimonio - Carta 2021', page_number: 9 },
    ]);
    assert.equal(result.length, 2);
    assert.deepEqual(result.map((c) => c.page), [4, 9]);
});

test('Fuentes conserva documentos distintos con el mismo título y página', () => {
    const result = toPortfolioChatCitations([
        { type: 'document_chunk', id: 101, document_id: 10, title: 'Informe anual', page_number: 4 },
        { type: 'document_chunk', id: 102, document_id: 20, title: 'Informe anual', page_number: 4 },
        { type: 'document_chunk', id: 103, document_id: 10, title: 'Informe anual', page_number: 4 },
    ]);
    assert.deepEqual(result.map((c) => c.locator), ['document_chunk:101', 'document_chunk:102']);
});

test('Fuentes distingue documentos de biblioteca y URLs cuando no hay ID documental', () => {
    const result = toPortfolioChatCitations([
        { type: 'rag_chunk', id: 'a', knowledge_document_id: 10, title: 'Carta', page_number: 1 },
        { type: 'rag_chunk', id: 'b', knowledge_document_id: 20, title: 'Carta', page_number: 1 },
        { type: 'rag_chunk', id: 'c', knowledge_document_id: 10, title: 'Carta', page_number: 1 },
        { type: 'knowledge_chunk', id: 1, title: 'Carta', page_number: 1, url: 'https://example.org/2024.pdf' },
        { type: 'knowledge_chunk', id: 2, title: 'Carta', page_number: 1, url: 'https://example.org/2025.pdf' },
        { type: 'knowledge_chunk', id: 3, title: 'Carta', page_number: 1, url: 'https://example.org/2024.pdf' },
    ]);
    assert.deepEqual(result.map((c) => c.locator), ['rag_chunk:a', 'rag_chunk:b', 'knowledge_chunk:1', 'knowledge_chunk:2']);
});

 test('Fuentes sin ID documental ni URL no deduce equivalencia por el título', () => {
    const result = toPortfolioChatCitations([
        { type: 'document_chunk', id: 401, title: 'Informe anual', page_number: 4 },
        { type: 'document_chunk', id: 402, title: 'Informe anual', page_number: 4 },
    ]);
    assert.equal(result.length, 2);
});

test('Strategy Lab cites distinct verdicts and only links its exact internal route', () => {
    const source = { type: 'strategy_lab_verdict', id: 17, title: 'Veredicto Lab mom-12-1', url: '/propicks/estrategias' };
    const [first, second] = toPortfolioChatCitations([source, { ...source, id: 18 }]);
    assert.equal(first?.source_type, 'strategy_lab_verdict');
    assert.equal(first?.url, '/propicks/estrategias');
    assert.equal(first?.locator, 'strategy_lab_verdict:17');
    assert.equal(second?.locator, 'strategy_lab_verdict:18');
    assert.equal(citationKindLabelFor(first, es), 'Laboratorio de estrategias');
    for (const url of ['/propicks/estrategias/', '/propicks/estrategias?tab=veredicto', '/propicks/estrategias#panel']) {
        assert.equal(isInternalSourcePath(url), false);
    }
});
