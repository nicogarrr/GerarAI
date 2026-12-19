import assert from 'node:assert/strict';
import { LANGUAGES, WIDTHS, rowId } from './matrix.mjs';

export function fixtures() {
  const cases = new Map();
  const add = (id, name, run, { requiresCaddy = false } = {}) => {
    if (cases.has(id)) throw new Error(`Fixture duplicada: ${id}`);
    cases.set(id, { name, run, requiresCaddy });
  };
  // Cada URL y cada aserción son explícitas. No se dispara una operación por
  // el mero hecho de aparecer en OpenAPI, y un 200 por sí solo no pasa.
  for (const [template, url, status, headings] of [
    ['/empresa/[ticker]', '/empresa/NOEXISTE123', 404, { es: 'Página no encontrada', en: 'Page not found' }],
    ['/l/[token]', '/l/invalid', 404, { es: 'Página no encontrada', en: 'Page not found' }],
    ['/t/[token]', '/t/invalid', 404, { es: 'Página no encontrada', en: 'Page not found' }],
  ]) {
    for (const lang of LANGUAGES) for (const width of WIDTHS) {
      add(rowId('page', template, lang, width), '404 con salida local, sin JavaScript', async ({ browser, front }) => {
        const context = await browser.newContext({ viewport: { width, height: 800 }, locale: lang === 'en' ? 'en-US' : 'es-ES', javaScriptEnabled: false, serviceWorkers: 'block' });
        try {
          await context.route('**/*', route => new URL(route.request().url()).origin === front.origin
            ? route.continue() : route.abort());
          const page = await context.newPage();
          const target = new URL(`${url}?lang=${lang}`, front);
          const response = await page.goto(target.href, { waitUntil: 'domcontentloaded', timeout: 12_000 });
          assert.equal(response?.status(), status, 'estado de documento');
          assert.equal(page.url(), target.href, 'URL sin redirección');
          const main = page.getByRole('main');
          await main.getByRole('heading', { name: headings[lang], exact: true }).waitFor({ timeout: 3_000 });
          assert.ok(await main.getByRole('link').first().isVisible(), 'hay una salida visible');
          assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), 'sin desborde de documento');
        } finally {
          await context.close();
        }
      }, { requiresCaddy: template !== '/empresa/[ticker]' });
    }
  }
  for (const [path, body] of [
    ['/', { status: 'ok', service: 'GerarAI Research Engine' }],
    ['/health', { status: 'ok' }],
    ['/health/live', { status: 'ok' }],
  ]) {
    add(rowId('api', 'GET', path), 'respuesta JSON exacta del motor local', async ({ back }) => {
      const response = await fetch(new URL(path, back), { redirect: 'error', signal: AbortSignal.timeout(5_000) });
      assert.equal(response.status, 200);
      assert.match(response.headers.get('content-type') ?? '', /^application\/json\b/);
      assert.deepEqual(await response.json(), body);
    });
  }
  add(rowId('api', 'GET', '/api/plan'), 'dos cuotas cerradas con FX reproducible (anticuada e inversa fresca)', async ({ back }) => {
    const response = await fetch(new URL('/api/plan', back), { redirect: 'error', signal: AbortSignal.timeout(5_000) });
    assert.equal(response.status, 200);
    const plan = await response.json();
    assert.equal(plan.expected_conversion_complete, false);
    assert.equal(plan.expected_contributions_base, null);
    assert.equal(plan.expected_contributions_converted_base, 250);
    assert.deepEqual(plan.expected_periods.map(row => [row.status, row.reason, row.rate, row.rate_date, row.source]), [
      ['missing_rate', 'rate_too_old', null, '2026-02-01', 'qa-stale'],
      ['converted', undefined, 0.5, '2026-03-08', 'qa-fresh'],
    ]);
  });
  add(rowId('next', 'GET', '/api/health'), 'liveness de Next con build y sin caché', async ({ front, sha }) => {
    const response = await fetch(new URL('/api/health', front), { redirect: 'error', signal: AbortSignal.timeout(5_000) });
    assert.equal(response.status, 200);
    assert.match(response.headers.get('cache-control') ?? '', /\bno-store\b/);
    const info = await response.json();
    assert.equal(info.estado, 'ok');
    if (sha) assert.ok(typeof info.build === 'string' && info.build.length >= 7 && sha.startsWith(info.build));
    assert.ok(Number.isFinite(Date.parse(info.marca)));
    return response;
  });
  return cases;
}
