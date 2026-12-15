import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';
// @ts-expect-error TS5097: explicit extension for node strip-types.
import { alertCardCopy, alertCardIsPublishable, alertSummaryIsSourceHeadline, dailyDigestSummary } from '../lib/alerts/card-copy.ts';
// @ts-expect-error TS5097: explicit extension for node strip-types.
import { parseDailyDigest } from '../lib/alerts/daily-digest.ts';
// @ts-expect-error TS5097: explicit extension for node strip-types.
import { alertCardDestination } from '../lib/alerts/card-destination.ts';

/** t() de test: resuelve alerts.card.* contra messages/es/alerts.json con
 *  interpolación {var}: el guard comprueba el copy real que se renderiza. */
const ES_ALERTS = JSON.parse(readFileSync('lib/i18n/messages/es/alerts.json', 'utf8'));
const t = ((key: string, vars: Record<string, string | number> = {}): string => {
  const value = key.split('.').slice(1).reduce<unknown>((node, part) => (node as Record<string, unknown>)[part], ES_ALERTS);
  assert.equal(typeof value, 'string', `falta ${key} en messages/es/alerts.json`);
  return (value as string).replace(/\{(\w+)\}/g, (_, name) => String(vars[name] ?? `{${name}}`));
}) as never;
const LOCALE = 'es' as never;


const base = {
  id: 1, title: 'Review required: news material update',
  message: 'Material news requires thesis review. No structural thesis node matched with sufficient confidence.',
  severity: 'high', status: 'open', alert_type: 'news_material_update', channels: [], deliveries: {},
  ticker: 'V', companyName: 'Visa', triggeredAt: null, sourceUrl: 'https://www.sec.gov/x',
  createdAt: '2026-09-28T10:00:00Z', eventDate: '2025-10-28T12:00:00Z',
  eventDateSource: 'source', eventForm: '8-K',
};

test('filing card uses only source-backed fields; keeps original machine trace behind detail', () => {
  const card = alertCardCopy(base, t, LOCALE);
  assert.match(card.heading, /Visa · 8-K · 28 oct 2025/);
  assert.match(card.summary, /Documento 8-K asociado a Visa/);
  assert.doesNotMatch(card.summary, /No structural thesis|21846000000/);
  assert.match(card.technical, /No structural thesis node/);
});

test('unknown form/date are not guessed from machine prose or alert created_at', () => {
  const card = alertCardCopy({ ...base, eventDate: null, eventForm: null }, t, LOCALE);
  assert.equal(card.heading, 'Visa · Noticia importante');
  assert.doesNotMatch(card.summary, /8-K|2025/);
});

test('alerts without a company never print a placeholder company', () => {
  const digest = alertCardCopy({ ...base, alert_type: 'daily_digest', title: 'Resumen diario de tu cartera al 2026-10-17', ticker: null, companyName: null, eventDate: null, eventForm: null }, t, LOCALE);
  assert.equal(digest.heading, 'Resumen diario de tu cartera al 2026-10-17');
  assert.doesNotMatch(`${digest.heading} ${digest.summary}`, /Empresa sin identificar/);
  assert.match(digest.summary, /Resumen diario de tu cartera/);
});

test('session briefing keeps its own title and does not pretend it has no company', () => {
  const card = alertCardCopy({ ...base, alert_type: 'session_briefing', title: 'Briefing de cierre · Nueva York · 2 nov 2026', ticker: null, companyName: null, eventDate: null, eventForm: null }, t, LOCALE);
  assert.equal(card.heading, 'Briefing de cierre · Nueva York · 2 nov 2026');
  assert.match(card.summary, /fecha y fuente/);
  assert.doesNotMatch(card.summary, /sin empresa asociada/);
});

test('macro event reminders show their own title and a source-aware summary', () => {
  const card = alertCardCopy({ ...base, alert_type: 'macro_event', title: 'IPC de EE. UU. (inflación): mañana', ticker: null, companyName: null, eventDate: null, eventForm: null }, t, LOCALE);
  assert.equal(card.heading, 'IPC de EE. UU. (inflación): mañana');
  // Copy vigente: «calendario económico oficial», mismo contrato de fuente.
  assert.match(card.summary, /calendario económico oficial/);
  assert.doesNotMatch(card.summary, /sin empresa asociada/);
});

