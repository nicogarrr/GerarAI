/**
 * Contenedor de pagina consistente (2026-12-13, Nicolas: contenido pegado
 * a la izquierda en Noticias y en mas pantallas).
 *
 * Causa: el margen horizontal ya lo pone el layout autenticado
 * (app/(root)/layout.tsx, 1/1.5/2rem + safe-area), pero unas paginas
 * sumaban px-4/p-4 en su <main> (32px en movil) y otras no (16px), y el
 * ancho variaba entre max-w-6xl/7xl/full/[1500px]/xl:max-w-[1600px], asi
 * que el borde izquierdo saltaba al cambiar de pantalla en escritorio.
 *
 * Regla que fija este guard para todo <main> de app/(root) (y las vistas
 * con <main> propio que se montan dentro) y para los LoadingShell:
 * - `mx-auto w-full` siempre (centrado, nunca pegado a un lado).
 * - Un solo ancho de datos: `max-w-[1600px]` (el de Cartera y la ficha);
 *   lectura/formulario puede estrechar a `max-w-2xl..5xl`.
 * - Sin padding horizontal en el <main>: el margen es del layout.
 * Excepciones declaradas abajo, con motivo.
 */
import { readdirSync, readFileSync } from 'node:fs';
import { join, relative } from 'node:path';

import { describe, expect, it } from 'vitest';

const ROOT = join(__dirname, '..', '..', '..');

/** <main> de fondo completo: el contenedor de 1600px va en un hijo. */
const FULL_BLEED_MAIN = new Set([
    'app/(root)/research/[ticker]/page.tsx',
    'app/(root)/research/[ticker]/tesis/page.tsx', // documento imprimible
    'app/(root)/research/[ticker]/loading.tsx',
]);

/** Vistas con <main> propio que se montan dentro del layout autenticado. */
const COMPONENT_MAINS = [
    'components/knowledge/KnowledgeCachedView.tsx',
    'components/plan/PlanCachedView.tsx',
    'components/portfolio/PortfolioTabs.tsx',
    'components/proPicks/ProPicksLoadError.tsx',
    'components/research/AssistantRedirect.tsx',
    'components/research/ResearchRateLimited.tsx',
    'components/screeners/ScreenersWorkspace.tsx',
];

const ALLOWED_WIDTHS = new Set([
    'max-w-[1600px]',
    'max-w-2xl',
    'max-w-3xl',
    'max-w-4xl',
    'max-w-5xl',
]);

function tsxFiles(dir: string): string[] {
    return readdirSync(dir, { withFileTypes: true }).flatMap((entry) => {
        const full = join(dir, entry.name);
        if (entry.isDirectory()) return tsxFiles(full);
        return entry.name.endsWith('.tsx') ? [relative(ROOT, full)] : [];
    });
}

/** className literales de <main> y <LoadingShell> de un fichero. */
function containerClasses(path: string): string[] {
    const src = readFileSync(join(ROOT, path), 'utf8');
    const classes: string[] = [];
    for (const tag of ['main', 'LoadingShell']) {
        const re = new RegExp(`<${tag}\\b[^>]*?className="([^"]*)"`, 'gs');
        for (const match of src.matchAll(re)) classes.push(match[1]);
    }
    return classes;
}

const FILES = [...tsxFiles(join(ROOT, 'app/(root)')), ...COMPONENT_MAINS]
    .filter((path) => !FULL_BLEED_MAIN.has(path))
    .filter((path) => containerClasses(path).length > 0);

describe('contenedor de pagina consistente', () => {
    it('hay pantallas que vigilar (el guard no pasa en vacio)', () => {
        expect(FILES.length).toBeGreaterThan(50);
        expect(FILES).toContain('app/(root)/research/news/page.tsx');
    });

    it.each(FILES)('%s: main centrado, un ancho y sin margen duplicado', (path) => {
        for (const cls of containerClasses(path)) {
            const tokens = cls.split(/\s+/).filter(Boolean);
            expect(tokens, `${path}: falta mx-auto en "${cls}"`).toContain('mx-auto');
            expect(tokens, `${path}: falta w-full en "${cls}"`).toContain('w-full');

            const widths = tokens.filter((t) => t.startsWith('max-w-'));
            expect(widths, `${path}: un solo ancho en "${cls}"`).toHaveLength(1);
            expect(
                ALLOWED_WIDTHS.has(widths[0]),
                `${path}: ancho fuera del sistema (${widths[0]}); datos max-w-[1600px], lectura max-w-2xl..5xl`,
            ).toBe(true);
            expect(
                tokens.some((t) => /^[a-z]+:max-w-/.test(t)),
                `${path}: sin anchos por breakpoint en "${cls}"`,
            ).toBe(false);

            // El margen horizontal es del layout; el <main> no suma px-*/p-*.
            // Unica excepcion: md:pr-20 en Biblioteca reserva el boton del
            // Cerebro flotante sobre el borde derecho.
            const horizontalPadding = tokens.filter(
                (t) => /(^|:)p[xlr]-/.test(t) && !(t === 'md:pr-20' && path.includes('knowledge')),
            );
            expect(
                horizontalPadding,
                `${path}: padding horizontal duplicado (${horizontalPadding.join(' ')})`,
            ).toEqual([]);
        }
    });

    it('el layout pone el margen y alinea migas/subnav con el contenedor', () => {
        const layout = readFileSync(join(ROOT, 'app/(root)/layout.tsx'), 'utf8');
        expect(layout).toContain('pl-[calc(var(--shell-gutter)+env(safe-area-inset-left))]');
        expect(layout).not.toContain('lg:pl-[');
        // Sin envoltorio mx-auto en el layout: cada <main> declara su ancho
        // (regla de arriba) y el layout solo pone margen y hueco inferior.
        expect(layout).toContain('pb-[var(--bottom-nav-clearance)]');
    });
});
