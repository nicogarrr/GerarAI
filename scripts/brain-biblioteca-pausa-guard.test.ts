/**
 * Guarda A17: el pie del panel en modo Biblioteca predice fragmentos/sintesis
 * segun la cadena que de verdad sintetiza (chat), no la de analisis.
 * knowledge_chat.ask_library usa create_chat_llm_provider con task="chat";
 * con disponibilidad 'analysis' el aviso knowledgePausedNote podia prometer
 * fragmentos cuando un respaldo de chat si sintetizaba (A15/A16).
 * Ejecucion: node --experimental-strip-types --test scripts/brain-biblioteca-pausa-guard.test.ts
 */
import { describe, it } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { dirname, join } from 'node:path';

const root = join(dirname(fileURLToPath(import.meta.url)), '..');
const panel = readFileSync(join(root, 'components/brain/GlobalBrainPanel.tsx'), 'utf8');
const knowledgeChat = readFileSync(
    join(root, 'data-engine/app/services/knowledge_chat.py'),
    'utf8',
);

describe('Biblioteca en pausa: prediccion alineada con la cadena de chat', () => {
    it('el backend sintetiza Biblioteca con la cadena de chat', () => {
        assert.match(knowledgeChat, /create_chat_llm_provider\(settings\)/);
        assert.match(knowledgeChat, /task="chat"/);
    });

    it('el panel consulta disponibilidad de chat tambien en modo conocimiento', () => {
        assert.match(panel, /useAiAvailability\('chat', availabilityBlocks\)/);
        assert.doesNotMatch(panel, /useAiAvailability\(knowledge \? 'analysis'/);
    });

    it('el envio en modo conocimiento sigue sin bloquearse por disponibilidad', () => {
        // La disponibilidad solo bloquea fuera del modo conocimiento: el
        // bloqueo de proveedor lleva !isKnowledgeMode y el total lo hereda.
        assert.match(panel, /providerBlocked = !isKnowledgeMode && /);
        assert.match(panel, /availabilityBlocksSend = providerBlocked \|\| retiredSelection/);
    });
});