test('source and detail controls exist on both surfaces', () => {
  for (const path of ['components/PersonalizedOverview.tsx', 'components/alerts/TriggeredAlertEvidence.tsx']) {
    const view = readFileSync(path, 'utf8');
    assert.match(view, /alertCardCopy\(item, \w+, \w+\)/);
    assert.match(view, /originalNotice|alerts\.triggered\.alertDetails/, 'el detalle del aviso original existe en ambas superficies');
    assert.match(view, /item.sourceUrl/);
  }
});

test('tracked news card shows the source headline from the alert title', () => {
  const card = alertCardCopy({ ...base, alert_type: 'tracked_news', title: 'Noticia sobre ASML: ASML supera las previsiones de pedidos del trimestre', eventForm: null }, t, LOCALE);
  assert.equal(card.summary, 'ASML supera las previsiones de pedidos del trimestre');
});

test('tracked news card without headline keeps the generic summary (no invented content)', () => {
  const card = alertCardCopy({ ...base, alert_type: 'tracked_news', title: 'Noticia sobre ASML', eventForm: null }, t, LOCALE);
  assert.equal(card.summary, 'Noticia sobre Visa.');
});

test('news_material_update y regla news muestran el titular de la noticia de origen, no relleno', () => {
  for (const alert_type of ['news_material_update', 'news']) {
    const a = { ...base, alert_type, eventForm: null, eventHeadline: 'RKLB sufre su peor semana' };
    const card = alertCardCopy(a, t, LOCALE);
    assert.equal(card.summary, 'RKLB sufre su peor semana');
    assert.equal(alertSummaryIsSourceHeadline(a), true);
    assert.doesNotMatch(card.summary, /marcada para revisión|impacto aún/);
  }
});

test('noticia sin titular verificable: texto honesto, sin la frase de relleno', () => {
  const a = { ...base, alert_type: 'news_material_update', eventForm: null, eventHeadline: null };
  const card = alertCardCopy(a, t, LOCALE);
  assert.match(card.summary, /no incluye el titular de la noticia/);
  assert.equal(alertSummaryIsSourceHeadline(a), false);
});

test('una alerta de noticias sin titular verificable ni enlace no es publicable', () => {
  assert.equal(alertCardIsPublishable({ ...base, alert_type: 'tracked_news', title: 'Noticia sobre VOYAGER', sourceUrl: null, eventHeadline: null }), false);
  assert.equal(alertCardIsPublishable({ ...base, alert_type: 'news_material_update', eventHeadline: null, sourceUrl: null }), false);
});

test('la misma alerta sí es publicable con titular o con enlace', () => {
  assert.equal(alertCardIsPublishable({ ...base, alert_type: 'tracked_news', title: 'Noticia sobre ASML: ASML supera las previsiones', sourceUrl: null, eventHeadline: null, eventForm: null }), true);
  assert.equal(alertCardIsPublishable({ ...base, alert_type: 'news_material_update', eventHeadline: null, sourceUrl: 'https://example.com/n', eventForm: null }), true);
  assert.equal(alertCardIsPublishable({ ...base, alert_type: 'news_material_update', eventHeadline: 'Titular real', sourceUrl: null, eventForm: null }), true);
});

test('las alertas que no son de noticias publican su propio texto', () => {
  assert.equal(alertCardIsPublishable({ ...base, alert_type: 'filing', sourceUrl: null }), true);
  assert.equal(alertCardIsPublishable({ ...base, alert_type: 'daily_digest', sourceUrl: null }), true);
});

test('resumen diario: la tarjeta consume digest_items reales, no la frase genérica', () => {
  const digest = parseDailyDigest({
    as_of: '2026-12-12', coverage: 'parcial',
    digest_items: [
      { ticker: 'ASTS', pct: -1.2, status: 'disponible' },
      { ticker: 'NVDA', pct: 2.53, status: 'disponible' },
      { ticker: 'NVDA', pct: 2.53, status: 'disponible' },
      { ticker: 'BN', pct: null, status: 'sin datos' },
      { ticker: 'ITX', pct: null, status: 'hueco de sesión' },
    ],
  });
  const card = alertCardCopy(
    { ...base, alert_type: 'daily_digest', title: 'Resumen diario de tu cartera al 12 dic 2026', ticker: null, companyName: null, eventDate: null, eventForm: null, digest },
    t, LOCALE,
  );
  // Mayor movimiento primero, duplicado del mismo valor contado una vez,
  // lo no cubierto nombrado y nunca como 0.
  assert.equal(card.summary, 'NVDA +2,53 % · ASTS -1,20 % — 2 de 4 valores con variación; sin datos: BN; hueco de sesión: ITX; cobertura parcial.');
  assert.doesNotMatch(card.summary, /abre el detalle/);
});

