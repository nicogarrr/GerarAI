#!/usr/bin/env node
/**
 * Scorecard de valor por usuario (ver docs/value/README.md).
 *
 * No mide funciones: mide cobertura, decisión, confianza, acción, aprendizaje
 * y experiencia, y traduce el resultado a euros/mes y céntimos/sesión con
 * supuestos explícitos. Sin dependencias: se puede ejecutar en CI o a mano.
 *
 * Uso:
 *   node scripts/value-scorecard.mjs
 *   node scripts/value-scorecard.mjs --metrics docs/value/metrics-2026-12-01.json
 *   node scripts/value-scorecard.mjs --json
 */
import { readdirSync, readFileSync } from 'node:fs';
import path from 'node:path';

/** El JSON más reciente de docs/value (el nombre lleva la fecha ISO). */
function latestMetricsPath(dir = path.resolve('docs/value')) {
  const files = readdirSync(dir).filter((f) => /^metrics-\d{4}-\d{2}-\d{2}\.json$/.test(f)).sort();
  if (!files.length) throw new Error(`Sin metrics-AAAA-MM-DD.json en ${dir}`);
  return path.join(dir, files[files.length - 1]);
}

const args = process.argv.slice(2);
const json = args.includes('--json');
const metricsIndex = args.indexOf('--metrics');
const metricsPath = metricsIndex >= 0 && args[metricsIndex + 1]
  ? args[metricsIndex + 1]
  : latestMetricsPath();

const m = JSON.parse(readFileSync(metricsPath, 'utf8'));

const pct = (num, den) => (den > 0 ? (100 * num) / den : 0);
const clamp = (value, min = 0, max = 100) => Math.min(max, Math.max(min, value));

const coverage = pct(m.universe.companies_with_visible_thesis, m.universe.companies);
const decision = pct(m.universe.companies_with_decision_fields, m.universe.companies);
const trust = m.trust.claims > 0
  ? clamp(
      pct(m.trust.claims_with_source, m.trust.claims)
      * (m.trust.stale_layers_declared ? 1 : 0.8)
      * (1 - Math.min(1, (m.trust.contradictions_open ?? 0) / 10)),
    )
  : 0;
const action = (
  (m.action.alerts_delivered_30d > 0 ? 40 : 0)
  + (m.action.open_positions > 0 ? 20 : 0)
  + (m.action.export_available ? 20 : 0)
  + (m.action.share_available ? 20 : 0)
);
const learning = pct(m.learning.published_theses_with_track_record, m.learning.published_theses);
const loadScore = 100 - Math.min(100, (m.experience.p95_load_ms ?? 0) / 50);
const errorScore = 100 - Math.min(100, m.experience.error_rate_pct ?? 0);
const mobileScore = clamp(m.experience.mobile_ok_pct ?? 0);
const experience = (loadScore + errorScore + mobileScore) / 3;

const dimensions = [
  { key: 'cobertura', weight: 20, value: coverage },
  { key: 'decisión', weight: 25, value: decision },
  { key: 'confianza', weight: 20, value: trust },
  { key: 'acción', weight: 15, value: action },
  { key: 'aprendizaje', weight: 10, value: learning },
  { key: 'experiencia', weight: 10, value: experience },
];
const score = dimensions.reduce((sum, d) => sum + (d.weight * d.value) / 100, 0);

/**
 * Cobertura propia (docs/value/README.md §3.1): % de los valores que el usuario
 * ya tiene en cartera o watchlist que muestran una tesis publicada en SU tenant
 * al entrar. Es null si no se midió o no hay valores: nunca 0 inventado.
 */
function userCoverage(t) {
  const total = t?.holdings_total;
  const covered = t?.holdings_with_published_thesis;
  if (!Number.isFinite(total) || !Number.isFinite(covered) || total <= 0) return null;
  if (covered < 0 || covered > total) throw new Error('cobertura propia inválida: con tesis > total o negativa');
  return Number(((100 * covered) / total).toFixed(1));
}
function userDecisionCoverage(t) {
  const total = t?.holdings_total;
  const covered = t?.holdings_with_decision_fields;
  if (!Number.isFinite(total) || !Number.isFinite(covered) || total <= 0) return null;
  if (covered < 0 || covered > total) throw new Error('decisión propia inválida: con campos > total o negativa');
  return Number(((100 * covered) / total).toFixed(1));
}
const userCoverageNew = userCoverage(m.tenant?.new_user);
const userCoverageOwner = userCoverage(m.tenant?.owner);
const userDecisionCoverageNew = userDecisionCoverage(m.tenant?.new_user);
const userDecisionCoverageOwner = userDecisionCoverage(m.tenant?.owner);

