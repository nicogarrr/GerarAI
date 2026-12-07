import { readFileSync } from 'node:fs';

import ts from 'typescript';
import { describe, expect, it } from 'vitest';

// Los campos de los diálogos del plan (aportación y configuración) usaban el
// <Input> compartido sin altura propia: h-10 = 40 px, por debajo de los 44 px de
// objetivo táctil a 390 px. El Input compartido no se toca (lo fija
// ProdFollowupTouchTargets); los 44 px van por className en cada sitio.
const FILES = ['components/plan/PlanContributionDialog.tsx', 'components/plan/PlanSetupDialog.tsx'];
const TOUCH = /\b(?:max-sm:)?(?:min-h-11|h-11|h-12)\b/;

function controls(file: string): Array<{ tag: string; line: number; text: string }> {
    const src = readFileSync(file, 'utf8');
    const sf = ts.createSourceFile(file, src, ts.ScriptTarget.Latest, true, ts.ScriptKind.TSX);
    const found: Array<{ tag: string; line: number; text: string }> = [];
    const visit = (node: ts.Node) => {
        if (ts.isJsxSelfClosingElement(node) || ts.isJsxOpeningElement(node)) {
            const tag = node.tagName.getText();
            if (tag === 'Input' || tag === 'select') {
                found.push({ tag, line: sf.getLineAndCharacterOfPosition(node.getStart()).line + 1, text: node.getText() });
            }
        }
        ts.forEachChild(node, visit);
    };
    visit(sf);
    return found;
}

describe('diálogos del plan: campos con objetivo táctil de 44 px', () => {
    it.each(FILES)('%s: hay campos y todos llevan min-h-11 (o h-11/h-12)', (file) => {
        const all = controls(file);
        expect(all.length).toBeGreaterThanOrEqual(4);
        const small = all.filter((c) => !TOUCH.test(c.text)).map((c) => `${file}:${c.line} <${c.tag}>`);
        expect(small).toEqual([]);
    });

    it('cuenta exacta: 9 Input + 3 select entre los dos diálogos (si cambia, revisar el test)', () => {
        const all = FILES.flatMap(controls);
        expect(all.filter((c) => c.tag === 'Input')).toHaveLength(9);
        expect(all.filter((c) => c.tag === 'select')).toHaveLength(3);
    });
});
