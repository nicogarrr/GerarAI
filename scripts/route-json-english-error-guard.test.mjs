import assert from 'node:assert/strict';
import { readFileSync, readdirSync } from 'node:fs';
import path from 'node:path';
import test from 'node:test';

import ts from 'typescript';

// Los route handlers devuelven JSON que a veces ve el usuario tal cual (un
// enlace de descarga que responde 503 muestra el cuerpo en el navegador).
// Los mensajes de error de `app/**/route.ts` van en español.
// Excepción documentada: la ruta del epub devuelve en inglés los 404/!ok que
// reenvía del motor (decisión del dueño: no es visible, queda como está).
export const ALLOWLIST = new Set(['app/api/thesis/[ticker]/epub/route.ts']);

const ENGLISH = /\b(unavailable|failed|failure|invalid|unable|could not|cannot|not found|unauthorized|forbidden|missing|please|try again|something went wrong|went wrong|timed out|bad request|internal server|not configured|no thesis|no data|export failed|report|request)\b/i;
const KEYS = new Set(['error', 'detail', 'message']);

// Un código de una sola palabra ('unavailable') es contrato máquina, no frase al usuario.
export function isEnglishMessage(text) {
    return /\s/.test(text.trim()) && ENGLISH.test(text);
}

function walk(dir, out = []) {
    for (const entry of readdirSync(dir, { withFileTypes: true })) {
        const full = path.join(dir, entry.name);
        if (entry.isDirectory()) walk(full, out);
        else if (entry.name === 'route.ts' || entry.name === 'route.tsx') out.push(full);
    }
    return out;
}

export function findEnglishJsonErrors(file, source) {
    const sf = ts.createSourceFile(file, source, ts.ScriptTarget.Latest, true, ts.ScriptKind.TS);
    const hits = [];
    const visit = (node) => {
        if (ts.isCallExpression(node) && /^(NextResponse|Response)\.json$/.test(node.expression.getText())) {
            const arg = node.arguments[0];
            if (arg && ts.isObjectLiteralExpression(arg)) {
                for (const prop of arg.properties) {
                    if (!ts.isPropertyAssignment(prop) || !KEYS.has(prop.name.getText())) continue;
                    const init = prop.initializer;
                    if (ts.isStringLiteralLike(init) || ts.isTemplateExpression(init)) {
                        const text = ts.isStringLiteralLike(init)
                            ? init.text
                            : init.head.text + init.templateSpans.map((s) => s.literal.text).join(' ');
                        if (isEnglishMessage(text)) {
                            hits.push(`${file}:${sf.getLineAndCharacterOfPosition(init.getStart()).line + 1} ${JSON.stringify(text)}`);
                        }
                    }
                }
            }
        }
        ts.forEachChild(node, visit);
    };
    visit(sf);
    return hits;
}

test('el detector marca inglés y deja pasar español', () => {
    const src = (msg) => `NextResponse.json({ error: ${JSON.stringify(msg)} }, { status: 503 });`;
    assert.equal(findEnglishJsonErrors('x.ts', src('Report unavailable')).length, 1);
    assert.equal(findEnglishJsonErrors('x.ts', 'Response.json({ detail: `EPUB export failed (${s})` })').length, 1);
    assert.equal(findEnglishJsonErrors('x.ts', src('Informe no disponible')).length, 0);
    assert.equal(findEnglishJsonErrors('x.ts', src('Backend no configurado')).length, 0);
});

test('ningún route handler devuelve un error JSON en inglés (salvo allowlist)', () => {
    const hits = [];
    for (const file of walk('app')) {
        const rel = file.split(path.sep).join('/');
        if (ALLOWLIST.has(rel)) continue;
        hits.push(...findEnglishJsonErrors(rel, readFileSync(file, 'utf8')));
    }
    assert.deepEqual(hits, []);
});

test('la allowlist solo contiene rutas que existen y aún tienen inglés', () => {
    for (const rel of ALLOWLIST) {
        const hits = findEnglishJsonErrors(rel, readFileSync(rel, 'utf8'));
        assert.ok(hits.length > 0, `${rel} ya no tiene inglés: quítala de la allowlist`);
    }
});
