/**
 * Guard de tono profesional (Nicolás, 2026-12-14): el copy visible no
 * proclama «sin humo», «sin ruido» ni «no se inventa». La procedencia de
 * cada cifra se declara donde decide (oficial, inferido o no disponible)
 * sin ese lenguaje coloquial.
 *
 * Ejecucion: node --experimental-strip-types --test scripts/copy-profesional-guard.test.ts
 */
import { describe, it } from 'node:test';
import assert from 'node:assert/strict';
import { readdirSync, readFileSync } from 'node:fs';

const BANNED = /sin humo|sin ruido|no hacen ruido|no magia|se inventa|inventad[oa]s?\b|inventarlo|inventarlos|inventar un|inventar el|se finge|fingid[oa]s?\b|without hype|no hype|without noise|not magic|invented|inventing|made-up|made up|making it up|fake answer|faked/i;

function visibleCopy(): { file: string; text: string }[] {
  const out: { file: string; text: string }[] = [];
  for (const lang of ['es', 'en']) {
    const dir = `lib/i18n/messages/${lang}`;
    for (const name of readdirSync(dir)) {
      if (name.endsWith('.json')) out.push({ file: `${dir}/${name}`, text: readFileSync(`${dir}/${name}`, 'utf8') });
    }
  }
  out.push({ file: 'lib/i18n/messages/en.compact.json', text: readFileSync('lib/i18n/messages/en.compact.json', 'utf8') });
  out.push({ file: 'app/(root)/inversores/conceptos/concepts.ts', text: readFileSync('app/(root)/inversores/conceptos/concepts.ts', 'utf8') });
  return out;
}

describe('copy profesional', () => {
  it('sin expresiones coloquiales de veracidad en el copy visible es/en', () => {
    const offences = visibleCopy()
      .filter(({ text }) => BANNED.test(text))
      .map(({ file, text }) => `${file}: ${text.match(BANNED)?.[0]}`);
    assert.deepEqual(offences, []);
  });

  it('explica en ambos idiomas por qué se deja la G/P en blanco si falta coste', () => {
    const es = JSON.parse(readFileSync('lib/i18n/messages/es/portfolio.json', 'utf8'));
    const en = JSON.parse(readFileSync('lib/i18n/messages/en/portfolio.json', 'utf8'));
    assert.match(es.holdings.plainSummary, /Si falta el coste de compra, la G\/P se deja en blanco y se explica el motivo\.$/);
    assert.match(en.holdings.plainSummary, /If the purchase cost is missing, P\/L is left blank and the reason is shown\.$/);
  });
});