test('resumen diario sin variación ni datos: honesto, sin inventar un 0', () => {
  const flat = dailyDigestSummary({ digest: parseDailyDigest({ digest_items: [
    { ticker: 'NVDA', pct: 0, status: 'disponible' },
    { ticker: 'BN', pct: null, status: 'sin datos' },
  ] }) }, t, LOCALE);
  assert.equal(flat, 'Sin variación al cierre en 1 de 2 valores; sin datos: BN.');
  const empty = dailyDigestSummary({ digest: parseDailyDigest({ digest_items: [
    { ticker: 'NVDA', pct: null, status: 'sin datos' },
  ] }) }, t, LOCALE);
  assert.equal(empty, 'Sin datos de cierre para 1 valores (sin datos, no 0).');
  const noPositions = dailyDigestSummary({ digest: parseDailyDigest({ digest_items: [] }) }, t, LOCALE);
  assert.equal(noPositions, 'No había posiciones abiertas que resumir.');
});

test('resumen diario antiguo sin digest_items: parser null y frase genérica', () => {
  assert.equal(parseDailyDigest(null), null);
  assert.equal(parseDailyDigest({ coverage: 'completa' }), null);
  assert.equal(parseDailyDigest({ digest_items: 'nope' }), null);
  const card = alertCardCopy(
    { ...base, alert_type: 'daily_digest', title: 'Resumen diario', ticker: null, companyName: null, eventDate: null, eventForm: null, digest: null },
    t, LOCALE,
  );
  assert.match(card.summary, /Resumen diario de tu cartera; abre el detalle/);
});

test('parser del resumen diario descarta basura y no convierte huecos en 0', () => {
  const digest = parseDailyDigest({
    as_of: 'ayer', coverage: ' parcial ',
    digest_items: [
      { ticker: ' nvda ', pct: '2.5', status: 'disponible' },
      { ticker: 'BN', pct: 'NaN', status: 'disponible' },
      { ticker: '', pct: 9, status: 'disponible' },
      'basura',
      { pct: 1 },
    ],
  });
  if (!digest) throw new Error('digest esperado');
  assert.equal(digest.asOf, null);
  assert.equal(digest.coverage, 'parcial');
  assert.deepEqual(digest.items, [
    { ticker: 'NVDA', pct: 2.5, status: 'disponible' },
    { ticker: 'BN', pct: null, status: 'disponible' },
    { ticker: '', pct: 9, status: 'disponible' },
    { ticker: '', pct: 1, status: null },
  ]);
  // Un pct no finito con status disponible cuenta como sin datos, no como movimiento.
  const summary = dailyDigestSummary({ digest }, t, LOCALE);
  if (!summary) throw new Error('resumen esperado');
  assert.match(summary, /NVDA \+2,50 % — 1 de 2 valores con variación; sin datos: BN; cobertura parcial\./);
});

test('resumen diario aterriza en el digest real de cartera', () => {
  assert.deepEqual(
    alertCardDestination({ id: 7, ticker: null, sourceUrl: null, alert_type: 'daily_digest' }),
    { href: '/portfolio?tab=movimientos#portfolio-market-moves', external: false },
  );
});

test('plantilla del productor en inglés no se pinta en la interfaz en español', () => {
  const card = alertCardCopy({
    ...base, alert_type: 'price_above', eventForm: null, eventHeadline: null,
    title: 'Review needed: price above threshold',
    message: 'New news for rule «x»: material news requires thesis review.',
  }, t, LOCALE);
  assert.doesNotMatch(card.summary, /Review needed|New news|requires thesis review/);
  assert.match(card.summary, /Alerta de Visa/);
});
