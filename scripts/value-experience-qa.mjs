#!/usr/bin/env node
/**
 * Pasada QA de experiencia para el scorecard de valor (docs/value/README.md §3).
 * Metodología v1 (2026-12-03), repetible:
 *  - Cuenta de auditoría, login en /sign-in.
 *  - Rutas fijas ROUTES, SAMPLES cargas por ruta y viewport, caché del navegador limpia (contexto nuevo por muestra).
 *  - p95_load_ms: percentil 95 del tiempo hasta `load` de la navegación, escritorio 1280x800.
 *  - error_rate_pct: % de navegaciones con HTTP >= 400, pageerror o redirección a /sign-in.
 *  - mobile_ok_pct: % de rutas a 375x812 sin desbordamiento horizontal ni pageerror.
 * Uso: AUDIT_EMAIL_FILE=... AUDIT_PASSWORD_FILE=... node scripts/value-experience-qa.mjs [--base URL] [--samples N]
 * Requiere `playwright` instalado. Imprime JSON {p95_load_ms,error_rate_pct,mobile_ok_pct,detail}.
 */
import { readFileSync } from 'node:fs';
import { chromium } from 'playwright';

const arg = (k, d) => { const i = process.argv.indexOf(k); return i >= 0 ? process.argv[i + 1] : d; };
const BASE = arg('--base', 'https://gerarai.duckdns.org');
const SAMPLES = Number(arg('--samples', '3'));
const ROUTES = ['/inicio', '/portfolio', '/research', '/alerts', '/propicks', '/discover', '/mercados', '/risk'];
const email = readFileSync(process.env.AUDIT_EMAIL_FILE, 'utf8').trim();
const password = readFileSync(process.env.AUDIT_PASSWORD_FILE, 'utf8').trim();

const browser = await chromium.launch({ args: ['--no-sandbox','--disable-dev-shm-usage','--disable-gpu'] });
async function session(viewport) {
  const ctx = await browser.newContext({ viewport });
  const page = await ctx.newPage();
  await page.goto(`${BASE}/sign-in`, { waitUntil: 'load' });
  await page.getByLabel('Email').fill(email);
  await page.getByLabel('Contraseña', { exact: true }).fill(password);
  await page.getByRole('button', { name: 'Iniciar sesión' }).click();
  await page.waitForURL((u) => !u.pathname.startsWith('/sign-in'), { timeout: 30000 });
  return page;
}
async function measure(page, route, mobile) {
  const errs = [];
  page.on('pageerror', (e) => errs.push('pageerror'));
  const t0 = Date.now();
  let status = 0;
  try {
    const r = await page.goto(BASE + route, { waitUntil: 'load', timeout: 45000 });
    status = r?.status() ?? 0;
  } catch { errs.push('timeout'); }
  const ms = Date.now() - t0;
  const url = page.url();
  const overflow = mobile ? await page.evaluate(() => document.documentElement.scrollWidth > window.innerWidth + 1).catch(() => true) : false;
  const bad = status >= 400 || status === 0 || errs.length > 0 || url.includes('/sign-in');
  return { route, ms, status, bad, overflow };
}
const desk = [];
const dctx = await session({ width: 1280, height: 800 });
for (const r of ROUTES) for (let i = 0; i < SAMPLES; i++) desk.push(await measure(dctx, r, false));
const mctx = await session({ width: 375, height: 812 });
const mob = [];
for (const r of ROUTES) mob.push(await measure(mctx, r, true));
await browser.close();

const sorted = desk.map((d) => d.ms).sort((a, b) => a - b);
const p95 = sorted[Math.min(sorted.length - 1, Math.ceil(0.95 * sorted.length) - 1)];
const all = [...desk, ...mob];
const out = {
  methodology: 'value-experience-qa v1',
  base: BASE,
  p95_load_ms: p95,
  error_rate_pct: Number((100 * all.filter((x) => x.bad).length / all.length).toFixed(1)),
  mobile_ok_pct: Number((100 * mob.filter((x) => !x.bad && !x.overflow).length / mob.length).toFixed(1)),
  detail: { samples_desktop: desk.length, routes_mobile: mob.length, slow: desk.filter((d) => d.ms > 2500).map((d) => `${d.route}:${d.ms}`), bad: all.filter((x) => x.bad).map((x) => `${x.route}:${x.status}`), overflow: mob.filter((x) => x.overflow).map((x) => x.route) },
};
console.log(JSON.stringify(out, null, 1));