const e = m.economics;
const readiness = decision / 100;
const decisionValue = (e.capital_eur * (e.excess_return_pp / 100) * (e.attribution_pct / 100)) / 12 * readiness;
const timeValue = e.hours_saved_month * e.hourly_value_eur * readiness;
const lossValue = (
  e.capital_eur
  * (e.capital_at_risk_pct / 100)
  * (e.annual_loss_probability_pct / 100)
  * (e.loss_size_pct / 100)
  * (e.alert_lift_pct / 100)
) / 12 * (action / 100);
const gross = decisionValue + timeValue + lossValue;
const net = gross - e.subscription_eur_month;
const perSessionCents = (gross / e.sessions_month) * 100;

const sensitivity = [214, 519, 1000, 1500].map((companies) => {
  const coveragePct = pct(companies, m.universe.companies);
  const ready = coveragePct / 100;
  const value = (
    (e.capital_eur * (e.excess_return_pp / 100) * (e.attribution_pct / 100)) / 12 * ready
    + e.hours_saved_month * e.hourly_value_eur * ready
    + lossValue
  );
  return {
    companies,
    coverage_pct: coveragePct,
    value_eur_month: value,
    cents_session: (value / e.sessions_month) * 100,
  };
});

/*
 * Valor fiscal [estimado]: NO entra en la nota 0-100 ni en los totales
 * €/mes hasta que Nico apruebe su inclusión. Solo se miden en firme las
 * partes con datos reales (deducción 0588 calculada y exceso reclamable en
 * origen, ambos del motor fiscal); el resto son supuestos explícitos y
 * conservadores, sobrescribibles desde `taxes.assumptions` del JSON.
 * Sin bloque `taxes` en el JSON no se emite sección: no se inventan datos.
 */
const TAX_ASSUMPTION_DEFAULTS = {
  gestor_fee_eur_year: 60, // gestoría con cartera extranjera: 60-250 €/año; mínimo
  hourly_value_eur: 25,
  minutes_per_flag: 15,
  sanction_omission_probability_pct: 5, // P(no presentar el 720 sin el aviso)
  sanction_expected_eur: 1500, // multa esperada post-TJUE (proporcional), conservadora
};
const tx = m.taxes ?? null;
let taxesValue = null;
if (tx) {
  const a = { ...TAX_ASSUMPTION_DEFAULTS, ...(tx.assumptions ?? {}) };
  const gestorAvoided = (tx.reports_complete ?? 0) > 0 ? a.gestor_fee_eur_year : 0;
  const sanctionAvoided = (tx.modelo720_drafts_above_threshold ?? 0) > 0
    ? (a.sanction_omission_probability_pct / 100) * a.sanction_expected_eur
    : 0;
  const friction = (tx.manual_review_flags ?? 0) * (a.minutes_per_flag / 60) * a.hourly_value_eur;
  taxesValue = {
    label: '[estimado]',
    // Ausente = "sin medir" (null), nunca €0.00 presentado como firme.
    firm_eur_year: {
      double_tax_deduction: tx.double_tax_deduction_eur_year ?? null,
      excess_reclaimable_at_source: tx.excess_reclaimable_eur_year ?? null,
    },
    estimated_eur_year: {
      gestor_avoided: gestorAvoided,
      sanction_720_avoided: Number(sanctionAvoided.toFixed(2)),
      review_friction: -Number(friction.toFixed(2)),
    },
    errors_detected_flags: tx.manual_review_flags ?? null,
    assumptions: a,
    note: 'Fuera de la nota 0-100 y de los totales €/mes hasta aprobación de Nico. En firme solo lo medido con datos reales; el resto son supuestos conservadores.',
  };
}

if (json) {
  console.log(JSON.stringify({
    as_of: m.as_of,
    score: Number(score.toFixed(1)),
    user_coverage_pct: { new_user: userCoverageNew, owner: userCoverageOwner },
    user_decision_coverage_pct: { new_user: userDecisionCoverageNew, owner: userDecisionCoverageOwner },
    dimensions: Object.fromEntries(dimensions.map((d) => [d.key, Number(d.value.toFixed(1))])),
    value: {
      gross_eur_month: Number(gross.toFixed(2)),
      net_after_price_eur_month: Number(net.toFixed(2)),
      cents_session: Number(perSessionCents.toFixed(1)),
      decision_eur: Number(decisionValue.toFixed(2)),
      time_eur: Number(timeValue.toFixed(2)),
      loss_avoided_eur: Number(lossValue.toFixed(2)),
    },
    sensitivity: sensitivity.map((s) => ({
      companies: s.companies,
      coverage_pct: Number(s.coverage_pct.toFixed(1)),
      value_eur_month: Number(s.value_eur_month.toFixed(2)),
      cents_session: Number(s.cents_session.toFixed(1)),
    })),
    taxes: taxesValue,
  }, null, 2));
  process.exit(0);
}

