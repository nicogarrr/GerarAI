/**
 * Guardas del enrutado de preguntas "de biblioteca" del Cerebro global al
 * RAG de doctrina (lib/brain/doctrine-route.ts + GlobalBrainPanel).
 *
 * Informe QA 5-dic, Cerebro: «qué dice la biblioteca sobre el margen de
 * seguridad» iba al chat general y respondía sin la doctrina citada.
 * Ejecución: node --experimental-strip-types --test scripts/brain-doctrine-route-guard.test.ts
 */
import { describe, it } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { dirname, join } from 'node:path';
// @ts-expect-error TS5097: la extensión explícita la exige node --experimental-strip-types.
import { isDoctrineLibraryQuestion } from '../lib/brain/doctrine-route.ts';

const root = join(dirname(fileURLToPath(import.meta.url)), '..');
const source = (p: string): string => readFileSync(join(root, p), 'utf8');

describe('isDoctrineLibraryQuestion: enruta doctrina, no lo demás', () => {
    it('la pregunta exacta del informe QA va a la biblioteca', () => {
        assert.equal(isDoctrineLibraryQuestion('¿Qué dice la biblioteca sobre el margen de seguridad?'), true);
    });

    it('enruta doctrina por autor, doctrina y términos cualificados', () => {
        assert.equal(isDoctrineLibraryQuestion('¿qué dice Buffett sobre la deuda?'), true);
        assert.equal(isDoctrineLibraryQuestion('¿Qué dice Howard Marks sobre los ciclos?'), true);
        assert.equal(isDoctrineLibraryQuestion('¿qué dice la doctrina de Fundsmith sobre la calidad?'), true);
        assert.equal(isDoctrineLibraryQuestion('resume las cartas a accionistas de Buffett sobre la liquidez'), true);
        assert.equal(isDoctrineLibraryQuestion('¿qué dicen las cartas a inversores sobre el apalancamiento?'), true);
        assert.equal(isDoctrineLibraryQuestion('cartas de gestores sobre el riesgo'), true);
        assert.equal(isDoctrineLibraryQuestion('¿Cuál es la filosofía de inversión de Numantia?'), true);
        assert.equal(isDoctrineLibraryQuestion('¿qué principios de inversión recomienda Munger?'), true);
        assert.equal(isDoctrineLibraryQuestion('¿Y Munger?'), true);
        // «margen de seguridad» solo NO es pista de doctrina: la pista es «biblioteca».
        assert.equal(isDoctrineLibraryQuestion('qué dice la biblioteca del value investing'), true);
    });

    it('no enruta palabras comunes sin término cualificado', () => {
        assert.equal(isDoctrineLibraryQuestion('una carta a mi banco'), false);
        assert.equal(isDoctrineLibraryQuestion('a principios de año cambié de fondos'), false);
        assert.equal(isDoctrineLibraryQuestion('¿qué margen de seguridad tiene esta empresa?'), false);
        assert.equal(isDoctrineLibraryQuestion('¿Cómo va mi cartera?'), false);
    });

    it('doctrina + cartera se queda en el chat general (ruta mixta)', () => {
        assert.equal(isDoctrineLibraryQuestion('¿qué dice Numantia de mi cartera?'), false);
        assert.equal(isDoctrineLibraryQuestion('¿diría Buffett algo de mis posiciones?'), false);
        assert.equal(isDoctrineLibraryQuestion('what would Buffett say about my portfolio?'), false);
    });

    it('doctrina + ticker explícito se queda en el chat general (contexto de empresa)', () => {
        assert.equal(isDoctrineLibraryQuestion('¿Qué dice Buffett sobre MSFT?'), false);
        assert.equal(isDoctrineLibraryQuestion('¿aplicaría Numantia su doctrina a SAN.MC?'), false);
        // La "A" que abre frase en castellano NO es un ticker.
        assert.equal(isDoctrineLibraryQuestion('A qué precio compra Buffett?'), true);
    });

    it('respeta el límite 3..1200 del endpoint de biblioteca', () => {
        assert.equal(isDoctrineLibraryQuestion('ok'), false);
        assert.equal(isDoctrineLibraryQuestion(''), false);
        assert.equal(isDoctrineLibraryQuestion(`biblioteca ${'x'.repeat(1200)}`), false);
        assert.equal(isDoctrineLibraryQuestion(`biblioteca ${'x'.repeat(1185)}`), true);
    });

    it('no rompe con entradas vacías o no cadena', () => {
        assert.equal(isDoctrineLibraryQuestion('   '), false);
        assert.equal(isDoctrineLibraryQuestion(null as unknown as string), false);
        assert.equal(isDoctrineLibraryQuestion(undefined as unknown as string), false);
    });
});

describe('GlobalBrainPanel enruta al RAG de doctrina', () => {
    const panel = source('components/brain/GlobalBrainPanel.tsx');

    it('importa la guarda y la aplica antes del chat general', () => {
        assert.ok(panel.includes("import { isDoctrineLibraryQuestion } from '@/lib/brain/doctrine-route';"));
        const route = panel.indexOf('isDoctrineLibraryQuestion(userMsg)');
        const chat = panel.indexOf('chatWithPortfolio(userMsg');
        assert.ok(route > -1 && chat > -1 && route < chat, 'la guarda debe ir antes de chatWithPortfolio');
    });

    it('reutiliza el mismo endpoint que el modo biblioteca, con citas', () => {
        assert.ok(panel.includes("await askLibrary(userMsg, 'library', '', 'respuesta', undefined, undefined, generation);"));
        assert.ok(panel.includes('await askLibrary(userMsg, knowledge.scope, author,'));
        assert.ok(panel.includes('askKnowledgeResult('));
    });
});

describe('las pistas siguen espejadas con el backend', () => {
    it('los términos de doctrina del backend están en la guarda del panel', () => {
        const backend = source('data-engine/app/services/chat_service.py');
        const route = source('lib/brain/doctrine-route.ts');
        for (const term of ['doctrina', 'biblioteca', 'buffett', 'munger', 'howard', 'fundsmith', 'smithson', 'numantia', 'azvalor', 'magallanes', 'value', 'accionistas', 'filosof']) {
            assert.ok(backend.toLowerCase().includes(term), `backend sin ${term}`);
            assert.ok(route.toLowerCase().includes(term), `doctrine-route.ts sin ${term}`);
        }
    });
});
