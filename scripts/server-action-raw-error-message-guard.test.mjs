/**
 * Guard: una server action no devuelve a la UI el `message` de un AppError del
 * motor tal cual. FastAPI responde muchos 4xx en inglés («No published thesis
 * for ticker», «Thesis is not publishable») y lib/research/backend-error-es.ts
 * los traduce en la frontera (backendMessageForRequest). Medido en main
 * 4aa729e2: thesis-share.actions devolvía el texto crudo al botón de compartir.
 *
 * Los usos crudos que quedan están medidos y justificados abajo. Uno nuevo
 * falla aquí: o pasa por backendMessageForRequest, o se justifica en la lista.
 */
import { readdirSync, readFileSync } from 'node:fs';
import { test } from 'node:test';
import assert from 'node:assert/strict';

const RAW = /(?:message\s*:\s*|return\s+)(?:error|err)\.message\b/;

// archivo -> motivo por el que el texto crudo es seguro (copy propio, no del motor).
const ALLOWED = {
    'knowledge-chat.actions.ts': 'ValidationError es propio de la app (copy en español)',
    'sotp.actions.ts': '422 del PUT sotp: ValueError del servicio, texto en español',
    'thesis-community.actions.ts': 'CommentError del motor: copy en español; 5xx ya es genérico',
    'username.actions.ts': 'código de cooldown propio mapeado en lib/auth/endpoint',
};

test('server actions: ningún message crudo de error sin traducir fuera de la lista', () => {
    const offenders = [];
    for (const name of readdirSync('lib/actions').filter((f) => f.endsWith('.ts') && !f.endsWith('.test.ts'))) {
        const lines = readFileSync(`lib/actions/${name}`, 'utf8').split('\n');
        lines.forEach((line, i) => {
            if (RAW.test(line) && !line.includes('backendMessage') && !(name in ALLOWED)) offenders.push(`lib/actions/${name}:${i + 1}`);
        });
    }
    assert.deepEqual(offenders, [], `message crudo sin backendMessageForRequest: ${offenders.join(', ')}`);
});

test('la lista de excepciones no tiene entradas muertas', () => {
    for (const name of Object.keys(ALLOWED)) {
        const src = readFileSync(`lib/actions/${name}`, 'utf8');
        assert.ok(src.split('\n').some((l) => RAW.test(l)), `${name} ya no devuelve message crudo: quítalo de ALLOWED`);
    }
});

test('thesis-share.actions traduce el detalle del motor', () => {
    const src = readFileSync('lib/actions/thesis-share.actions.ts', 'utf8');
    assert.match(src, /backendMessageForRequest\(detail\)/);
    assert.ok(!RAW.test(src), 'thesis-share.actions no puede devolver error.message crudo');
});
