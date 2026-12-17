import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';
import ts from 'typescript';

// /watchlist lanzaba 18 prefetches RSC al cargar (9 cabeceras de orden y la
// paginacion apuntan a /watchlist?sort=...: cada una renderiza la pagina
// entera con sus lecturas de backend y cotizacion, ttfb 1,3-2,0 s; DCL 21 s,
// load 24 s medidos el 3-dic-2026 con la VM en reposo). /research lanzaba 7
// (ttfb de hasta 5,7 s). Sin prefetch el render ocurre al pulsar.
const FILES = [
    'app/(root)/watchlist/page.tsx',
    'components/watchlist/New13fSection.tsx',
    'components/watchlist/DcaSignalsPanel.tsx',
    'components/watchlist/DcaEvaluateButton.tsx',
    'app/(root)/research/page.tsx',
];

function linkPrefetchStates(file: string, source: string): boolean[] {
    const ast = ts.createSourceFile(file, source, ts.ScriptTarget.Latest, true, ts.ScriptKind.TSX);
    const links: boolean[] = [];
    const visit = (node: ts.Node) => {
        if ((ts.isJsxOpeningElement(node) || ts.isJsxSelfClosingElement(node))
            && ts.isIdentifier(node.tagName) && node.tagName.text === 'Link') {
            // A later spread or prop can override the literal. Accept only a
            // final assignment whose value is unconditionally false.
            let disabled = false;
            for (const attr of node.attributes.properties) {
                if (ts.isJsxSpreadAttribute(attr)) disabled = false;
                else if (ts.isIdentifier(attr.name) && attr.name.text === 'prefetch') {
                    const value = attr.initializer;
                    disabled = !!value && ts.isJsxExpression(value) && value.expression?.kind === ts.SyntaxKind.FalseKeyword;
                }
            }
            links.push(disabled);
        }
        ts.forEachChild(node, visit);
    };
    visit(ast);
    return links;
}

for (const file of FILES) {
    test(`${file}: todos los <Link> van sin prefetch`, () => {
        const links = linkPrefetchStates(file, readFileSync(file, 'utf8'));
        assert.ok(links.length > 0, 'el fichero debería tener enlaces');
        assert.ok(links.every(Boolean), 'hay un Link cuyo prefetch no está desactivado');
    });
}

test('el comentario no cuenta como enlace y un segundo Link no hereda el prefetch del primero', () => {
    const synthetic = '<>{/* <Link> */}<Link prefetch={false} /><Link href="/" /><Link prefetch={false} {...props} /></>';
    assert.deepEqual(linkPrefetchStates('Synthetic.tsx', synthetic), [true, false, false]);
});
