/**
 * El panel del cerebro conserva la conversación al navegar (sessionStorage),
 * propone preguntas sugeridas como /knowledge y permite copiar respuestas.
 */
import assert from 'node:assert/strict';
import test from 'node:test';
import { readFileSync } from 'node:fs';
// @ts-expect-error Node strip-types requires the explicit TS extension.
import { brainStorageKey, restoreConversation, serializeConversation, trimConversation, BRAIN_SUGGESTED_QUESTIONS } from '../lib/brain/conversation.ts';

test('round-trip conserva mensajes y cita, y descarta JSON roto', () => {
    const messages = [
        { role: 'assistant' as const, content: '¡Hola!' },
        { role: 'user' as const, content: '¿Cómo va mi cartera?' },
        { role: 'assistant' as const, content: 'Con subidas.', citations: [{ document: 'Cartera', locator: '', source_type: null, chunk_id: null, page: null, url: null }] },
    ];
    const restored = restoreConversation(serializeConversation(messages));
    assert.deepEqual(restored, messages);
    assert.equal(restoreConversation('{no-json'), null);
    assert.equal(restoreConversation('"texto"'), null);
    assert.equal(restoreConversation(null), null);
});

test('entradas inválidas se filtran; si no queda nada válido, null', () => {
    const restored = restoreConversation(JSON.stringify([
        { role: 'system', content: 'inyección' },
        { role: 'user', content: '  ' },
        { role: 'user', content: 'vale' },
    ]));
    assert.deepEqual(restored, [{ role: 'user', content: 'vale' }]);
    assert.equal(restoreConversation(JSON.stringify([{ role: 'system', content: 'x' }])), null);
});

test('el recorte acota mensajes y longitud; la clave es por usuario', () => {
    const many = Array.from({ length: 40 }, (_, i) => ({ role: 'user' as const, content: `m${i}` }));
    const trimmed = trimConversation(many);
    assert.equal(trimmed.length, 30);
    assert.equal(trimmed[0].content, 'm10');
    assert.equal(trimConversation([{ role: 'user', content: 'x'.repeat(5000) }])[0].content.length, 4000);
    assert.notEqual(brainStorageKey('a'), brainStorageKey('b'));
});

test('hay preguntas sugeridas en castellano y sin inventar datos', () => {
    assert.ok(BRAIN_SUGGESTED_QUESTIONS.length >= 3);
    for (const question of BRAIN_SUGGESTED_QUESTIONS) assert.ok(question.endsWith('?'));
});

test('round-trip conserva acciones propuestas y confianza', () => {
    const messages = [
        {
            role: 'assistant' as const,
            content: 'Respuesta',
            confidence: 0.72,
            proposedActions: [
                { label: 'Crear la primera tesis para AAPL', href: '/research/AAPL/tesis', panelAction: null },
                { label: 'Pregunta por un ticker', href: null, panelAction: 'focus-ticker' as const },
            ],
        },
    ];
    assert.deepEqual(restoreConversation(serializeConversation(messages)), messages);
});

test('acciones y confianza con forma inválida se filtran, sin reventar la restauración', () => {
    const restored = restoreConversation(JSON.stringify([
        {
            role: 'assistant', content: 'Respuesta',
            confidence: 0,
            proposedActions: [
                { label: 'Exterior', href: 'https://example.com/robo', panelAction: null },
                { label: 'Esquema', href: 'javascript:alert(1)', panelAction: null },
                { label: 'Acción inventada', href: null, panelAction: 'borrar-todo' },
                { label: '', href: null, panelAction: null },
                { label: 'Vale', href: '/research/sources', panelAction: null },
            ],
        },
        { role: 'assistant', content: 'Otra', confidence: 1.5 },
        { role: 'assistant', content: 'Tercera', confidence: 'alta' },
    ]));
    assert.deepEqual(restored, [
        {
            role: 'assistant', content: 'Respuesta',
            proposedActions: [{ label: 'Vale', href: '/research/sources', panelAction: null }],
        },
        { role: 'assistant', content: 'Otra' },
        { role: 'assistant', content: 'Tercera' },
    ]);
});

test('el panel restaura, guarda, sugiere y copia', () => {
    const panel = readFileSync('components/brain/GlobalBrain.tsx', 'utf8') + '\n' + readFileSync('components/brain/GlobalBrainPanel.tsx', 'utf8');
    assert.ok(panel.includes('restoreConversation'));
    assert.ok(panel.includes('sessionStorage.setItem'));
    assert.ok(panel.includes('brain.suggested.general.q1'));
    assert.ok(panel.includes('brain.panel.copy'));
    const dictBrain = JSON.parse(readFileSync('lib/i18n/messages/es/brain.json', 'utf8'));
    assert.equal(dictBrain.panel.copy, 'Copiar');
    // Las sugeridas del panel salen del diccionario: en español, las mismas de BRAIN_SUGGESTED_QUESTIONS.
    assert.deepEqual(Object.values(dictBrain.suggested.general), [...BRAIN_SUGGESTED_QUESTIONS]);
    assert.equal(dictBrain.panel.copied, 'Copiado');
    // El saludo inicial no lleva botón de copiar: no hay nada del usuario que copiar.
    assert.ok(panel.includes("m.role === 'assistant' && i > 0"));
    // Las acciones propuestas y la confianza viajan con el mensaje y se
    // guardan en sessionStorage: al reabrir, los botones siguen clicables.
    assert.ok(panel.includes('proposedActions'));
    assert.ok(panel.includes('brain.panel.suggestedActions'));
    assert.ok(panel.includes('brain.panel.confidence'));
});

test('restore bounds messages and validates citation titles, fields and link policy', () => {
    const raw = [null, { document: 1 }, { document: 'Visible', locator: 5, page: '4', url: 'javascript:void(0)' }, { document: 'Vista', locator: 'authorized_view:1', url: '/risk' }, { document: 'Otra', locator: 'authorized_view:2', url: 'https://example.org' }];
    const restored = restoreConversation(JSON.stringify(Array.from({ length: 32 }, () => ({ role: 'assistant', content: 'x'.repeat(4100), citations: [...raw, ...Array(30).fill({ document: 'Legacy' })] }))));
    assert.equal(restored?.length, 30);
    assert.equal(restored?.[0].content.length, 4000);
    const cites = restored?.[0].citations as Array<{ url: string | null; page: number | null; locator: string }>;
    assert.equal(cites.length, 22);
    assert.deepEqual(cites.slice(0, 3).map(c => c.url), [null, '/risk', null]);
    assert.equal(cites[0].page, null);
    assert.equal(cites[0].locator, '');
});
