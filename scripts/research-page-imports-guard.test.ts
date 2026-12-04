/**
 * Guard: todo identificador que la ficha usa y que exporta un modulo de
 * lib/research o components/research debe estar IMPORTADO en page.tsx. Un uso sin
 * import es un ReferenceError al renderizar que ni vitest ni los guards textuales
 * de uso ven (#6839/#6841). tsc lo ve; este guard lo ve sin tsc.
 * Ejecucion: node --experimental-strip-types --test scripts/research-page-imports-guard.test.ts
 */
import assert from 'node:assert/strict';
import { readdirSync, readFileSync } from 'node:fs';
import { join } from 'node:path';
import test from 'node:test';

const PAGE = readFileSync('app/(root)/research/[ticker]/page.tsx', 'utf8');
const IMPORTS = [...PAGE.matchAll(/^import\s+([^;]*?)\s+from\s+'([^']+)';/gms)].map((m) => ({ clause: m[1] ?? '', from: m[2] ?? '' }));

/** Nombres que el modulo `from` aporta a la pagina mediante import (valor o tipo). */
function importedNames(): Set<string> {
    const names = new Set<string>();
    for (const { clause } of IMPORTS) {
        for (const part of clause.replace(/[{}]/g, ',').split(',')) {
            const cleaned = part.trim().replace(/^type\s+/, '');
            if (!cleaned) continue;
            names.add((cleaned.split(/\s+as\s+/)[1] ?? cleaned).trim());
        }
    }
    return names;
}

function exportsOf(dir: string): Array<{ file: string; name: string }> {
    const out: Array<{ file: string; name: string }> = [];
    for (const f of readdirSync(dir)) {
        if (!/\.tsx?$/.test(f)) continue;
        const src = readFileSync(join(dir, f), 'utf8');
        for (const m of src.matchAll(/^export\s+(?:async\s+)?(?:function|const|class)\s+([A-Za-z_]\w*)/gm)) out.push({ file: join(dir, f), name: m[1] ?? '' });
    }
    return out;
}

test('la pagina importa todo lo que usa de lib/research y components/research', () => {
    const imported = importedNames();
    // Sin imports ni comentarios (un nombre citado en un comentario no es un uso).
    const body = PAGE.replace(/^import[^;]*;/gms, '').replace(/\/\*[^]*?\*\//g, '').replace(/(^|\s)\/\/.*$/gm, '$1');
    const missing: string[] = [];
    for (const { file, name } of [...exportsOf('lib/research'), ...exportsOf('components/research')]) {
        if (name.length < 6) continue;
        if (!new RegExp(`\\b${name}\\b`).test(body)) continue;
        if (imported.has(name)) continue;
        // Declaracion local con el mismo nombre (no es un uso del modulo).
        if (new RegExp(`\\b(?:const|let|function|class|type)\\s+${name}\\b`).test(body)) continue;
        missing.push(`${name} (de ${file})`);
    }
    assert.deepEqual(missing, [], 'identificadores usados en page.tsx sin import');
});

test('los helpers de la ficha extraidos (#6831/#6836/#6839/#6841) estan importados desde su modulo', () => {
    const from = (mod: string): string => IMPORTS.find((i) => i.from === mod)?.clause ?? '';
    assert.match(from('@/lib/research/view-entry'), /\bsplitViewReads\b[^]*\bentrySettledFor\b|\bentrySettledFor\b[^]*\bsplitViewReads\b/);
    assert.match(from('@/lib/research/header-quote'), /\bheaderQuoteFromMarket\b/);
    assert.match(from('@/lib/research/header-quote'), /\bpriceAsOfFromMarket\b/);
    assert.match(from('@/lib/research/overview-market'), /\breadOverviewMarket\b/);
    assert.match(from('@/lib/research/overview-market'), /\boverviewLivePrice\b/);
    assert.match(from('@/components/research/HeaderQuoteBlock'), /\bHeaderQuoteBlock\b/);
});
