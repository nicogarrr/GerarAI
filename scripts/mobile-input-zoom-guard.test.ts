import assert from 'node:assert/strict';
import { readdirSync, readFileSync, statSync } from 'node:fs';
import { join } from 'node:path';
import { describe, it } from 'node:test';

// Zoom automático de iOS: al enfocar un input/select/textarea con font-size
// menor de 16px, Safari hace zoom de página y desmonta el layout a 390px.
// Convención: `text-base` en móvil y `sm:text-sm`/`sm:text-xs` en desktop.

const FIXED = [
    // Dos desde el formulario de importar por URL (#9544): sigue la misma receta.
    ['app/(root)/research/[ticker]/page.tsx', 'px-3 text-base text-gray-200 sm:text-sm', 2],
    ['components/portfolio/PortfolioTransactions.tsx', 'px-2 text-base text-gray-100 sm:text-sm', 2],
    ['components/research/FundamentalModelPanels.tsx', 'text-base text-gray-200 sm:h-10 sm:text-sm', 1],
    // La fórmula ya no es un input font-mono en ScreenersWorkspace: vive en
    // MetricPicker (FilterFields) sobre Input/CommandInput con text-base.
    // Tres desde el buscador de métricas del workspace (misma receta).
    ['components/screeners/ScreenersWorkspace.tsx', 'px-3 text-base text-gray-200 sm:text-sm', 3],
    ['components/screeners/FilterFields.tsx', 'px-3 text-base text-gray-200 sm:text-sm', 1],
    ['components/ui/command.tsx', 'py-3 text-base sm:text-sm outline-hidden', 1],
] as const;

function* walk(dir: string): Generator<string> {
    for (const entry of readdirSync(dir)) {
        const full = join(dir, entry);
        if (statSync(full).isDirectory()) yield* walk(full);
        else if (full.endsWith('.tsx')) yield full;
    }
}

