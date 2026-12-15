/**
 * Guard de rendimiento: el panel del cerebro (chat, guía y biblioteca, con
 * react-markdown ya diferido dentro) no puede viajar en el bundle inicial del
 * layout autenticado: está montado en TODAS las páginas y el panel pasa la
 * mayor parte del tiempo cerrado. El shell (gatillo, oyentes de apertura y
 * estado de la conversación) queda eager; el panel carga con next/dynamic.
 *
 * Ejecución: node --experimental-strip-types --test scripts/brain-lazy-panel-guard.test.ts
 */
import { describe, it } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';

const shell = readFileSync('components/brain/GlobalBrain.tsx', 'utf8');
const panel = readFileSync('components/brain/GlobalBrainPanel.tsx', 'utf8');

describe('cerebro: panel diferido fuera del bundle inicial', () => {
    it('el shell no importa el panel ni el chat en estático', () => {
        assert.ok(!/import\s+\{?\s*GlobalBrainPanel\s*\}?\s+from\s+'\.\/GlobalBrainPanel';/.test(shell), 'sin import estático del panel');
        assert.ok(!/chatWithPortfolio|askKnowledge|askResearchAssistantAction|TickerSearchInput/.test(shell.replace(/import type[\s\S]*?from '\.\/GlobalBrainPanel';/, '')), 'el shell no arrastra las acciones del chat');
        assert.match(shell, /dynamic\(\(\) => loadBrainPanel\(\)\.then\(\(mod\) => mod\.GlobalBrainPanel\)/);
    });

    it('el gatillo precarga el chunk antes del click y los handoffs también', () => {
        // Forma vigente: la precarga en pointerdown vive en el botón de cabecera.
        const headerButton = readFileSync('components/brain/HeaderBrainButton.tsx', 'utf8');
        assert.match(headerButton, /onPointerDown=\{\(\) => \{ void import\('\.\/GlobalBrainPanel'\); \}\}/);
        assert.match(headerButton, /onFocus=\{\(\) => \{ void import\('\.\/GlobalBrainPanel'\); \}\}/);
        // El cuerpo creció (contexto por origen); el handoff sigue precargando.
        assert.match(shell, /const openWithDetail = useCallback[\s\S]{0,1000}void loadBrainPanel\(\);/);
    });

    it('la conversación sobrevive a cerrar el panel (estado en el shell)', () => {
        assert.match(shell, /const \[messages, setMessages\] = useState<BrainMessage\[\]>/);
        assert.match(shell, /restoreConversation/);
        assert.match(shell, /serializeConversation/);
        assert.match(panel, /setMessages: React\.Dispatch<React\.SetStateAction<BrainMessage\[\]>>/);
    });

    it('los oyentes de apertura (evento, sessionStorage, slot) viven en el shell siempre montado', () => {
        assert.match(shell, /window\.addEventListener\('gerarai:open-brain'/);
        assert.match(shell, /takeBrainOpen\(userId, pathname\)/);
        assert.match(readFileSync('lib/brain/open-brain.ts', 'utf8'), /OPEN_BRAIN_PENDING_KEY/);
        assert.match(shell, /getElementById\(BRAIN_LIBRARY_CONTEXT_ID\)/);
        assert.ok(!panel.includes("addEventListener('gerarai:open-brain'"), 'el panel no duplica oyentes');
    });

    it('el fallback de carga no desplaza el layout (posición fija del panel)', () => {
        assert.match(shell, /role="status"/);
        assert.match(shell, /aria-label=\{t\('brain\.loading'\)\}/);
        const dict = JSON.parse(readFileSync('lib/i18n/messages/es/brain.json', 'utf8'));
        assert.equal(dict.loading, 'Cargando el cerebro');
        // Forma vigente: z-40 con ancho consciente del tour y safe-area.
        assert.match(shell, /fixed z-40/);
    });

    it('el panel conserva el cierre y el foco modal', () => {
        assert.match(panel, /<dialog\s/);
        assert.match(panel, /dialog\.showModal\(\)/);
        assert.match(panel, /onClick=\{closePanel\}/);
        assert.match(panel, /dialog\.addEventListener\('close', onNativeClose\)/);
        assert.ok(!panel.includes("document.body.style.overflow ="));
        assert.ok(!panel.includes("document.addEventListener('keydown'"));
        assert.ok(!panel.includes('createPortal'), 'el Cerebro ya no se incrusta en ninguna página');
    });
});
