/**
 * Guard de ruido global de copy/formato (barrido 2026-12-15):
 *
 * - Ningún porcentaje visible pegado a mano (`{weeklyPercent}%`,
 *   `${value}%`): en es-ES va con espacio y coma decimal, en inglés sin
 *   espacio; eso lo decide formatPercent/formatNumber con el locale, no
 *   una plantilla. Los `width: ${x}%` de barras no son copy y no cuentan.
 * - Ningún conteo grande interpolado crudo en una clave i18n
 *   (llamadas/tokens del panel LLM salían «1234567» sin separador de
 *   miles): se pasa por formatNumber con el locale.
 * - Ninguna etiqueta visible sale de humanizar un código interno
 *   (`code.replace(/_/g, ' ')` pintaba el enum del backend en inglés):
 *   código desconocido = etiqueta i18n genérica.
 *
 * El ámbar/amarillo ya lo cubre tests/unit/design-system/amber-guard.
 *
 * Ejecución: node --experimental-strip-types --test scripts/copy-ruido-global-guard.test.ts
 */
import assert from 'node:assert/strict';
import { readFileSync, readdirSync, statSync } from 'node:fs';
import { join, relative } from 'node:path';
import { describe, it } from 'node:test';
import ts from 'typescript';

const ROOT = process.cwd();

function tsxFiles(dir: string, out: string[] = []): string[] {
  for (const name of readdirSync(dir)) {
    if (name === 'node_modules' || name.startsWith('.')) continue;
    const path = join(dir, name);
    if (statSync(path).isDirectory()) tsxFiles(path, out);
    else if (path.endsWith('.tsx')) out.push(path);
  }
  return out;
}

function hasRawCountInterpolation(text: string): boolean {
  // El mismo campo puede ser un número en una estructura interna y estar
  // formateado al llegar al usuario. Solo cuenta el valor que recibe t()/ti().
  if (!/\b(?:calls|tokens|rpd)\s*:/.test(text)) return false;
  const source = ts.createSourceFile('guard.tsx', text, ts.ScriptTarget.Latest, true, ts.ScriptKind.TSX);
  let found = false;
  function visit(node: ts.Node): void {
    if (found) return;
    if (ts.isCallExpression(node) && ts.isIdentifier(node.expression) && /^(?:t|ti)$/.test(node.expression.text)) {
      const values = node.arguments[1];
      if (values && ts.isObjectLiteralExpression(values)) {
        found = values.properties.some((property) =>
          ts.isPropertyAssignment(property)
          && (ts.isIdentifier(property.name) || ts.isStringLiteralLike(property.name))
          && /^(?:calls|tokens|rpd)$/.test(property.name.text)
          && /^(?:leg\.|Math\.max\s*\()/.test(property.initializer.getText(source)),
        );
      }
    }
    if (!found) ts.forEachChild(node, visit);
  }
  visit(source);
  return found;
}

const PATTERNS: Array<{ name: string; matches: (text: string) => boolean; fix: string }> = [
  {
    name: 'porcentaje pegado a mano',
    matches: (text) => /\{[A-Za-z]*[Pp]ercent\}%|\$\{value\}%/.test(text),
    fix: 'usa formatPercent/formatNumber con el locale (es: «90 %», en: «90%»)',
  },
  {
    name: 'conteo crudo sin separador de miles',
    matches: hasRawCountInterpolation,
    fix: 'pasa el conteo por formatNumber(..., locale) antes de interpolarlo',
  },
  {
    name: 'etiqueta humanizada desde código interno',
    matches: (text) => /\.replace\(\/_\/g,\s*' '\)/.test(text),
    fix: 'mapea el código a una clave i18n; desconocido = etiqueta genérica traducida',
  },
];

describe('ruido global de copy/formato', () => {
  it('detecta los tres patrones y acepta las formas correctas', () => {
    const bad = [
      '<span>{weeklyPercent}%</span>',
      "t('x', { calls: leg.today.calls, tokens: leg.today.tokens })",
      "const label = code.replace(/_/g, ' ');",
    ].join('\n');
    for (const { name, matches } of PATTERNS) assert.ok(matches(bad), name);
    const good = [
      '<span>{formatPercent(weeklyPercent, { fromRatio: false, digits: 0 }, undefined, locale)}</span>',
      '<div style={{ width: `${Math.min(100, weeklyPercent)}%` }} />',
      "const aggregate = { calls: leg.today.calls, tokens: leg.today.tokens };",
      "t('x', { calls: formatNumber(leg.today.calls, { maximumFractionDigits: 0 }, undefined, locale) })",
      "const label = t('labels.eventTypes.unknown');",
    ].join('\n');
    for (const { name, matches } of PATTERNS) assert.ok(!matches(good), name);
    assert.ok(hasRawCountInterpolation("ti('x', { rpd: Math.max(...limits) })"));
  });

  it('ningún .tsx de app/components reintroduce el patrón', () => {
    const offenders: string[] = [];
    for (const file of ['app', 'components'].flatMap((dir) => tsxFiles(join(ROOT, dir)))) {
      const text = readFileSync(file, 'utf8');
      for (const { name, matches, fix } of PATTERNS) {
        if (matches(text)) offenders.push(`${relative(ROOT, file)}: ${name} — ${fix}`);
      }
    }
    assert.deepEqual(offenders, [], offenders.join('\n'));
  });
});