describe('guard móvil: inputs sin zoom automático de iOS (text-base en móvil)', () => {
    it('los controles corregidos llevan text-base con réplica sm:', () => {
        for (const [file, needle, count] of FIXED) {
            const src = readFileSync(file, 'utf8');
            const n = src.split(needle).length - 1;
            assert.equal(n, count, `${file} debe tener ${count} controles con "${needle}"`);
        }
        // FundamentalModelPanels reutiliza selectClass en sus tres <select>;
        // el guard cuenta una sola receta literal, no cada uso.
        const fundamental = readFileSync('components/research/FundamentalModelPanels.tsx', 'utf8');
        // Cuatro desde el select de veredicto del diario (misma receta selectClass).
        assert.equal(fundamental.split('<select').length - 1, 4, 'cuatro selects de diario');
        assert.equal(fundamental.split('className={selectClass}').length - 1, 3, 'tres selects con selectClass');
        assert.equal(
            fundamental.split('className={`${selectClass} min-h-11 text-base sm:h-9 sm:min-h-0 sm:text-sm`}').length - 1,
            1,
            'select de vínculo con selectClass y altura móvil',
        );
    });
    it('FundamentalModelPanels: selectClass (text-base móvil) lo usan todos los select del diario', () => {
        const src = readFileSync('components/research/FundamentalModelPanels.tsx', 'utf8');
        const selects = src.match(/<select [^>]*className=\{[^}]*\}/g) ?? [];
        assert.ok(selects.length >= 3, 'esperaba al menos 3 select en el diario');
        for (const select of selects) {
            assert.match(select, /selectClass/, `select sin selectClass: ${select.slice(0, 80)}`);
        }
    });
    it('Textarea: fuente de móvil >=16px, sin fijar padding ni anillo', () => {
        // Contrato discriminante (Auditor, 19-nov): #6020 unifico la receta de
        // Textarea (px-4, borde gray-600, foco teal) y el guard fijaba la vieja
        // literalmente. Lo que no se negocia es la fuente: text-base sin
        // breakpoint en movil y cualquier reduccion solo desde sm:/md:.
        const src = readFileSync('components/ui/textarea.tsx', 'utf8');
        const classes = [...src.matchAll(/"([^"]*(?:text-base|text-sm|text-xs)[^"]*)"/g)].map((m) => m[1]).join(' ');
        assert.ok(/(^|\s)text-base(\s|$)/.test(classes), 'text-base sin prefijo de breakpoint (movil >=16px)');
        assert.ok(!/(^|\s)text-(sm|xs)(\s|$)/.test(classes), 'ningun text-sm/xs sin breakpoint en la receta');
    });
    it('ningún control de app/ o components/ queda con text-sm/xs sin text-base', () => {
        // El salto hasta className atraviesa handlers inline (`onChange={(e) => ...}`):
        // `[^>]` moría en el `>` del arrow y esos controles quedaban fuera del
        // escaneo (falso negativo: 9 controles con text-sm en main).
        const re = /<(?:input|textarea|select)(?:(?:[^>{]|\{(?:[^{}]|\{[^{}]*\})*\}){0,600}?)className="([^"]*)"/g;
        const offenders: string[] = [];
        for (const root of ['app', 'components']) {
            for (const file of walk(root)) {
                const src = readFileSync(file, 'utf8');
                // className={ident}: resolver la constante local (const ident = '...')
                // o el control queda fuera del escaneo (falso negativo:
                // ThesisHumanInputForm tenía 6 controles así).
                const localConsts = new Map([...src.matchAll(/const (\w+) = '([^']+)'/g)].map((m) => [m[1], m[2]]));
                const identRe = /<(?:input|textarea|select)(?:(?:[^>{]|\{(?:[^{}]|\{[^{}]*\})*\}){0,600}?)className=\{(\w+)\}/g;
                for (const m of src.matchAll(identRe)) {
                    const resolved = localConsts.get(m[1]);
                    if (resolved && /\btext-(sm|xs)\b/.test(resolved) && !resolved.includes('text-base') && !resolved.includes('sr-only')) {
                        offenders.push(`${file}: className={${m[1]}} → ${resolved.slice(0, 80)}`);
                    }
                }
                // Overrides literales en <Input>/<Textarea> (ui/): twMerge MACHACA
                // el text-base de la base, así que un text-sm aquí sí zumba en iOS.
                const wrapRe = /<(?:Input|Textarea)(?:(?:[^>{]|\{(?:[^{}]|\{[^{}]*\})*\}){0,800}?)className="([^"]*)"/g;
                for (const m of src.matchAll(wrapRe)) {
                    const c = m[1];
                    if (/\btext-(sm|xs)\b/.test(c) && !c.includes('text-base')) {
                        offenders.push(`${file}: <ui> ${c.slice(0, 80)}`);
                    }
                }
                for (const m of src.matchAll(re)) {
                    const c = m[1];
                    if (/\btext-(sm|xs)\b/.test(c) && !c.includes('text-base') && !c.includes('sr-only')) {
                        offenders.push(`${file}: ${c.slice(0, 80)}`);
                    }
                }
            }
        }
        assert.deepEqual(offenders, [], 'controles con font <16px en móvil (zoom iOS)');
    });
    it('ThesisShareButton: el Input del enlace público tiene 44px táctiles en móvil y 16px de fuente', () => {
        const src = readFileSync('components/research/ThesisShareButton.tsx', 'utf8');
        const m = src.match(/<Input[^>]*?className="([^"]*)"/);
        assert.ok(m, 'Input con className');
        const tokens = m[1].split(/\s+/);
        for (const t of ['min-h-11', 'text-base', 'sm:min-h-0', 'sm:h-9', 'sm:text-xs']) assert.ok(tokens.includes(t), `falta ${t}`);
        assert.ok(!tokens.some((t) => /^(h-9|min-h-9|text-xs|text-sm)$/.test(t)), 'sin h/min-h/texto pequeño sin prefijo sm:');
    });
});