const line = (label, value, suffix = '') => `${label.padEnd(14)} ${String(value).padStart(7)}${suffix}`;
console.log(`\nScorecard de valor · ${m.as_of}`);
console.log('─'.repeat(42));
for (const d of dimensions) console.log(line(d.key, d.value.toFixed(1), ' / 100'));
console.log('─'.repeat(42));
console.log(line('score', score.toFixed(1), ' / 100'));
if (m.tenant) {
  console.log('');
  console.log('Vista de un usuario nuevo:');
  console.log(line('  propias', m.tenant.new_user_published_theses));
  console.log(line('  compartidas', m.tenant.new_user_shared_theses ?? 'sin medir'));
  console.log(line('  finales', m.tenant.new_user_final_theses));
  console.log(line('  1ª tesis', `>${m.tenant.first_thesis_generation_seconds}`, ' s'));
  console.log(line('  potencial', m.tenant.owner_final_theses, ' finales en el tenant principal'));
  const fmt = (v) => (v === null ? 'sin medir' : `${v} %`);
  console.log(line('  cobertura propia', fmt(userCoverageNew), ' (cartera+watchlist con tesis publicada, usuario nuevo)'));
  console.log(line('  cobertura propia', fmt(userCoverageOwner), ' (tenant principal)'));
  console.log(line('  decisión propia', fmt(userDecisionCoverageOwner), ' (nombres relevantes con decisión completa)'));
}
console.log('');
console.log('Valor mensual (supuestos del JSON):');
console.log(line('  decisión', `€${decisionValue.toFixed(2)}`));
console.log(line('  tiempo', `€${timeValue.toFixed(2)}`));
console.log(line('  pérdidas', `€${lossValue.toFixed(2)}`));
console.log(line('  bruto', `€${gross.toFixed(2)}`));
console.log(line('  neto', `€${net.toFixed(2)}`, ` (precio €${e.subscription_eur_month}/mes)`));
console.log(line('  por sesión', `${perSessionCents.toFixed(1)}`, ' céntimos'));
if (m.commercial) {
  console.log('');
  console.log('Contexto comercial:');
  console.log(line('  precio', m.commercial.price_eur_month ? `€${m.commercial.price_eur_month}/mes` : 'gratis'));
  console.log(line('  percibido', `€${m.commercial.perceived_value_eur_month}/mes`));
  console.log(line('  pagaría', `€${m.commercial.willingness_to_pay_eur_month}/mes`));
  console.log(line('  email', m.commercial.email_default_on ? 'activo' : 'opt-in apagado'));
  console.log(line('  push', m.commercial.push_enabled ? 'activo' : 'no activado'));
  console.log(line('  telegram', m.commercial.telegram_enabled ? 'activo' : 'sin configurar'));
}
if (taxesValue) {
  const firmMoney = (v) => (v == null ? 'sin medir' : `€${v.toFixed(2)} /año`);
  console.log('');
  console.log('Valor fiscal [estimado] · fuera de la nota y de los totales hasta aprobación');
  console.log(line('  0588 (firme)', firmMoney(taxesValue.firm_eur_year.double_tax_deduction)));
  console.log(line('  reclamar origen (firme)', firmMoney(taxesValue.firm_eur_year.excess_reclaimable_at_source)));
  console.log(line('  gestor evitado', `€${taxesValue.estimated_eur_year.gestor_avoided.toFixed(2)}`, ' /año [estimado]'));
  console.log(line('  sanción 720', `€${taxesValue.estimated_eur_year.sanction_720_avoided.toFixed(2)}`, ' /año [estimado]'));
  console.log(line('  fricción revisión', `€${taxesValue.estimated_eur_year.review_friction.toFixed(2)}`, ' /año [estimado]'));
  console.log(line('  errores detectados', taxesValue.errors_detected_flags ?? 'sin medir', taxesValue.errors_detected_flags == null ? '' : ' flags'));
}
console.log('');
console.log('Sensibilidad: si el análisis visible cubriera N empresas');
for (const s of sensitivity) {
  console.log(line(`  ${s.companies}`, `€${s.value_eur_month.toFixed(2)}`, ` /mes · ${s.cents_session.toFixed(1)} céntimos/sesión (${s.coverage_pct.toFixed(1)} %)`));
}
console.log('');
