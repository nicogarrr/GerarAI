/**
 * Guard de rendimiento: el motor Liquid Glass (engine + glass-layer +
 * dom-snapshot, WebGL) no puede viajar en el JS de primera carga de la
 * portada publica. Medido (build main 20a3fb097, 12-dic-2026): un chunk
 * de 66,3 KB gzip de los 106,6 KB de (public), presupuesto 41 KB.
 *
 * La landing pinta primero el CSS plano base (el mismo que liquid-glass
 * usa sin WebGL2) y LandingGlass importa el cristal tras hidratar, en
 * idle. Este guard fija ese patron: nada de imports estaticos de
 * liquid-glass en la landing ni en su frontera cliente.
 *
 * Ejecucion: node --experimental-strip-types --test scripts/landing-glass-lazy-guard.test.ts
 */
import { describe, it } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';

const landing = readFileSync('components/landing/PublicLanding.tsx', 'utf8');
const boundary = readFileSync('components/landing/LandingGlass.tsx', 'utf8');

const STATIC_GLASS = /^import\s+[^;]*from\s+['"]@\/components\/liquid-glass/m;

describe('landing: cristal diferido', () => {
    it('PublicLanding no importa liquid-glass en estatico', () => {
        assert.ok(!STATIC_GLASS.test(landing), 'PublicLanding debe usar LandingGlass, no liquid-glass directo');
        assert.match(landing, /from '@\/components\/landing\/LandingGlass'/);
    });

    it('LandingGlass tampoco: solo import() dinamico', () => {
        assert.ok(!STATIC_GLASS.test(boundary), 'LandingGlass no debe importar liquid-glass en estatico');
        assert.match(boundary, /import\('@\/components\/liquid-glass\/glass-button'\)/);
        assert.match(boundary, /import\('@\/components\/liquid-glass\/glass-card'\)/);
        assert.doesNotMatch(boundary, /import\('@\/components\/liquid-glass\/glass-badge'\)/, 'las etiquetas de procedencia son texto fijo');
    });

    it('el fallback plano pinta el contenido (nunca un hueco en blanco)', () => {
        // Boton: clona el enlace hijo con las clases base; la tarjeta
        // renderiza sus hijos tal cual.
        assert.match(boundary, /cloneElement\(/);
        assert.match(boundary, /return <div className=\{className\}>\{children\}<\/div>/);
    });
});
