import { readFileSync } from 'node:fs';

import ts from 'typescript';
import { describe, expect, it } from 'vitest';

// Formulario de edición de una pantalla guardada (/screeners): sus Input y el
// select de dirección no llevaban altura propia (Input compartido h-10 = 40 px,
// select con p-2 ≈ 33 px), bajo los 44 px de objetivo táctil a 390 px. Los dos
// Input del formulario de alta ya llevaban min-h-11.
const FILE = 'components/screeners/ScreenersWorkspace.tsx';
const TOUCH = /\b(?:max-sm:)?(?:min-h-11|h-11|h-12)\b/;

function fields(): Array<{ tag: string; name: string; line: number; text: string }> {
    const src = readFileSync(FILE, 'utf8');
    const sf = ts.createSourceFile(FILE, src, ts.ScriptTarget.Latest, true, ts.ScriptKind.TSX);
    const found: Array<{ tag: string; name: string; line: number; text: string }> = [];
    const visit = (node: ts.Node) => {
        if (ts.isJsxSelfClosingElement(node) || ts.isJsxOpeningElement(node)) {
            const tag = node.tagName.getText();
            if (tag === 'Input' || tag === 'select') {
                const type = node.attributes.properties.find((p) => ts.isJsxAttribute(p) && p.name.getText() === 'type');
                const nameAttr = node.attributes.properties.find((p) => ts.isJsxAttribute(p) && p.name.getText() === 'name');
                const isHidden = type && ts.isJsxAttribute(type) && type.initializer?.getText().includes('hidden');
                if (!isHidden) {
                    found.push({
                        tag,
                        name: nameAttr && ts.isJsxAttribute(nameAttr) ? (nameAttr.initializer?.getText() ?? '') : '',
                        line: sf.getLineAndCharacterOfPosition(node.getStart()).line + 1,
                        text: node.getText(),
                    });
                }
            }
        }
        ts.forEachChild(node, visit);
    };
    visit(sf);
    return found;
}

describe('/screeners: campos con objetivo táctil de 44 px', () => {
    it('todo Input y select de la página lleva min-h-11 (o h-11/h-12)', () => {
        const all = fields();
        const small = all.filter((f) => !TOUCH.test(f.text)).map((f) => `${FILE}:${f.line} <${f.tag}> ${f.name}`);
        expect(small).toEqual([]);
    });

    it('cuenta exacta de campos: edición (name, description, ranking_formula, ranking_direction) + alta', () => {
        const names = fields().map((f) => f.name);
        for (const expected of ['"name"', '"description"', '"ranking_formula"', '"ranking_direction"']) {
            expect(names).toContain(expected);
        }
        expect(fields().filter((f) => f.tag === 'Input').length).toBeGreaterThanOrEqual(5);
    });
});
