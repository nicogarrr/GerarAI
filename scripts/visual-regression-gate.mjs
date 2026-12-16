#!/usr/bin/env node
/**
 * Gate visual obligatorio: decide, desde el report.json de reg-cli, si la
 * comparacion contra la baseline de main pasa o tumba el job.
 *
 * Antes (.github/workflows/visual-regression.yml) la comparacion terminaba en
 * `|| true` y solo imprimia el conteo: un diff visual avisaba y la PR entraba
 * igual. Este script es la decision fail-closed que ese paso debe invocar:
 *
 *   node scripts/visual-regression-gate.mjs reg-out/report.json
 *
 * Sale != 0 si hay capturas con diff (failedItems), nuevas (newItems) o
 * borradas (deletedItems), si el informe falta o no se puede leer, o si la
 * allowlist trae entradas que ya no corresponden a ningun item (baseline
 * decreciente: una excepcion aprobada no puede quedarse viviendo en el repo).
 *
 * Salida controlada para un cambio visual intencionado: anadir el nombre de
 * la captura a scripts/visual-regression-allowlist.json en la misma PR, con
 * el motivo revisado como cualquier otro cambio. Al fusionar, el run de main
 * regenera la baseline; la entrada deja de corresponder a un diff y este
 * gate exige retirarla en la siguiente PR que toque la allowlist... en
 * concreto, cualquier PR posterior con la entrada ya innecesaria falla hasta
 * quitarla, que es justo el trinquete buscado.
 */
import { existsSync, readFileSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';

const REPO_ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
export const ALLOWLIST_PATH = path.join(REPO_ROOT, 'scripts', 'visual-regression-allowlist.json');

function itemName(item) {
  if (typeof item === 'string') return item;
  if (item && typeof item === 'object') return String(item.name ?? item.path ?? item.file ?? '');
  return '';
}

/**
 * Decision pura sobre el informe de reg-cli y la allowlist.
 * @returns {{ok: boolean, problems: string[], counts: object}}
 */
export function visualGateDecision(report, allowlist = []) {
  const problems = [];
  if (!report || typeof report !== 'object') {
    return { ok: false, problems: ['informe de reg-cli ausente o invalido: sin medicion no hay verde'], counts: {} };
  }
  const groups = {
    diff: (report.failedItems ?? []).map(itemName),
    nuevas: (report.newItems ?? []).map(itemName),
    borradas: (report.deletedItems ?? []).map(itemName),
    ok: (report.passedItems ?? []).map(itemName),
  };
  for (const [group, items] of Object.entries(groups)) {
    if (!Array.isArray(report[{ diff: 'failedItems', nuevas: 'newItems', borradas: 'deletedItems', ok: 'passedItems' }[group]])) {
      problems.push(`informe sin ${group}: formato de reg-cli no reconocido, fallo cerrado`);
    }
    if (items.some((name) => !name)) problems.push(`items sin nombre en ${group}: no se pueden aprobar ni contar`);
  }
  const total = groups.diff.length + groups.nuevas.length + groups.borradas.length + groups.ok.length;
  if (total === 0) problems.push('informe vacio (0 capturas comparadas): una comparacion que no compara nada no pasa');

  const allowed = new Set((allowlist ?? []).map((entry) => String(entry?.name ?? entry ?? '')).filter(Boolean));
  const blocking = [...groups.diff, ...groups.nuevas, ...groups.borradas];
  for (const name of blocking) {
    if (!allowed.has(name)) problems.push(`captura bloqueante sin aprobar: ${name}`);
  }
  for (const name of allowed) {
    if (!blocking.includes(name)) {
      problems.push(`allowlist caducada: ${name} ya no difiere de la baseline, retira la entrada`);
    }
  }
  return {
    ok: problems.length === 0,
    problems,
    counts: { diff: groups.diff.length, nuevas: groups.nuevas.length, borradas: groups.borradas.length, ok: groups.ok.length },
  };
}

function main(argv) {
  const reportPath = argv[2];
  if (!reportPath) {
    console.error('uso: node scripts/visual-regression-gate.mjs <reg-out/report.json>');
    return 1;
  }
  let report = null;
  try {
    report = JSON.parse(readFileSync(reportPath, 'utf8'));
  } catch (error) {
    console.error(`gate visual: no se pudo leer ${reportPath} (${error.message}). Sin baseline o sin informe, no pasa.`);
    return 1;
  }
  let allowlist = [];
  if (existsSync(ALLOWLIST_PATH)) {
    try {
      allowlist = JSON.parse(readFileSync(ALLOWLIST_PATH, 'utf8'));
    } catch (error) {
      console.error(`gate visual: allowlist ilegible (${error.message}). Fallo cerrado.`);
      return 1;
    }
  }
  const decision = visualGateDecision(report, allowlist);
  console.log(
    `gate visual: diff=${decision.counts.diff ?? '?'} nuevas=${decision.counts.nuevas ?? '?'} ` +
      `borradas=${decision.counts.borradas ?? '?'} ok=${decision.counts.ok ?? '?'}`,
  );
  if (!decision.ok) {
    for (const problem of decision.problems) console.error(`::error::${problem}`);
    console.error('gate visual: BLOQUEA. Si el cambio visual es intencionado, aprueba la captura en scripts/visual-regression-allowlist.json en esta misma PR.');
    return 1;
  }
  console.log('gate visual: pasa.');
  return 0;
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  process.exitCode = main(process.argv);
}
