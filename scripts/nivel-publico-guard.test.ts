/**
 * Guard nivel Simple/Intermedio/Experto en páginas públicas y de auth.
 *
 * El provider solo lo montaba el layout autenticado: fuera de la app el
 * contexto caía a «avanzado» (Experto) y /metodologia pintaba los
 * términos del glosario (WACC, DCF inverso, look-ahead) sin el trato
 * Simple —objetivo táctil de 48 px, definición en el nombre accesible y
 * tooltip legible— aunque el usuario hubiera elegido Simple en Perfil
 * o no hubiera elegido nada (el defecto documentado es Simple). La
 * letra ya se resolvía desde la cookie en el layout raíz para todo el
 * árbol; el nivel hace lo mismo y el layout autenticado anida su
 * provider con el nivel de la cuenta, que manda sobre la cookie.
 *
 * Ejecucion: node --experimental-strip-types --test scripts/nivel-publico-guard.test.ts
 */
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';

const source = (p: string) => readFileSync(p, 'utf8');

test('el layout raíz monta el nivel desde la cookie para todo el árbol', () => {
  const root = source('app/layout.tsx');
  assert.match(root, /import \{ ExperienceModeProvider \} from "@\/components\/ui\/experience-mode"/);
  assert.match(
    root,
    /resolveExperienceMode\(null, jar\.get\(EXPERIENCE_MODE_COOKIE\)\?\.value\)/,
  );
  assert.match(root, /<ExperienceModeProvider mode=\{experienceMode\}>\{children\}<\/ExperienceModeProvider>/);
});

test('dentro de la app manda la cuenta: el layout autenticado anida su provider', () => {
  const app = source('app/(root)/layout.tsx');
  assert.match(
    app,
    /resolveExperienceMode\(user\.experienceMode, jar\.get\(EXPERIENCE_MODE_COOKIE\)\?\.value\)/,
  );
  assert.match(app, /<ExperienceModeProvider mode=\{experienceMode\}>/);
});

test('metodología usa el glosario sensible al nivel que el provider alimenta', () => {
  const page = source('app/(public)/metodologia/page.tsx');
  assert.match(page, /<GlossaryTerm k="wacc"/);
  const term = source('components/GlossaryTerm.tsx');
  assert.match(term, /useExperienceMode\(\) === 'principiante'/);
  assert.match(term, /min-h-12 min-w-12/);
});
